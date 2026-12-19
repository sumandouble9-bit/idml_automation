"""Lightweight stdlib-only ``.env`` loader and input path resolvers."""

import os
from pathlib import Path
from typing import Iterable, List, Optional, Set


REPO_ROOT = Path(__file__).resolve().parent.parent

_DEFAULT_IDML_DIR_NAME = "idml_input_files"
_DEFAULT_EPUB_DIR_NAME = "epub_input_files"
_ENV_FILE_OWNED_KEYS: Set[str] = set()


def _strip_quotes_and_comment(raw_value: str) -> str:
    """Parse an unquoted or quoted ``.env`` value cleanly."""
    val = raw_value.strip()
    if not val:
        return ""
    if val[0] in ("'", '"'):
        quote = val[0]
        end_idx = val.find(quote, 1)
        if end_idx != -1:
            return val[1:end_idx]
        return val[1:]
    if " #" in val:
        val = val.split(" #", 1)[0].rstrip()
    return val


def _resolve_path_value(raw_value: str, repo_root: Path) -> Path:
    """Resolve an env path relative to ``repo_root`` unless already absolute."""
    cleaned = raw_value.strip().strip('"').strip("'")
    candidate = Path(cleaned)
    if not candidate.is_absolute():
        candidate = repo_root / candidate
    return candidate.resolve()


def load_repo_env(env_path: Optional[Path] = None, override: bool = False) -> Path:
    """Load key-value pairs from ``.env`` into ``os.environ`` and return repo root."""
    repo_root = Path(env_path).resolve().parent if env_path else REPO_ROOT
    target = Path(env_path) if env_path else (repo_root / ".env")

    if target.is_file():
        for raw_line in target.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            key, raw_val = line.split("=", 1)
            key = key.strip()
            if not key:
                continue
            value = _strip_quotes_and_comment(raw_val)
            # Re-load values previously populated from a .env file, but never clobber
            # explicit OS/process environment variables unless override=True.
            if override or not os.environ.get(key) or key in _ENV_FILE_OWNED_KEYS:
                os.environ[key] = value
                _ENV_FILE_OWNED_KEYS.add(key)

    # Keep legacy EPUB_DIR and EPUB_INPUT_DIR synchronized.
    epub_input = os.environ.get("EPUB_INPUT_DIR", "").strip()
    epub_legacy = os.environ.get("EPUB_DIR", "").strip()
    if epub_input and (not epub_legacy or "EPUB_DIR" in _ENV_FILE_OWNED_KEYS):
        os.environ["EPUB_DIR"] = str(_resolve_path_value(epub_input, repo_root))
        _ENV_FILE_OWNED_KEYS.add("EPUB_DIR")
    elif epub_legacy and (not epub_input or "EPUB_INPUT_DIR" in _ENV_FILE_OWNED_KEYS):
        os.environ["EPUB_INPUT_DIR"] = str(_resolve_path_value(epub_legacy, repo_root))
        _ENV_FILE_OWNED_KEYS.add("EPUB_INPUT_DIR")

    return repo_root


def resolve_idml_input_dir(repo_dir: Optional[Path] = None) -> Optional[Path]:
    """Return the configured IDML input directory from ``IDML_INPUT_DIR`` if set."""
    repo_root = Path(repo_dir).resolve() if repo_dir else REPO_ROOT
    load_repo_env(repo_root / ".env")
    raw = os.environ.get("IDML_INPUT_DIR", "").strip()
    if not raw:
        return None
    return _resolve_path_value(raw, repo_root)


def resolve_epub_input_dir(repo_dir: Optional[Path] = None) -> Optional[Path]:
    """Return the configured EPUB directory from ``EPUB_INPUT_DIR`` or ``EPUB_DIR`` if set."""
    repo_root = Path(repo_dir).resolve() if repo_dir else REPO_ROOT
    load_repo_env(repo_root / ".env")
    for env_key in ("EPUB_INPUT_DIR", "EPUB_DIR"):
        raw = os.environ.get(env_key, "").strip()
        if raw:
            return _resolve_path_value(raw, repo_root)
    return None


def get_epub_search_dirs(
    repo_dir: Optional[Path] = None,
    extra_dirs: Optional[Iterable[Path]] = None,
) -> List[Path]:
    """Build ordered, deduplicated EPUB search directories with ``.env`` first."""
    repo_root = Path(repo_dir).resolve() if repo_dir else REPO_ROOT
    candidates: List[Path] = []
    seen = set()

    def _add(path: Optional[Path]) -> None:
        if path is None:
            return
        try:
            key = str(Path(path).resolve()).lower()
        except OSError:
            key = str(path).lower()
        if key not in seen:
            seen.add(key)
            candidates.append(Path(path))

    _add(resolve_epub_input_dir(repo_root))
    if extra_dirs:
        for path in extra_dirs:
            _add(path)
    _add(repo_root / _DEFAULT_EPUB_DIR_NAME)
    _add(repo_root / "epub_input_files_Spanish")
    return candidates


def find_epub_file(
    stem: str,
    repo_dir: Optional[Path] = None,
    extra_dirs: Optional[Iterable[Path]] = None,
    allow_substring: bool = True,
) -> Optional[Path]:
    """Locate the first matching ``.epub`` file across ``.env`` and fallback directories."""
    clean_stem = str(stem).strip()
    if not clean_stem:
        return None
    for directory in get_epub_search_dirs(repo_dir=repo_dir, extra_dirs=extra_dirs):
        if not directory.is_dir():
            continue
        exact = directory / f"{clean_stem}.epub"
        if exact.is_file():
            return exact
        if allow_substring:
            glob_hits = list(directory.glob(f"*{clean_stem}*.epub"))
            if glob_hits:
                return glob_hits[0]
            for ep in directory.glob("*.epub"):
                if clean_stem in ep.stem or ep.stem in clean_stem:
                    return ep
    return None
