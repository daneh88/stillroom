"""Exercise bulk match previews and confirmation through a disposable catalogue."""

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
import face_matching
import match_bulk
from catalogue import Catalogue, connect


def vector(axis, strength=1.0):
    values = np.zeros(128, dtype="<f4")
    values[0] = np.sqrt(1 - strength**2)
    values[axis] = strength
    return values.tobytes()


class MatchBatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "data"
        self.library = Catalogue(self.data, ROOT / "engine" / "models")
        self.addCleanup(lambda: self.library.close())
        self.db = connect(self.library.database)
        self.addCleanup(self.db.close)
        self.number = 0
        self.target = self.group()
        self.reference = self.face(self.target, vector(0))
        self.source = self.group()
        self.db.commit()
        self.call("name_person", id=self.target, name="Jamie")

    def call(self, method, **params):
        return self.library.request(method, params)

    def group(self):
        return self.db.execute("INSERT INTO people DEFAULT VALUES").lastrowid

    def face(self, group, embedding, photo=None):
        if photo is None:
            self.number += 1
            name = f"portrait-{self.number}.jpg"
            photo = self.db.execute(
                """INSERT INTO photos(path,path_key,folder,folder_key,name,captured,hash)
                VALUES(?,?,'family','family',?,'2025-01-01',?)""",
                (name, name, name, name),
            ).lastrowid
        return self.db.execute(
            """INSERT INTO faces(photo_id,person_id,embedding,x,y,w,h)
            VALUES(?,?,?,0,0,1,1)""",
            (photo, group, embedding),
        ).lastrowid

    def photo(self, face):
        return self.db.execute("SELECT photo_id FROM faces WHERE id=?", (face,)).fetchone()[0]

    def owner(self, face):
        return self.db.execute("SELECT person_id FROM faces WHERE id=?", (face,)).fetchone()[0]

    def preview(self):
        self.db.commit()
        return self.call("preview_match_batch", id=self.target)

    def accept(self, preview):
        self.db.commit()
        return self.call("accept_match_batch", id=self.target, token=preview["token"])

    def test_photo_dismissal_both_tiers_other_people_bulk_and_undo(self):
        strong = self.face(self.source, vector(1, 0.7))
        photo = self.photo(strong)
        weak = self.face(self.source, vector(2, 0.9), photo)
        already_declined = self.face(self.source, vector(3, 0.8), photo)
        copy = self.face(self.source, vector(4, 0.6))
        unrelated = self.face(self.source, vector(5, 0.6))
        rival = self.group()
        self.face(rival, vector(6))
        rival_face = self.face(self.source, vector(6, 0.99), photo)
        digest = self.db.execute("SELECT hash FROM photos WHERE id=?", (photo,)).fetchone()[0]
        self.db.execute("UPDATE photos SET hash=? WHERE id=?", (digest, self.photo(copy)))
        self.db.commit()
        self.call("name_person", id=rival, name="Morgan")
        strong_page = lambda: self.call("face_suggestions", id=self.target)
        weak_page = lambda: self.call("face_suggestions", id=self.target, strength="weaker")
        candidate = next(row for row in strong_page()["items"] if row["faceId"] == strong)
        self.assertEqual(candidate["photoHash"], digest)
        review = dict(id=self.target, faceId=strong, sourcePersonId=self.source, photoHash=digest)
        self.call(
            "review_face_suggestion",
            id=self.target,
            faceId=already_declined,
            sourcePersonId=self.source,
            decision="dismiss",
        )
        before = self.preview()
        self.assertEqual((before["count"], before["conflicts"]), (2, 1))
        saved = self.call("review_face_suggestion", decision="dismiss_photo", **review)
        self.assertEqual(
            self.call("review_face_suggestion", decision="dismiss_photo", **review), saved
        )
        self.assertEqual([row["faceId"] for row in strong_page()["items"]], [unrelated])
        self.assertEqual(weak_page()["total"], 0)
        self.assertEqual(
            [row["faceId"] for row in self.call("face_suggestions", id=rival)["items"]],
            [rival_face],
        )
        self.assertEqual(self.call("match_suggestion_summary")["totalPending"], 2)
        self.assertEqual(self.accept(before), {"accepted": 1, "skipped": 1})
        self.assertEqual(self.owner(copy), self.source)
        self.library.close()
        self.library = Catalogue(self.data, ROOT / "engine" / "models")
        self.assertEqual(strong_page()["total"], 0)
        undo = dict(decision="undo_dismiss_photo", undoToken=saved["undoToken"], **review)
        self.call("review_face_suggestion", **undo)
        self.call("review_face_suggestion", **undo)
        self.assertEqual(
            {r["faceId"] for r in strong_page()["items"]}
            | {r["faceId"] for r in weak_page()["items"]},
            {strong, weak, copy},
        )
        self.call("review_face_suggestion", decision="dismiss_photo", **review)
        with self.assertRaisesRegex(ValueError, "changed"):
            self.call("review_face_suggestion", **undo)
        self.assertEqual(strong_page()["total"], 0)

    def test_photo_dismissal_stale_content_merge_and_reimport(self):
        from faces import FaceEngine

        declined = self.face(self.source, vector(1, 0.7))
        photo = self.photo(declined)
        self.db.commit()
        [candidate] = self.call("face_suggestions", id=self.target)["items"]
        digest = candidate["photoHash"]
        request = dict(
            id=self.target,
            faceId=declined,
            sourcePersonId=self.source,
            photoHash=digest,
            decision="dismiss_photo",
        )
        self.db.execute("UPDATE photos SET hash='replacement' WHERE id=?", (photo,))
        self.db.commit()
        with self.assertRaisesRegex(ValueError, "changed"):
            self.call("review_face_suggestion", **request)
        self.db.execute("UPDATE photos SET hash=? WHERE id=?", (digest, photo))
        self.db.commit()
        self.call("review_face_suggestion", **request)
        merged = self.group()
        self.face(merged, vector(0))
        self.db.commit()
        self.call("name_person", id=merged, name="Surviving name")
        self.call("merge_people", sourceId=self.target, targetId=merged)
        self.db.execute("DELETE FROM photos WHERE id=?", (photo,))
        another = self.face(self.source, vector(1, 0.7))
        self.db.execute("UPDATE photos SET hash=? WHERE id=?", (digest, self.photo(another)))
        self.db.commit()
        self.assertEqual(self.call("face_suggestions", id=merged)["total"], 0)
        # Manual assignment to a different exact copy is still allowed. Neither
        # a new detection nor exact-copy cache reuse may assign it automatically.
        self.call(
            "correct_photo_face",
            id=self.photo(another),
            faceId=another,
            sourceId=self.source,
            targetId=merged,
        )
        self.assertEqual(self.owner(another), merged)
        engine = FaceEngine(ROOT / "engine/models", self.data)
        sample = np.frombuffer(vector(0), dtype="<f4")
        image = Image.new("RGB", (80, 80))
        engine._detect = lambda _: [((0, 0, 1, 1), sample)]
        remaining = self.group()
        test_face = self.face(remaining, vector(2))
        new_photo = self.photo(test_face)
        self.db.execute("DELETE FROM faces WHERE id=?", (test_face,))
        self.db.execute("UPDATE photos SET hash=? WHERE id=?", (digest, new_photo))
        engine.process(self.db, new_photo, image, digest)
        self.assertNotEqual(
            self.db.execute(
                "SELECT person_id FROM faces WHERE photo_id=?", (new_photo,)
            ).fetchone()[0],
            merged,
        )
        # Force an explicitly assigned positive exact-copy peer with priority.
        self.db.execute("INSERT INTO face_scans VALUES(?,?)", (self.photo(another), digest))
        Image.new("RGB", (20, 20)).save(engine.crop_dir / f"{another}.jpg")
        next_face = self.face(remaining, vector(2))
        next_copy = self.photo(next_face)
        self.db.execute("DELETE FROM faces WHERE id=?", (next_face,))
        self.db.execute("UPDATE photos SET hash=? WHERE id=?", (digest, next_copy))
        self.assertTrue(engine.copy_cached(self.db, next_copy, digest))
        self.assertNotEqual(
            self.db.execute(
                "SELECT person_id FROM faces WHERE photo_id=?", (next_copy,)
            ).fetchone()[0],
            merged,
        )

    def test_accepts_beyond_display_limit_updates_album_and_future_imports(self):
        candidates = [self.face(self.source, vector(2, 0.80)) for _ in range(157)]
        self.db.commit()
        album = self.call("create_album", name="Jamie", personIds=[self.target])["id"]
        self.assertEqual(
            len(self.call("face_suggestions", id=self.target, limit=100)["items"]), 100
        )
        preview = self.preview()
        self.assertEqual(
            (preview["id"], preview["count"], preview["conflicts"]), (self.target, 157, 0)
        )
        self.assertEqual(self.call("photos", album=album)["total"], 1)
        with patch.object(face_matching, "_rank", wraps=face_matching._rank) as rank:
            self.assertEqual(self.accept(preview), {"accepted": 157, "skipped": 0})
            self.assertEqual(rank.call_count, 1)
        self.assertEqual(self.call("photos", album=album)["total"], 158)
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM face_examples WHERE origin='confirmed'"
            ).fetchone()[0],
            157,
        )
        self.assertFalse(
            self.db.execute("SELECT 1 FROM people WHERE id=?", (self.source,)).fetchone()
        )
        # A later import resembles the new age example. Its similarity to the
        # original reference is zero.
        later = np.frombuffer(vector(2), dtype="<f4")
        self.assertEqual(
            face_matching.match_import(
                self.db, later, face_matching.NamedProfiles(self.db), ([], []), set(), 999
            ),
            self.target,
        )
        self.call("split_face", faceId=candidates[0])
        with patch.object(face_matching, "_rank", side_effect=AssertionError("replayed a receipt")):
            self.assertEqual(self.accept(preview), {"accepted": 157, "skipped": 0})
        self.assertNotEqual(self.owner(candidates[0]), self.target)
        self.assertEqual(self.call("photos", album=album)["total"], 157)

    def test_stale_membership_decisions_changed_embedding_and_same_photo_conflicts(self):
        confirmed = self.face(self.source, vector(1, 0.8))
        moved = self.face(self.source, vector(2, 0.8))
        dismissed = self.face(self.source, vector(3, 0.8))
        duplicate_of_dismissed = self.face(self.source, vector(3, 0.8))
        changed = self.face(self.source, vector(4, 0.8))
        unavailable = self.face(self.source, vector(5, 0.8))
        ambiguous = self.face(self.source, vector(6, 0.8))
        conflict = self.face(self.source, vector(7, 0.8))
        conflict2 = self.face(self.source, vector(8, 0.8), self.photo(conflict))
        future_suggestion = self.face(self.source, vector(1))
        preview = self.preview()
        self.assertEqual((preview["count"], preview["conflicts"]), (7, 2))
        self.call(
            "review_face_suggestion",
            id=self.target,
            faceId=dismissed,
            sourcePersonId=self.source,
            decision="dismiss",
        )
        new_group = self.group()
        self.db.execute("UPDATE faces SET person_id=? WHERE id=?", (new_group, moved))
        self.db.execute("UPDATE faces SET embedding=? WHERE id=?", (vector(9, 0.8), changed))
        self.db.execute("UPDATE photos SET available=0 WHERE id=?", (self.photo(unavailable),))
        late_conflict = self.face(self.source, vector(10, 0.8), self.photo(ambiguous))
        later_face = self.face(self.source, vector(11, 0.8))
        self.assertEqual(self.accept(preview), {"accepted": 1, "skipped": 6})
        self.assertEqual(self.owner(confirmed), self.target)
        self.assertEqual(self.owner(moved), new_group)
        for face in (
            dismissed,
            duplicate_of_dismissed,
            changed,
            unavailable,
            ambiguous,
            conflict,
            conflict2,
            future_suggestion,
            late_conflict,
            later_face,
        ):
            self.assertEqual(self.owner(face), self.source)
        remaining = self.call("face_suggestions", id=self.target, limit=100)["items"]
        self.assertIn(future_suggestion, {item["faceId"] for item in remaining})

    def test_commit_failure_rolls_back_every_write_then_same_token_retries(self):
        first = self.face(self.source, vector(1, 0.8))
        second = self.face(self.source, vector(2, 0.8))
        preview = self.preview()
        self.db.executescript(
            """CREATE TABLE bad_commit(person_id INTEGER REFERENCES people(id)
                DEFERRABLE INITIALLY DEFERRED);
            CREATE TRIGGER fail_confirmation AFTER INSERT ON face_examples WHEN NEW.origin='confirmed'
            BEGIN INSERT INTO bad_commit VALUES(-1); END;"""
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.accept(preview)
        self.assertEqual([self.owner(first), self.owner(second)], [self.source, self.source])
        self.assertEqual(self.db.execute("SELECT count(*) FROM face_examples").fetchone()[0], 1)
        self.db.execute("DROP TRIGGER fail_confirmation")
        self.assertEqual(self.accept(preview), {"accepted": 2, "skipped": 0})

    def test_weaker_sibling_blocks_strong_batch_and_tiers_page_independently(self):
        many = [self.face(self.source, vector(2, 0.7)) for _ in range(103)]
        conflicted = many[-1]
        weak = self.face(self.source, vector(3, 0.9), self.photo(conflicted))
        borderline = self.face(self.source, vector(4, 0.9))
        preview = self.preview()
        self.assertEqual((preview["count"], preview["conflicts"]), (102, 1))
        for tier, expected in (("strong", many), ("weaker", [weak, borderline])):
            page = self.call("face_suggestions", id=self.target, strength=tier, limit=100)
            self.assertEqual(
                (page["strongTotal"], page["weakerTotal"], page["total"]), (103, 2, len(expected))
            )
            self.assertEqual([v["faceId"] for v in page["items"]], expected[:100])
            self.assertEqual({v["strength"] for v in page["items"]}, {tier})
        self.assertEqual(self.accept(preview), {"accepted": 102, "skipped": 0})
        for fid in (weak, borderline, conflicted):
            self.assertEqual(self.owner(fid), self.source)

    def test_new_first_reaches_unseen_beyond_limit_and_keeps_eligible_cards_in_order(self):
        top = [self.face(self.source, vector(1, 0.4)) for _ in range(100)]
        newer = self.face(self.source, vector(2, 0.7))
        newest = self.face(self.source, vector(3, 0.8))
        self.db.commit()
        self.call("mark_match_suggestions_seen", id=self.target, faceIds=top)

        def page(**options):
            result = self.call("face_suggestions", id=self.target, limit=4, **options)
            return (
                [item["faceId"] for item in result["items"]],
                result["total"],
                result["exampleCount"],
            )

        self.assertEqual(page(), (top[:4], 102, 1))
        self.assertEqual(page(newFirst=True), ([newer, newest, *top[:2]], 102, 1))
        self.call("mark_match_suggestions_seen", id=self.target, faceIds=[newest])
        self.db.execute("UPDATE photos SET available=0 WHERE id=?", (self.photo(top[1]),))
        self.db.commit()
        keep = [newest, top[2], top[2], top[1], self.reference]
        self.assertEqual(
            page(newFirst=True, retainFaceIds=keep), ([newest, top[2], newer, top[0]], 101, 1)
        )
        self.assertEqual(page(retainFaceIds=keep), ([top[0], *top[2:5]], 101, 1))
        for options in (
            {"strength": "all"},
            {"strength": None},
            {"newFirst": 1},
            {"newFirst": None},
            {"retainFaceIds": None},
            {"retainFaceIds": "1"},
            {"retainFaceIds": [0]},
            {"retainFaceIds": [True]},
            {"retainFaceIds": [2**63]},
            {"retainFaceIds": [1] * 101},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                page(**options)

    def test_expired_evicted_other_person_and_previous_session_tokens(self):
        self.face(self.source, vector(1, 0.8))
        token = self.preview()["token"]
        with self.assertRaisesRegex(ValueError, "preview"):
            self.call("accept_match_batch", id=self.source, token=token)
        for _ in range(match_bulk.MatchBatches.MAX_BATCHES):
            self.preview()
        with self.assertRaisesRegex(ValueError, "preview"):
            self.call("accept_match_batch", id=self.target, token=token)
        with patch("match_bulk.monotonic", return_value=5):
            expired = self.preview()
        with patch("match_bulk.monotonic", return_value=5 + match_bulk.MatchBatches.LIFETIME):
            with self.assertRaisesRegex(ValueError, "preview"):
                self.accept(expired)
        preview = self.preview()
        self.library.close()
        self.library = Catalogue(self.data, ROOT / "engine" / "models")
        with self.assertRaisesRegex(ValueError, "preview"):
            self.accept(preview)
        self.assertEqual(self.accept(self.preview()), {"accepted": 1, "skipped": 0})


if __name__ == "__main__":
    unittest.main()
