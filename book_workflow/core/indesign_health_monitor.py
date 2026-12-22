"""Parallel InDesign CPU health monitor that auto-restarts stalled InDesign instances (< 5% CPU)."""

import os
import subprocess
import threading
import time
from typing import Callable, Optional, TypeVar

try:
    import psutil
except ImportError:
    psutil = None


JS_LANG = 1246973031
_T = TypeVar("_T")


def purge_indesign_recovery() -> None:
    """Delete InDesign recovery files so relaunched instances never block on modal prompts."""
    for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("APPDATA")):
        if not base:
            continue
        root_dir = os.path.join(base, "Adobe", "InDesign")
        if not os.path.isdir(root_dir):
            continue
        for root, _dirs, files in os.walk(root_dir):
            if os.path.basename(root) == "InDesign Recovery":
                for fname in files:
                    try:
                        os.remove(os.path.join(root, fname))
                    except Exception:
                        pass


def kill_indesign_processes() -> None:
    """Force-terminate InDesign and its crash processor."""
    for proc_name in ("InDesign.exe", "Adobe Crash Processor.exe"):
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/IM", proc_name],
                capture_output=True,
                timeout=10,
            )
        except Exception:
            pass
    purge_indesign_recovery()


def launch_fresh_indesign(wait_seconds: float = 3.0):
    """Connect/launch a fresh InDesign COM Application object with NEVER_INTERACT."""
    import win32com.client

    purge_indesign_recovery()
    time.sleep(wait_seconds)
    last_exc = None
    for _ in range(6):
        try:
            app = win32com.client.Dispatch("InDesign.Application")
            try:
                app.scriptPreferences.userInteractionLevel = 1699640946
            except Exception:
                pass
            try:
                app.DoScript(
                    "app.scriptPreferences.userInteractionLevel = UserInteractionLevels.NEVER_INTERACT;",
                    JS_LANG,
                )
            except Exception:
                pass
            return app
        except Exception as exc:
            last_exc = exc
            time.sleep(4)
    raise RuntimeError(f"Could not launch InDesign via COM: {last_exc}")


