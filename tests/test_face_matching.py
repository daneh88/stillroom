"""Persistent review decisions and multi-example recognition, with controlled embeddings."""

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
import faces


def vector(axis, other=0, strength=1.0):
    sample = np.zeros(128, dtype="<f4")
    sample[axis] = strength
    if strength < 1:
        sample[other] = np.sqrt(1 - strength**2)
    return sample


class FaceReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.db = self.connect()
        self.addCleanup(lambda: self.db.close())
        self.db.execute(
            "CREATE TABLE photos(id INTEGER PRIMARY KEY,available INTEGER DEFAULT 1,hash TEXT DEFAULT 'test',"
            "name TEXT DEFAULT 'portrait.jpg',captured TEXT DEFAULT '2025-07-03')"
        )
        faces.init_schema(self.db)
        self.engine = faces.FaceEngine(self.path, self.path)
        self.box = (0.2, 0.1, 0.35, 0.4)

    def connect(self):
        db = sqlite3.connect(self.path / "catalogue.sqlite3")
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def group(self):
        return self.db.execute("INSERT INTO people DEFAULT VALUES").lastrowid

    def face(self, owner, sample, photo=None):
        if photo is None:
            photo = self.db.execute("INSERT INTO photos DEFAULT VALUES").lastrowid
        return self.db.execute(
            "INSERT INTO faces(photo_id,person_id,embedding,x,y,w,h) " "VALUES(?,?,?,?,?,?,?)",
            (photo, owner, sample.tobytes(), *self.box),
        ).lastrowid

    def import_vector(self, sample):
        photo = self.db.execute("INSERT INTO photos DEFAULT VALUES").lastrowid
        self.db.execute("UPDATE photos SET hash=? WHERE id=?", (str(photo), photo))
        self.engine._detect = lambda _: [(self.box, sample)]
        self.engine.process(self.db, photo, Image.new("RGB", (80, 80)), str(photo))
        return self.db.execute(
            "SELECT id,person_id FROM faces WHERE photo_id=?", (photo,)
        ).fetchone()

    def test_middle_reference_review_confirmation_and_future_import(self):
        target = self.group()
        for axis in (0, 1, 1, 2):
            self.face(target, vector(axis))
        faces.name_person(self.db, target, "Jo")
        source = self.group()
        candidate = self.face(source, vector(1, 4, 0.44))
        unrelated = self.face(source, vector(7))
        automatic, owner = self.import_vector(vector(1, 6, 0.68))
        self.assertEqual(owner, target)
        self.assertFalse(
            self.db.execute("SELECT 1 FROM face_examples WHERE face_id=?", (automatic,)).fetchone()
        )
        page = faces.find_suggestions(self.db, target, 16, strength="weaker")
        self.assertEqual((page["exampleCount"], page["total"]), (3, 1))
        self.assertEqual(page["items"][0]["faceId"], candidate)
        self.assertEqual(page["items"][0]["sourcePersonId"], source)
        # Repeating a read never moves a face. The separate sibling in the same
        # old cluster must stay there even when we accept the candidate.
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM faces WHERE person_id=?", (source,)).fetchone()[
                0
            ],
            2,
        )
        for _ in range(2):
            self.assertEqual(
                faces.review_suggestion(self.db, target, candidate, source, "confirm"), {"ok": True}
            )
        self.assertEqual(
            self.db.execute("SELECT person_id FROM faces WHERE id=?", (unrelated,)).fetchone()[0],
            source,
        )
        self.assertEqual(
            faces.find_suggestions(self.db, target, 16, strength="weaker")["exampleCount"], 4
        )
        _, later_owner = self.import_vector(vector(4, 5, 0.82))
        self.assertEqual(
            later_owner, target, "Only the newly confirmed example resembles this import."
        )
        _, drift = self.import_vector(vector(6))
        self.assertNotEqual(
            drift, target, "An unreviewed automatic assignment cannot start a chain."
        )

    def test_dismissal_same_photo_rival_and_stale_review(self):
        target, sibling, source = self.group(), self.group(), self.group()
        self.face(target, vector(0))
        self.face(sibling, vector(1))
        faces.name_person(self.db, target, "A")
        faces.name_person(self.db, sibling, "B")
        candidate = self.face(source, vector(0, 2, 0.44))
        self.face(source, vector(0, 1, 0.45))  # clearly stronger rival
        duplicate = self.face(source, vector(0, 2, 0.44))
        photo = self.db.execute("INSERT INTO photos DEFAULT VALUES").lastrowid
        self.face(target, vector(0), photo)
        self.face(source, vector(0, 3, 0.49), photo)
        self.assertEqual(
            {
                i["faceId"]
                for i in faces.find_suggestions(self.db, target, 16, strength="weaker")["items"]
            },
            {candidate, duplicate},
        )
        with self.db:
            faces.review_suggestion(self.db, target, candidate, source, "dismiss")
        self.db.close()
        self.db = self.connect()
        faces.init_schema(self.db)
        self.assertEqual(faces.find_suggestions(self.db, target, 16, strength="weaker")["total"], 0)
        faces.review_suggestion(self.db, target, candidate, source, "dismiss")
        with self.assertRaisesRegex(ValueError, "changed"):
            faces.review_suggestion(self.db, target, candidate, source, "confirm")
        eligible = self.face(source, vector(0, 4, 0.44))
        moved = self.group()
        self.db.execute("UPDATE faces SET person_id=? WHERE id=?", (moved, eligible))
        with self.assertRaisesRegex(ValueError, "changed"):
            faces.review_suggestion(self.db, target, eligible, source, "confirm")
        faces.name_person(self.db, moved, "Someone else")
        with self.assertRaisesRegex(ValueError, "changed"):
            faces.review_suggestion(self.db, target, eligible, moved, "confirm")
        self.assertFalse(faces.find_suggestions(self.db, target, 16, strength="weaker")["items"])

    def test_upgrade_seeds_once_and_cache_observes_removals_and_manual_corrections(self):
        target, source = self.group(), self.group()
        ids = [self.face(target, vector(axis)) for axis in (0, 1, 2)]
        self.db.execute("UPDATE people SET name='Existing' WHERE id=?", (target,))
        # Recreate the old schema footprint without touching a face assignment.
        self.db.execute("DELETE FROM face_profile_state")
        faces.init_schema(self.db)
        self.assertEqual(
            self.db.execute("SELECT origin FROM face_examples ORDER BY face_id").fetchall(),
            [("legacy",)] * 3,
        )
        new, owner = self.import_vector(vector(1, 4, 0.7))
        self.assertEqual(owner, target)
        faces.init_schema(self.db)
        self.assertFalse(
            self.db.execute("SELECT 1 FROM face_examples WHERE face_id=?", (new,)).fetchone()
        )
        self.db.execute(
            "UPDATE photos SET available=0 WHERE id=(SELECT photo_id FROM faces WHERE id=?)",
            (ids[1],),
        )
        self.assertEqual(len(self.engine.named_profiles(self.db).vectors), 2)
        self.db.execute("UPDATE photos SET available=1")
        faces.split_face(self.db, ids[1])
        self.assertEqual(len(self.engine.named_profiles(self.db).vectors), 2)
        self.assertEqual(
            self.db.execute(
                "SELECT face_id FROM face_dismissals WHERE person_id=?", (target,)
            ).fetchall(),
            [(ids[1],)],
        )
        self.face(source, vector(3))
        faces.merge_people(self.db, source, target)
        self.assertEqual(len(self.engine.named_profiles(self.db).vectors), 3)

    def test_exact_copies_follow_later_review_and_never_override_conflicting_corrections(self):
        target, unknown = self.group(), self.group()
        self.face(target, vector(0))
        faces.name_person(self.db, target, "Jo")
        # The earliest scan is still unnamed. The user confirmed a second
        # copy. A third copy should be able to use that explicit evidence.
        first = self.face(unknown, vector(0, 1, 0.45))
        second = self.face(unknown, vector(0, 1, 0.45))
        for face in (first, second):
            self.db.execute(
                "UPDATE photos SET hash='same' WHERE id=(SELECT photo_id FROM faces WHERE id=?)",
                (face,),
            )
            self.db.execute(
                "INSERT INTO face_scans SELECT photo_id,'same' FROM faces WHERE id=?", (face,)
            )
            Image.new("RGB", (12, 12)).save(self.engine.crop_dir / f"{face}.jpg")
        faces.review_suggestion(self.db, target, second, unknown, "confirm")
        photo = self.db.execute("INSERT INTO photos(hash) VALUES('same')").lastrowid
        self.assertTrue(self.engine.copy_cached(self.db, photo, "same"))
        self.assertEqual(
            self.db.execute("SELECT person_id FROM faces WHERE photo_id=?", (photo,)).fetchone()[0],
            target,
        )
        # If the owner later separates that identical face, keep the new
        # conflicting copy unnamed. The previous photos keep their decisions.
        new_face = self.db.execute("SELECT id FROM faces WHERE photo_id=?", (photo,)).fetchone()[0]
        faces.split_face(self.db, new_face)
        next_photo = self.db.execute("INSERT INTO photos(hash) VALUES('same')").lastrowid
        self.assertTrue(self.engine.copy_cached(self.db, next_photo, "same"))
        self.assertNotEqual(
            self.db.execute(
                "SELECT person_id FROM faces WHERE photo_id=?", (next_photo,)
            ).fetchone()[0],
            target,
        )
        self.assertEqual(
            self.db.execute("SELECT person_id FROM faces WHERE id=?", (second,)).fetchone()[0],
            target,
        )

    def test_dismissals_follow_merged_identity_and_tied_imports_stay_unnamed(self):
        target, alternate, sibling, source = [self.group() for _ in range(4)]
        self.face(target, vector(0))
        self.face(alternate, vector(1))
        self.face(sibling, vector(2))
        faces.name_person(self.db, target, "Jo")
        faces.name_person(self.db, alternate, "Also Jo")
        faces.name_person(self.db, sibling, "Another person")
        declined = self.face(source, vector(1, 3, 0.46))
        faces.review_suggestion(self.db, alternate, declined, source, "dismiss")
        faces.merge_people(self.db, alternate, target)
        self.assertFalse(faces.find_suggestions(self.db, target, 16, strength="weaker")["items"])
        self.assertEqual(
            self.db.execute(
                "SELECT person_id FROM face_dismissals WHERE face_id=?", (declined,)
            ).fetchone()[0],
            target,
        )
        _, uncertain = self.import_vector(vector(0, 2, np.sqrt(0.5)))
        self.assertNotIn(uncertain, (target, sibling))
        # A child and sibling are both plausible here. Only review can add
        # that face to a named group.
        self.assertEqual(faces.find_suggestions(self.db, target, 16, strength="weaker")["total"], 1)
        self.assertEqual(
            faces.find_suggestions(self.db, sibling, 16, strength="weaker")["total"], 1
        )
