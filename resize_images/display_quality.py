import sys

import indesign_jobs

JS_ENGINE = 1246973031


class DisplayQuality:
    """Sets InDesign's Default View to High Quality Display and preserves object-level settings, so documents
    open with images drawn at full resolution instead of a low-resolution screen proxy. This is an application
    preference, not a document property; it persists for the machine and affects every document that opens.
    It changes the on-screen preview only, never the exported PDF or the image data."""

    LABEL = "display_quality"
    JS = ("app.displayPerformancePreferences.defaultDisplaySettings = ViewDisplaySettings.HIGH_QUALITY;"
          "app.displayPerformancePreferences.persistLocalSettings = true;"
          '"ok";')

    def apply(self, app):
        """Set the High Quality Display default on the given InDesign application; return a status line."""
        app.DoScript(self.JS, JS_ENGINE)
        return "default view set to High Quality Display"


def main(argv=None):
    """Connect to InDesign and set its Default View to High Quality Display."""
    app = indesign_jobs.connect()
    if app is None:
        print(f"[{DisplayQuality.LABEL}] could not connect to InDesign.")
        return
    print(f"[{DisplayQuality.LABEL}] " + DisplayQuality().apply(app))


if __name__ == "__main__":
    main()
