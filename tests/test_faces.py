import hashlib
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
import faces

FIXTURES = ROOT / "tests" / "fixtures" / "faces"
MODELS = ROOT / "engine" / "models"


class OfflineFaces(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name)
        self.database = self.data / "catalogue.sqlite"
        self.db = sqlite3.connect(self.database)
        self.addCleanup(lambda: self.db.close())
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("CREATE TABLE photos(id INTEGER PRIMARY KEY, available INTEGER DEFAULT 1)")
        faces.init_schema(self.db)
        self.engine = faces.FaceEngine(MODELS, self.data)

    def scan(self, photo_id, name):
        path = FIXTURES / (name + ".jpg")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO photos(id) VALUES(?)", (photo_id,))
            with Image.open(path) as image:
                self.engine.process(self.db, photo_id, image, digest)

    def test_group_and_preserve_corrections_on_restart_and_rescan(self):
        self.scan(1, "indoors")
        self.scan(2, "outdoors")
        self.scan(3, "beach")
        group, different = faces.people(self.db)
        original, second = faces.person_faces(self.db, group["id"])
        self.assertEqual([group["count"], different["count"]], [2, 1])
        self.assertEqual([original["photoId"], second["photoId"]], [1, 2])
        for face_id in (original["id"], second["id"], different["faceId"]):
            with Image.open(self.data / "faces" / f"{face_id}.jpg") as thumb:
                self.assertEqual(thumb.width, thumb.height)
                self.assertGreater(thumb.width, 70)
        with self.db:
            faces.name_person(self.db, group["id"], "Jo")
            faces.split_face(self.db, second["id"])
        before = faces.people(self.db)
        self.assertEqual([person["count"] for person in before], [1, 1, 1])
        self.db.close()
        self.db = sqlite3.connect(self.database)
        self.db.row_factory = sqlite3.Row
        self.engine = faces.FaceEngine(MODELS, self.data)
        self.scan(1, "indoors")
        self.scan(2, "outdoors")
        self.assertIsNone(self.engine.detector, "An unchanged rescan should skip model loading.")
        self.assertEqual(before, faces.people(self.db))
        # File metadata edits can change a content hash without altering faces.
        with self.db, Image.open(FIXTURES / "outdoors.jpg") as image:
            self.engine.process(self.db, 2, image, "new metadata")
        self.assertEqual(before, faces.people(self.db))
        split = next(p for p in before if p["faceId"] == second["id"])
        with self.db:
            faces.merge_people(self.db, split["id"], group["id"])
        merged = faces.people(self.db)
        self.assertEqual(merged[0], dict(id=group["id"], name="Jo", faceId=original["id"], count=2))
        self.assertEqual(faces.person_faces(self.db, group["id"]), [original, second])
        with self.db:
            self.db.execute("UPDATE photos SET available=0 WHERE id=1")
        self.assertEqual(faces.person_faces(self.db, group["id"]), [second])
        self.assertEqual(faces.people(self.db)[0]["faceId"], second["id"])

    def test_file_replacement_does_not_reassign_the_original_name(self):
        self.scan(1, "indoors")
        self.scan(2, "outdoors")
        known = faces.people(self.db)[0]
        with self.db:
            faces.name_person(self.db, known["id"], "Jo")
        self.scan(1, "beach")
        people = faces.people(self.db)
        self.assertEqual([p["count"] for p in people], [1, 1])
        self.assertEqual(faces.person_faces(self.db, known["id"])[0]["photoId"], 2)
        with self.db:
            self.engine.process(self.db, 1, Image.new("RGB", (120, 90)), "blank")
        self.assertEqual(len(faces.people(self.db)), 1)
        self.assertEqual(self.db.execute(
            "SELECT content_hash FROM face_scans WHERE photo_id=1").fetchone()[0], "blank")

    def test_missing_model_is_reported_without_marking_complete(self):
        self.engine = faces.FaceEngine(self.data / "missing_models", self.data)
        with self.assertRaisesRegex(FileNotFoundError, "Bundled face model"):
            self.scan(1, "indoors")
        self.assertEqual(self.db.execute("SELECT count(*) FROM face_scans").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
