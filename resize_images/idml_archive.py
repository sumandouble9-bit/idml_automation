import os
import glob
import shutil
import tempfile
import zipfile


class IdmlArchive:
    """An IDML file treated as a zip: unpack it to a temporary folder for editing and repack it with the
    mimetype entry stored first and uncompressed, which the IDML format requires."""

    def __init__(self, path):
        self._path = path
        self._work = None

    def __enter__(self):
        self._work = tempfile.mkdtemp(prefix="idml_")
        with zipfile.ZipFile(self._path) as z:
            z.extractall(self._work)
        return self._work

    def __exit__(self, *exc):
        if self._work:
            shutil.rmtree(self._work, ignore_errors=True)
            self._work = None

    def xml_files(self, subdir=None):
        """Absolute paths of the .xml files in the unpacked archive, optionally limited to one subfolder."""
        root = self._work if subdir is None else os.path.join(self._work, subdir)
        return glob.glob(os.path.join(root, "**", "*.xml"), recursive=True)

    def repack(self, dst):
        """Write the unpacked folder back to dst as an IDML, mimetype first and stored."""
        if os.path.exists(dst):
            os.remove(dst)
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
            mimetype = os.path.join(self._work, "mimetype")
            if os.path.isfile(mimetype):
                z.write(mimetype, "mimetype", compress_type=zipfile.ZIP_STORED)
            for root, _dirs, files in os.walk(self._work):
                for fn in files:
                    full = os.path.join(root, fn)
                    arc = os.path.relpath(full, self._work).replace(os.sep, "/")
                    if arc != "mimetype":
                        z.write(full, arc)
