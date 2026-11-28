"""Rebuild thumbnails and face crops at display resolution during idle scanner time."""

import contextlib
from pathlib import Path

from PIL import Image

import faces
import media

VERSION = "hd-1"
BATCH = 6
OLD_CROP = 320


def _largest_edge(path):
    with contextlib.suppress(OSError), Image.open(path) as image:
        return max(image.size)
    return 0


class Upgrade:
    """Walk the library once per VERSION, in id order, resuming from a saved cursor."""

    def __init__(self, app):
        self.app = app
        self.done = False
        self.crops = None

    def _cursor(self, db):
        row = db.execute("SELECT value FROM settings WHERE key='derivatives'").fetchone()
        if not row or not row[0].startswith(VERSION + ":"):
            return 0
        tail = row[0].split(":", 1)[1]
        return None if tail == "done" else int(tail)

    def _save(self, db, cursor):
        with db:
            db.execute(
                "INSERT OR REPLACE INTO settings VALUES('derivatives',?)",
                (f"{VERSION}:{'done' if cursor is None else cursor}",),
            )

    def step(self, db):
        if self.done:
            return False
        if db.execute("SELECT value FROM settings WHERE key='paused'").fetchone()[0] == "1":
            return False
        cursor = self._cursor(db)
        if cursor is None:
            self.done = True
            return False
        rows = db.execute(
            "SELECT * FROM photos WHERE available=1 AND id>? ORDER BY id LIMIT ?", (cursor, BATCH)
        ).fetchall()
        if not rows:
            self._save(db, None)
            self.done = True
            return False
        changed = set()
        for row in rows:
            if self.app.stop.is_set():
                return False
            with self.app.files_lock:
                with contextlib.suppress(OSError, ValueError, Image.DecompressionBombError):
                    changed |= self.refresh(db, row)
            cursor = row["id"]
        self._save(db, cursor)
        if changed:
            self.app.notify(*sorted(changed))
        return True

    def refresh(self, db, row):
        """Rewrite one photo's derivatives when the original can supply more pixels."""
        from catalogue import checked_file

        changed = set()
        original = max(row["width"] or 0, row["height"] or 0)
        thumb = self.app.data / "thumbs" / f"{row['id']}.jpg"
        current = _largest_edge(thumb)
        if current and current < media.THUMB_SIZE and original > current + 1:
            path = checked_file(row)
            image = media.inspect_photo(path, row["mtime"] / 1e9)[4]
            if image is not None and max(image.size) > current:
                media.atomic_jpeg(image, thumb, 86)
                changed.add("photos")
        scan = db.execute(
            "SELECT content_hash FROM face_scans WHERE photo_id=?", (row["id"],)
        ).fetchone()
        if scan and scan[0] == row["hash"]:
            boxes = db.execute(
                "SELECT id,x,y,w,h FROM faces WHERE photo_id=?", (row["id"],)
            ).fetchall()
            # Only crops that hit the old 320px cap can gain detail.
            small = [
                face
                for face in boxes
                if OLD_CROP
                <= _largest_edge(self.app.data / "faces" / f"{face[0]}.jpg")
                < faces.CROP_SIZE
            ]
            if small:
                image = media.read_image(checked_file(row), 2048)
                if self.crops is None:
                    self.crops = faces.FaceEngine(self.app.models, self.app.data)
                for face in small:
                    self.crops._write_crop(image, tuple(face[1:]), face[0])
                changed.add("people")
        return changed
