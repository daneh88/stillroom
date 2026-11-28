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
        self.db.execute(
            "CREATE TABLE photos(id INTEGER PRIMARY KEY, available INTEGER DEFAULT 1, "
            "name TEXT DEFAULT 'portrait.jpg', captured TEXT DEFAULT '2020-01-01', hash TEXT NOT NULL)"
        )
        faces.init_schema(self.db)
        self.engine = faces.FaceEngine(MODELS, self.data)

    def scan(self, photo_id, name):
        path = FIXTURES / (name + ".jpg")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with self.db:
            self.db.execute(
                "INSERT INTO photos(id,hash) VALUES(?,?) ON CONFLICT(id) DO UPDATE SET hash=excluded.hash",
                (photo_id, digest),
            )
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
            self.db.execute("UPDATE photos SET hash='new metadata' WHERE id=2")
            self.engine.process(self.db, 2, image, "new metadata")
        self.assertEqual(before, faces.people(self.db))
        split = next(p for p in before if p["faceId"] == second["id"])
        with self.db:
            faces.merge_people(self.db, split["id"], group["id"])
        merged = faces.people(self.db)
        self.assertEqual(
            merged[0],
            dict(id=group["id"], name="Jo", faceId=original["id"], coverFaceId=None, count=2),
        )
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
            self.db.execute("UPDATE photos SET hash='blank' WHERE id=1")
            self.engine.process(self.db, 1, Image.new("RGB", (120, 90)), "blank")
        self.assertEqual(len(faces.people(self.db)), 1)
        self.assertEqual(
            self.db.execute("SELECT content_hash FROM face_scans WHERE photo_id=1").fetchone()[0],
            "blank",
        )

    def test_named_person_survives_rescan_that_moves_their_only_face(self):
        self.scan(1, "indoors")
        person = faces.people(self.db)[0]["id"]
        with self.db:
            faces.name_person(self.db, person, "Grandma")
        path = FIXTURES / "indoors.jpg"
        with Image.open(path) as image:
            rotated = image.rotate(90, expand=True)
        with self.db:
            self.db.execute("UPDATE photos SET hash='rotated' WHERE id=1")
            self.engine.process(self.db, 1, rotated, "rotated")
        self.assertEqual(
            self.db.execute("SELECT name FROM people WHERE id=?", (person,)).fetchone()[0],
            "Grandma",
        )

    def test_missing_model_is_reported_without_marking_complete(self):
        self.engine = faces.FaceEngine(self.data / "missing_models", self.data)
        with self.assertRaisesRegex(FileNotFoundError, "Bundled face model"):
            self.scan(1, "indoors")
        self.assertEqual(self.db.execute("SELECT count(*) FROM face_scans").fetchone()[0], 0)

    def test_duplicate_copies_reuse_geometry_and_keep_manual_assignment(self):
        self.scan(1, "indoors")
        digest = self.db.execute("SELECT content_hash FROM face_scans WHERE photo_id=1").fetchone()[
            0
        ]
        group = faces.people(self.db)[0]
        with self.db:
            self.db.execute("INSERT INTO photos(id,hash) VALUES(2,?)", (digest,))
            fresh = faces.FaceEngine(self.data / "missing-models", self.data)
            self.assertTrue(fresh.copy_cached(self.db, 2, digest))
            items = faces.person_faces(self.db, group["id"])
            self.assertEqual([f["photoId"] for f in items], [1, 2])
            files = [self.data / "faces" / f"{f['id']}.jpg" for f in items]
            self.assertEqual(files[0].read_bytes(), files[1].read_bytes())
            faces.split_face(self.db, items[1]["id"])
            self.assertTrue(fresh.copy_cached(self.db, 2, digest))
            self.assertFalse(fresh.copy_cached(self.db, 2, "changed"))
            self.assertEqual([p["count"] for p in faces.people(self.db)], [1, 1])

    def test_typing_existing_name_merges_and_honours_ambiguous_legacy_names(self):
        self.scan(1, "indoors")
        self.scan(2, "beach")
        first, second = faces.people(self.db)
        self.assertEqual(
            faces.name_person(self.db, first["id"], "  Zoë  Jones "),
            {"ok": True, "id": first["id"]},
        )
        result = faces.name_person(self.db, second["id"], "ZOE\u0308\u00a0 JONES")
        self.assertEqual(result["id"], first["id"])
        self.assertEqual(faces.people(self.db)[0]["name"], "Zoë Jones")
        self.assertEqual(faces.people(self.db)[0]["count"], 2)
        # Simulate two independently named v1 groups and a third needing a name.
        self.db.execute("INSERT INTO people(name) VALUES('ZOË JONES')")
        self.assertEqual(faces.name_person(self.db, first["id"], "Zoë Jones")["id"], first["id"])
        third = self.db.execute("INSERT INTO people DEFAULT VALUES").lastrowid
        with self.assertRaisesRegex(ValueError, "Several groups"):
            faces.name_person(self.db, third, "Zoë Jones")

    def test_large_foreground_faces_are_recovered_without_duplicate_detections(self):
        for i, name in enumerate(("indoors", "outdoors", "beach"), 1):
            self.db.execute("INSERT INTO photos(id,hash) VALUES(?,?)", (i, name))
            with Image.open(FIXTURES / (name + ".jpg")) as picture:
                self.engine.process(self.db, i, picture.resize((1280, 1280)), name)
        self.assertEqual([p["count"] for p in faces.people(self.db)], [2, 1])
        self.assertEqual(self.db.execute("SELECT count(*) FROM faces").fetchone()[0], 3)

    def test_tag_upgrade_preserves_completed_v1_library_with_10880_large_photos(self):
        import catalogue

        count = 10880
        folder = self.data / "upgrade"
        folder.mkdir()
        db = sqlite3.connect(folder / "catalogue.sqlite3")
        self.addCleanup(db.close)
        # v1 did not have the hash lookup index, visual tag tables or semantic
        # version setting. Pause background work so the startup migration can
        # be examined independently from completion of its queued tagging job.
        db.executescript(catalogue.SCHEMA)
        db.executescript(
            """
            CREATE TABLE people(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL DEFAULT '');
            CREATE TABLE faces(id INTEGER PRIMARY KEY AUTOINCREMENT,photo_id INTEGER NOT NULL REFERENCES photos(id),
                person_id INTEGER NOT NULL REFERENCES people(id),embedding BLOB NOT NULL,x REAL,y REAL,w REAL,h REAL);
            CREATE TABLE face_scans(photo_id INTEGER PRIMARY KEY REFERENCES photos(id),content_hash TEXT NOT NULL);
            INSERT INTO settings VALUES('paused','1');
        """
        )
        db.executemany(
            "INSERT INTO photos(id,path,path_key,folder,folder_key,name,captured,width,height,hash) "
            "VALUES (?,?,?,'Legacy','legacy',?,'2025-08-03',4032,3024,?)",
            (
                (i, f"Legacy/{i}.jpg", f"legacy/{i}.jpg", f"{i}.jpg", f"{i:064x}")
                for i in range(1, count + 1)
            ),
        )
        db.execute("INSERT INTO face_scans SELECT id,hash FROM photos")
        db.executemany(
            "INSERT INTO people(id,name) VALUES(?,?)",
            [(i, f"Named person {i}" if i <= 24 else "") for i in range(1, 81)],
        )
        db.execute(
            "INSERT INTO faces(id,photo_id,person_id,embedding,x,y,w,h) "
            "SELECT id,id,(id-1)%80+1,zeroblob(512),0.2,0.2,0.35,0.45 "
            "FROM photos WHERE id%3<>0"
        )
        for table in ("people", "faces", "face_scans"):
            db.execute(f"CREATE TEMP TABLE original_{table} AS SELECT * FROM {table}")
        db.commit()
        app = catalogue.Catalogue(folder, self.data / "no-models")
        try:
            self.assertEqual(db.execute("SELECT count(*) FROM face_scans").fetchone()[0], count)
            self.assertEqual(
                db.execute("SELECT count(*) FROM people WHERE name<>''").fetchone()[0], 24
            )
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM jobs WHERE root_id IS NULL AND state='queued'"
                ).fetchone()[0],
                1,
            )
            for table in ("people", "faces", "face_scans"):
                self.assertIsNone(
                    db.execute(
                        f"SELECT * FROM original_{table} EXCEPT SELECT * FROM {table} LIMIT 1"
                    ).fetchone()
                )
                self.assertIsNone(
                    db.execute(
                        f"SELECT * FROM {table} EXCEPT SELECT * FROM original_{table} LIMIT 1"
                    ).fetchone()
                )
            engine = faces.FaceEngine(self.data / "no-models", folder)
            # The same fast path used by the scanner must settle every photo,
            # including those on which v1 correctly detected no faces.
            self.assertTrue(
                all(
                    engine.copy_cached(db, i, digest)
                    for i, digest in db.execute("SELECT id,hash FROM photos")
                )
            )
            self.assertIsNone(engine.detector)
        finally:
            app.close()


if __name__ == "__main__":
    unittest.main()
