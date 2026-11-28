"""A frozen, reviewable plan for recycling only confirmed equal-content files."""

import itertools
import time
from uuid import uuid4

import catalogue


def protected(db, photo_id):
    return (
        db.execute(
            """SELECT 1 WHERE EXISTS(SELECT 1 FROM reviews WHERE a=? OR b=?)
        OR EXISTS(SELECT 1 FROM live_pairs WHERE still_id=? OR movie_id=?)""",
            (photo_id, photo_id, photo_id, photo_id),
        ).fetchone()
        is not None
    )


class ExactPlan:
    def __init__(self, db):
        self.token = uuid4().hex
        self.updated = time.monotonic()
        self.tasks = []
        samples = []
        total_bytes = groups = preserved = 0
        rows = db.execute(
            """SELECT p.*,
          (EXISTS(SELECT 1 FROM reviews r WHERE r.a=p.id OR r.b=p.id)
           OR EXISTS(SELECT 1 FROM live_pairs l WHERE l.still_id=p.id OR l.movie_id=p.id)) protected,
          EXISTS(SELECT 1 FROM members m JOIN roots r ON r.id=m.root_id WHERE m.photo_id=p.id AND r.mode='copy') managed
          FROM photos p JOIN (SELECT hash FROM photos WHERE available=1 GROUP BY hash HAVING COUNT(*)>1) g ON g.hash=p.hash
          WHERE p.available=1 ORDER BY p.hash,protected DESC,managed DESC,p.id"""
        )
        for digest, matches in itertools.groupby(rows, key=lambda row: row["hash"]):
            members = list(matches)
            keeper = members[0]
            preserved += sum(row["protected"] for row in members)
            remove = [row for row in members[1:] if not row["protected"]]
            groups += bool(remove)
            for row in remove:
                self.tasks.append((digest, keeper["id"], row["id"]))
                total_bytes += row["bytes"]
                if len(samples) < 8:
                    samples.append(
                        {
                            "keeper": catalogue.photo_dict(keeper),
                            "remove": catalogue.photo_dict(row),
                        }
                    )
        self.summary = {
            "token": self.token,
            "count": len(self.tasks),
            "bytes": total_bytes,
            "groups": groups,
            "samples": samples,
            "protected": preserved,
        }
        self.processed = self.recycled = self.bytes = 0
        self.errors = []

    def execute(self, app, db, token, limit=None):
        if token != self.token or time.monotonic() - self.updated > 3600:
            raise ValueError("The cleanup preview expired. Review a new preview before continuing.")
        end = (
            len(self.tasks)
            if limit is None
            else min(len(self.tasks), self.processed + max(1, min(100, int(limit))))
        )
        while self.processed < end:
            digest, keep_id, remove_id = self.tasks[self.processed]
            label = f"Photo {remove_id}"
            try:
                with app.files_lock:
                    keeper = catalogue.active_photo(db, keep_id)
                    remove = catalogue.active_photo(db, remove_id)
                    label = remove["name"]
                    if keeper["hash"] != digest or remove["hash"] != digest:
                        raise ValueError("The file contents have changed since the preview.")
                    if protected(db, remove_id):
                        raise ValueError(
                            "This file belongs to a Live Photo or a Keep both decision."
                        )
                    catalogue.recycle_checked(db, remove, keeper)
                self.recycled += 1
                self.bytes += remove["bytes"]
            except (OSError, ValueError) as error:
                db.rollback()
                if len(self.errors) < 12:
                    self.errors.append(f"{label}: {error}")
            self.processed += 1
        self.updated = time.monotonic()
        return {
            "done": self.processed == len(self.tasks),
            "total": len(self.tasks),
            "processed": self.processed,
            "recycled": self.recycled,
            "skipped": self.processed - self.recycled,
            "bytes": self.bytes,
            "errors": list(self.errors),
        }