class InDesignHealthMonitor:
    """Background daemon that monitors InDesign.exe CPU in parallel during every step.

    When InDesign is actively running a step and its normalized CPU drops below
    ``cpu_threshold_pct`` (default 5.0%) for ``low_cpu_streak`` consecutive polls,
    the monitor force-kills InDesign so blocked COM calls unwind immediately and
    can restart cleanly.
    """

    def __init__(
        self,
        cpu_threshold_pct: Optional[float] = None,
        poll_interval_s: float = 1.0,
        low_cpu_streak: int = 5,
        startup_grace_s: float = 10.0,
    ):
        env_thresh = os.environ.get("INDESIGN_CPU_THRESHOLD", "").strip()
        if cpu_threshold_pct is None:
            cpu_threshold_pct = float(env_thresh) if env_thresh else 5.0
        self.cpu_threshold_pct = max(0.5, float(cpu_threshold_pct))
        self.poll_interval_s = max(0.25, float(poll_interval_s))
        self.low_cpu_streak = max(1, int(low_cpu_streak))
        self.startup_grace_s = max(0.0, float(startup_grace_s))

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._step_depth = 0
        self._step_label = ""
        self._step_seq = 0
        self._step_restarted = False
        self._proc_cache = {}
        self.restart_count = 0
        self._logical_cpus = max(1, os.cpu_count() or 1)

    def start(self) -> "InDesignHealthMonitor":
        """Start the background monitoring thread if not already active."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return self
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._monitor_loop,
                name="InDesignHealthMonitor",
                daemon=True,
            )
            self._thread.start()
        return self

    def stop(self) -> None:
        """Signal the background monitoring thread to exit."""
        self._stop_event.set()
        with self._lock:
            thr = self._thread
            self._thread = None
        if thr is not None and thr.is_alive() and thr is not threading.current_thread():
            thr.join(timeout=2.0)

    def begin_step(self, label: str) -> int:
        """Mark an active InDesign step so parallel CPU health checks engage."""
        self.start()
        with self._lock:
            self._step_depth += 1
            self._step_label = label or "indesign_step"
            if self._step_depth == 1:
                self._step_seq += 1
                self._step_restarted = False
            return self._step_seq

    def end_step(self) -> None:
        """Mark completion of an InDesign step."""
        with self._lock:
            if self._step_depth > 0:
                self._step_depth -= 1
            if self._step_depth == 0:
                self._step_label = ""

    def triggered_restart_for(self, step_seq: int) -> bool:
        """True if the health monitor killed/restarted InDesign during ``step_seq``."""
        with self._lock:
            return self._step_restarted and self._step_seq == step_seq

    def watch_step(self, label: str) -> "_StepWatchContext":
        """Context manager wrapping an active InDesign step with parallel health monitoring."""
        return _StepWatchContext(self, label)

    def _find_indesign_processes(self) -> list:
        """Return currently running InDesign.exe psutil.Process objects (primed for cpu_percent)."""
        if psutil is None:
            return []
        active = []
        seen_keys = set()
        for proc in psutil.process_iter(["pid", "name", "create_time"]):
            try:
                name = (proc.info.get("name") or "").lower()
                if name != "indesign.exe":
                    continue
                key = (proc.info["pid"], proc.info.get("create_time", 0.0))
                seen_keys.add(key)
                cached = self._proc_cache.get(key)
                if cached is None:
                    proc.cpu_percent(interval=None)
                    self._proc_cache[key] = proc
                    cached = proc
                active.append(cached)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        for old_key in list(self._proc_cache.keys()):
            if old_key not in seen_keys:
                self._proc_cache.pop(old_key, None)
        return active

    def sample_cpu_percent(self) -> tuple[Optional[float], float]:
        """Return ``(normalized_cpu_pct, min_process_age_s)`` for active InDesign.exe, or ``(None, 0.0)``."""
        procs = self._find_indesign_processes()
        if not procs:
            return None, 0.0
        now = time.time()
        total_raw = 0.0
        min_age = float("inf")
        for proc in procs:
            try:
                total_raw += float(proc.cpu_percent(interval=None) or 0.0)
                age = max(0.0, now - float(proc.create_time()))
                if age < min_age:
                    min_age = age
            except Exception:
                continue
        if min_age == float("inf"):
            min_age = 0.0
        return total_raw / float(self._logical_cpus), min_age

    def _monitor_loop(self) -> None:
        low_streak = 0
        last_seq = -1
        while not self._stop_event.wait(self.poll_interval_s):
            with self._lock:
                is_active = self._step_depth > 0
                label = self._step_label
                seq = self._step_seq
            if not is_active:
                low_streak = 0
                last_seq = seq
                continue
            if seq != last_seq:
                low_streak = 0
                last_seq = seq

            cpu_pct, age_s = self.sample_cpu_percent()
            if cpu_pct is None:
                # Process disappeared or not started yet.
                low_streak += 1
                if low_streak >= self.low_cpu_streak:
                    print(
                        f"  [HealthMonitor] InDesign process absent during '{label}'; forcing clean restart...",
                        flush=True,
                    )
                    self._trigger_restart(seq)
                    low_streak = 0
                continue

            if age_s < self.startup_grace_s:
                low_streak = 0
                continue

            if cpu_pct < self.cpu_threshold_pct:
                low_streak += 1
                if low_streak >= self.low_cpu_streak:
                    print(
                        f"  [HealthMonitor] InDesign CPU {cpu_pct:.1f}% < {self.cpu_threshold_pct:.1f}% "
                        f"during '{label}' ({low_streak}s); restarting InDesign instantly...",
                        flush=True,
                    )
                    self._trigger_restart(seq)
                    low_streak = 0
            else:
                low_streak = 0

    def _trigger_restart(self, seq: int) -> None:
        with self._lock:
            if self._step_seq == seq:
                self._step_restarted = True
            self.restart_count += 1
        kill_indesign_processes()
        self._proc_cache.clear()


class _StepWatchContext:
    """Context manager wrapping an active step under InDesignHealthMonitor."""

    def __init__(self, monitor: InDesignHealthMonitor, label: str):
        self.monitor = monitor
        self.label = label
        self.step_seq = 0

    def __enter__(self) -> "_StepWatchContext":
        self.step_seq = self.monitor.begin_step(self.label)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.monitor.end_step()


_SHARED_MONITOR: Optional[InDesignHealthMonitor] = None


def get_health_monitor() -> InDesignHealthMonitor:
    """Return the process-wide shared InDesignHealthMonitor instance."""
    global _SHARED_MONITOR
    if _SHARED_MONITOR is None:
        _SHARED_MONITOR = InDesignHealthMonitor().start()
    return _SHARED_MONITOR


def run_step_with_health_check(
    label: str,
    fn: Callable[[], _T],
    reconnect_fn: Optional[Callable[[], object]] = None,
    max_retries: int = 2,
) -> _T:
    """Execute ``fn()`` under parallel CPU health monitoring, restarting & retrying on stall."""
    monitor = get_health_monitor()
    last_exc: Optional[Exception] = None
    for attempt in range(max_retries + 1):
        with monitor.watch_step(label) as ctx:
            try:
                return fn()
            except Exception as exc:
                last_exc = exc
                stalled = monitor.triggered_restart_for(ctx.step_seq)
                err_low = str(exc).lower()
                is_rpc = (
                    stalled
                    or "remote procedure call" in err_low
                    or "rpc server" in err_low
                    or "-2147023170" in err_low
                    or "-2147023174" in err_low
                    or "call was rejected" in err_low
                )
                if not is_rpc or attempt >= max_retries:
                    raise
                print(
                    f"  [HealthMonitor] Recovering step '{label}' after InDesign restart (attempt {attempt + 1}/{max_retries})...",
                    flush=True,
                )
                if reconnect_fn is not None:
                    reconnect_fn()
                else:
                    launch_fresh_indesign()
    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"Step '{label}' failed unexpectedly")
