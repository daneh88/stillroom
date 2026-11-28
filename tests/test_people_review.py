"""Durable dismissal, reversible confirmations and per-photo corrections."""

from pathlib import Path
import shutil
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
from catalogue import Catalogue, connect
import faces
import media


class PeopleReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name) / "Catalogue"
        self.library = Catalogue(self.data, ROOT / "engine/models")
        self.addCleanup(lambda: self.library.close())
        self.db = connect(self.library.database)
        self.addCleanup(lambda: self.db.close())
        self.target = self.group()
        self.face(self.target, 1.0)
        self.source = self.group()
        self.first = self.face(self.source, 0.64)
        self.second = self.face(self.source, 0.66)
        self.db.commit()
        self.call("name_person", id=self.target, name="Robin")

    def group(self):
        return self.db.execute("INSERT INTO people DEFAULT VALUES").lastrowid

    def face(self, person, score):
        sequence = self.db.execute("SELECT count(*) FROM photos").fetchone()[0]
        source = ROOT / "tests/fixtures/faces/indoors.jpg"
        path = Path(self.tmp.name) / f"photo-{sequence}.jpg"
        shutil.copyfile(source, path)
        size, mtime = media.signature(path)
        photo = self.db.execute(
            """INSERT INTO photos(path,path_key,folder,folder_key,name,captured,hash,bytes,mtime)
             VALUES(?,?,'.','.',?,'2020-01-01',?,?,?)""",
            (str(path), media.key(path), path.name, media.file_hash(path), size, mtime),
        ).lastrowid
        vec = np.zeros(128, dtype="<f4")
        vec[0], vec[1] = score, (1 - score**2) ** 0.5
        return self.db.execute(
            """INSERT INTO faces(photo_id,person_id,embedding,x,y,w,h)
             VALUES(?,?,?,.1,.1,.2,.2)""",
            (photo, person, vec.tobytes()),
        ).lastrowid

    def call(self, method, **params):
        return self.library.request(method, params)

    def photo(self, face):
        return self.db.execute("SELECT photo_id FROM faces WHERE id=?", (face,)).fetchone()[0]

    def restart(self):
        self.db.close()
        self.library.close()
        self.library = Catalogue(self.data, ROOT / "engine/models")
        self.db = connect(self.library.database)

    def test_person_cover_validates_choice_persists_and_falls_back(self):
        self.call("name_person", id=self.source, name="Alex")

        def portrait():
            person = next(p for p in self.call("people") if p["id"] == self.source)
            return person["faceId"], person["coverFaceId"]

        def choose(face):
            self.call("set_person_cover", id=self.source, faceId=face)

        self.assertEqual(portrait(), (self.first, None))
        choose(self.second)
        self.restart()
        self.assertEqual(portrait(), (self.second, self.second))
        for foreign in (True, self.call("person_faces", id=self.target)[0]["id"]):
            with self.assertRaises(ValueError):
                choose(foreign)
        photo = self.photo(self.second)
        with self.db:
            self.db.execute("UPDATE photos SET available=0 WHERE id=?", (photo,))
        self.assertEqual(portrait(), (self.first, self.second))
        with self.assertRaises(ValueError):
            choose(self.second)
        with self.db:
            self.db.execute("UPDATE photos SET available=1 WHERE id=?", (photo,))
        self.assertEqual(portrait(), (self.second, self.second))
        with self.db:
            self.db.execute("INSERT INTO face_scans VALUES(?,'previous contents')", (photo,))
        self.assertEqual(portrait(), (self.first, self.second))
        self.assertEqual(
            [item["id"] for item in self.call("person_faces", id=self.source)], [self.first]
        )
        with self.assertRaises(ValueError):
            choose(self.second)
        with self.db:
            self.db.execute(
                "UPDATE face_scans SET content_hash=(SELECT hash FROM photos WHERE id=?) WHERE photo_id=?",
                (photo, photo),
            )
        self.assertEqual(portrait(), (self.second, self.second))
        choose(None)
        self.assertEqual(portrait(), (self.first, None))
        choose(self.second)
        self.call("split_face", faceId=self.second)
        self.assertEqual(portrait(), (self.first, None))
        unnamed = self.call("photo_people", id=photo)[0]["personId"]
        with self.assertRaises(ValueError):
            self.call("set_person_cover", id=unnamed, faceId=self.second)

    def test_merging_named_people_preserves_the_intended_cover(self):
        self.call("name_person", id=self.source, name="Alex")
        self.call("set_person_cover", id=self.source, faceId=self.second)
        self.call("merge_people", sourceId=self.source, targetId=self.target)
        self.assertEqual(self.call("people")[0]["coverFaceId"], self.second)
        with self.db:
            group = self.group()
            moved = self.face(group, 0.4)
        self.call("name_person", id=group, name="Taylor")
        self.call("set_person_cover", id=group, faceId=moved)
        self.call("merge_people", sourceId=group, targetId=self.target)
        self.assertEqual(self.call("people")[0]["coverFaceId"], self.second)
        with self.db:
            self.db.execute("DELETE FROM photos WHERE id=?", (self.photo(self.second),))
        self.assertIsNone(self.call("people")[0]["coverFaceId"])

    def test_merging_named_person_into_unnamed_group_keeps_the_name_and_cover(self):
        cover = self.call("person_faces", id=self.target)[0]["id"]
        self.call("set_person_cover", id=self.target, faceId=cover)
        result = self.call("merge_people", sourceId=self.target, targetId=self.source)
        self.assertEqual(result["id"], self.target)
        people = self.call("people")
        self.assertEqual(
            [(p["id"], p["name"], p["count"], p["coverFaceId"]) for p in people],
            [(self.target, "Robin", 3, cover)],
        )

    def test_hide_reopen_restore_and_cached_import(self):
        preview = self.call("preview_match_batch", id=self.target)
        self.assertEqual(preview["count"], 2)
        self.call("set_person_hidden", id=self.source, hidden=True)
        self.restart()
        self.assertEqual([p["id"] for p in self.call("people")], [self.target])
        self.assertEqual(self.call("status")["people"], 1)
        self.assertEqual(self.call("match_suggestion_summary")["totalPending"], 0)
        self.assertEqual(self.call("face_suggestions", id=self.target)["total"], 0)
        self.assertEqual(self.call("hidden_people")[0]["count"], 2)
        self.assertEqual(self.call("photos")["total"], 3)
        with self.assertRaises(ValueError):
            self.call("name_person", id=self.source, name="Old dialog")
        self.call("set_person_hidden", id=self.source, hidden=False)
        self.assertEqual(self.call("match_suggestion_summary")["totalNew"], 2)
        preview = self.call("preview_match_batch", id=self.target)
        self.call("set_person_hidden", id=self.source, hidden=True)
        self.assertEqual(
            self.call("accept_match_batch", id=self.target, token=preview["token"]),
            {"accepted": 0, "skipped": 2},
        )
        # Exact copies and subsequent recognisable imports inherit the hidden group.
        engine = faces.FaceEngine(ROOT / "engine/models", self.data)
        photo = self.photo(self.first)
        _, embedding, *box = self.db.execute(
            "SELECT id,embedding,x,y,w,h FROM faces WHERE id=?", (self.first,)
        ).fetchone()
        self.db.execute("INSERT INTO face_scans VALUES(?,?)", (photo, "test-face"))
        shutil.copyfile(
            ROOT / "tests/fixtures/faces/indoors.jpg", engine.crop_dir / f"{self.first}.jpg"
        )
        copy = self.face(self.source, 0.64)
        copy_photo = self.photo(copy)
        self.db.execute("DELETE FROM faces WHERE id=?", (copy,))
        self.assertTrue(engine.copy_cached(self.db, copy_photo, "test-face"))
        self.assertEqual(
            self.db.execute(
                "SELECT person_id FROM faces WHERE photo_id=?", (copy_photo,)
            ).fetchone()[0],
            self.source,
        )
        profiles = engine.named_profiles(self.db)
        reps = faces.face_matching.unnamed_representatives(self.db, 99999)
        self.assertEqual(
            faces.face_matching.match_import(
                self.db, np.frombuffer(embedding, dtype="<f4"), profiles, reps, set(), 99999
            ),
            self.source,
        )

    def test_ignore_and_undo_are_global_across_tiers_but_scoped_to_one_detection(self):
        other = self.group()
        self.face(other, 1)
        self.db.commit()
        self.call("name_person", id=other, name="Casey")

        def ids(person, strength):
            return [
                item["faceId"]
                for item in self.call("face_suggestions", id=person, strength=strength)["items"]
            ]

        for person in (self.target, other):
            self.assertEqual(ids(person, "strong"), [])
            self.assertCountEqual(ids(person, "weaker"), [self.first, self.second])
        original = self.photo(self.first)
        sibling = self.face(self.source, 0.64)
        self.db.execute("UPDATE faces SET photo_id=? WHERE id=?", (original, sibling))
        self.db.commit()

        def review(decision):
            return self.call(
                "review_face_suggestion",
                id=self.target,
                faceId=self.first,
                sourcePersonId=self.source,
                decision=decision,
            )

        self.assertEqual(review("ignore"), {"ok": True})
        self.assertEqual(review("ignore"), {"ok": True})
        self.restart()
        for person in (self.target, other):
            self.assertCountEqual(ids(person, "weaker"), [sibling, self.second])
        self.assertEqual(
            [item["faceId"] for item in self.call("photo_people", id=original)], [sibling]
        )
        group = next(p for p in self.call("people") if p["id"] == self.source)
        self.assertNotEqual(group["faceId"], self.first)
        with self.assertRaisesRegex(ValueError, "changed"):
            review("confirm")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.call(
                "review_face_suggestion",
                id=other,
                faceId=self.first,
                sourcePersonId=other,
                decision="unignore",
            )
        self.assertEqual(review("unignore"), {"ok": True})
        self.assertEqual(review("unignore"), {"ok": True})
        for person in (self.target, other):
            self.assertCountEqual(ids(person, "weaker"), [self.first, self.second, sibling])
        review("ignore")
        for fid in (self.second, sibling):
            self.call(
                "review_face_suggestion",
                id=other,
                faceId=fid,
                sourcePersonId=self.source,
                decision="ignore",
            )
        self.assertNotIn(self.source, [g["id"] for g in self.call("people")])
        self.assertEqual(self.call("status")["people"], 2)
        self.assertEqual(self.call("hidden_people"), [])
        self.assertTrue(Path(self.call("photos")["items"][0]["path"]).is_file())
        engine = faces.FaceEngine(ROOT / "engine/models", self.data)
        self.db.execute("INSERT INTO face_scans VALUES(?,?)", (original, "same-bytes"))
        self.assertTrue(engine.copy_cached(self.db, original, "same-bytes"))
        self.assertEqual(self.call("photo_people", id=original), [])

    def test_ignored_strong_face_cannot_pass_stale_bulk_or_inherit_album_and_examples(self):
        preview = self.call("preview_match_batch", id=self.target)
        self.assertEqual(preview["count"], 2)
        self.call(
            "review_face_suggestion",
            id=self.target,
            faceId=self.first,
            sourcePersonId=self.source,
            decision="ignore",
        )
        page = self.call("face_suggestions", id=self.target)
        self.assertEqual((page["strongTotal"], page["weakerTotal"], page["total"]), (1, 0, 1))
        self.assertEqual(self.call("match_suggestion_summary")["totalPending"], 1)
        self.assertEqual(
            self.call("accept_match_batch", id=self.target, token=preview["token"]),
            {"accepted": 1, "skipped": 1},
        )
        third = self.face(self.source, 0.42)
        self.db.commit()
        self.call("name_person", id=self.source, name="Jamie")
        self.assertEqual(self.call("face_suggestions", id=self.source)["exampleCount"], 1)
        self.assertEqual(self.call("photos", person=self.source)["total"], 1)
        for query in ("Jamie", "Ja"):
            self.assertEqual(self.call("photos", query=query)["total"], 1)
        self.assertFalse(self.call("photo_people", id=self.photo(self.first)))
        self.assertEqual(
            self.call("person_faces", id=self.source),
            [
                {
                    "id": third,
                    "photoId": self.photo(third),
                    "name": "photo-3.jpg",
                    "captured": "2020-01-01",
                }
            ],
        )
        with self.assertRaisesRegex(ValueError, "changed"):
            self.call(
                "review_face_suggestion",
                id=self.target,
                faceId=self.first,
                sourcePersonId=self.source,
                decision="unignore",
            )
        self.call("merge_people", sourceId=self.source, targetId=self.target)
        self.assertEqual(self.call("photos", person=self.target)["total"], 3)
        album = self.call("create_album", name="Family", personIds=[self.target])["id"]
        self.assertEqual(self.call("photos", album=album)["total"], 3)
        self.assertFalse(
            self.db.execute("SELECT 1 FROM face_examples WHERE face_id=?", (self.first,)).fetchone()
        )

    def test_history_survives_restart_and_excludes_later_correction(self):
        preview = self.call("preview_match_batch", id=self.target)
        self.call("accept_match_batch", id=self.target, token=preview["token"])
        self.restart()
        batch = self.call("recently_accepted")["items"][0]
        self.assertEqual((batch["name"], batch["count"], batch["active"]), ("Robin", 2, 2))
        self.assertEqual(len(self.call("accepted_batch_items", id=batch["id"])["items"]), 2)
        self.call(
            "correct_photo_face",
            id=self.photo(self.first),
            faceId=self.first,
            sourceId=self.target,
            name="Casey",
        )
        self.assertEqual(self.call("undo_face_acceptance", id=batch["id"]), {"undone": 1})
        self.assertEqual(self.call("undo_face_acceptance", id=batch["id"]), {"undone": 0})
        items = self.call("accepted_batch_items", id=batch["id"])["items"]
        self.assertEqual([i["state"] for i in items], ["changed", "undone"])
        self.assertEqual(self.call("photo_people", id=self.photo(self.first))[0]["name"], "Casey")
        self.assertEqual(
            self.call("photo_people", id=self.photo(self.second))[0]["personId"], self.source
        )
        self.assertFalse(
            self.db.execute(
                "SELECT 1 FROM face_examples WHERE face_id=?", (self.second,)
            ).fetchone()
        )
        # Explicitly rejecting the old name persists even if the face is later separated.
        self.assertTrue(
            self.db.execute(
                "SELECT 1 FROM face_dismissals WHERE person_id=? AND face_id=?",
                (self.target, self.first),
            ).fetchone()
        )

    def test_reaffirming_automatic_name_adds_one_measured_example(self):
        auto = self.face(self.target, 0.12)
        photo = self.photo(auto)
        self.db.commit()
        read = lambda: self.call("photo_people", id=photo)[0]["canConfirmExample"]
        self.assertTrue(read())
        self.assertEqual(self.call("face_suggestions", id=self.target)["exampleCount"], 1)
        self.db.execute("INSERT INTO face_scans VALUES(?, 'different contents')", (photo,))
        self.db.commit()
        self.assertFalse(read())
        with self.assertRaisesRegex(ValueError, "photo has changed"):
            self.call(
                "correct_photo_face",
                id=photo,
                sourceId=self.target,
                faceId=auto,
                targetId=self.target,
            )
        self.db.execute(
            "UPDATE face_scans SET content_hash=(SELECT hash FROM photos WHERE id=?) WHERE photo_id=?",
            (photo, photo),
        )
        self.db.commit()
        self.call("correct_photo_face", id=photo, sourceId=self.target, faceId=auto, name="Robin")
        self.call(
            "correct_photo_face", id=photo, sourceId=self.target, faceId=auto, targetId=self.target
        )
        self.assertFalse(read())
        self.assertEqual(self.call("face_suggestions", id=self.target)["exampleCount"], 2)
        self.assertEqual(self.call("recently_accepted")["items"], [])

    def test_reaffirming_group_and_legacy_faces_makes_them_individually_confirmed(self):
        group_face = self.db.execute(
            "SELECT face_id FROM face_examples WHERE origin='group'"
        ).fetchone()[0]
        legacy_face = self.face(self.target, 0.7)
        self.db.execute("INSERT INTO face_examples VALUES(?,'legacy')", (legacy_face,))
        self.db.commit()
        for face in (group_face, legacy_face):
            photo = self.photo(face)
            self.assertTrue(self.call("photo_people", id=photo)[0]["canConfirmExample"])
            self.call(
                "correct_photo_face",
                id=photo,
                sourceId=self.target,
                faceId=face,
                targetId=self.target,
            )
            self.assertEqual(
                self.db.execute(
                    "SELECT origin FROM face_examples WHERE face_id=?", (face,)
                ).fetchone()[0],
                "confirmed",
            )
            self.assertFalse(self.call("photo_people", id=photo)[0]["canConfirmExample"])
        self.assertEqual(self.call("recently_accepted")["items"], [])

    def test_single_undo_and_manual_face_without_fake_reference(self):
        self.call(
            "review_face_suggestion",
            id=self.target,
            faceId=self.second,
            sourcePersonId=self.source,
            decision="confirm",
        )
        batch = self.call("recently_accepted")["items"][0]
        self.call(
            "correct_photo_face",
            id=self.photo(self.second),
            sourceId=self.target,
            faceId=self.second,
            targetId=self.target,
        )
        self.assertEqual(
            self.call("undo_face_acceptance", id=batch["id"], faceId=self.second)["undone"], 1
        )
        photo = self.photo(self.first)
        result = self.call("add_manual_face", id=photo, name="Casey", box=[0.62, 0.2, 0.25, 0.25])
        manual = result["faceId"]
        self.assertTrue((self.data / "faces" / f"{manual}.jpg").is_file())
        rows = self.call("photo_people", id=photo)
        tagged = next(r for r in rows if r["faceId"] == manual)
        pid = tagged["personId"]
        self.assertTrue(tagged["manual"])
        self.assertFalse(tagged["canConfirmExample"])
        self.call("correct_photo_face", id=photo, sourceId=pid, faceId=manual, targetId=pid)
        self.assertEqual(self.call("photos", person=pid)["total"], 1)
        self.assertEqual(self.call("face_suggestions", id=pid)["exampleCount"], 0)
        with self.assertRaisesRegex(ValueError, "existing face"):
            self.call(
                "add_manual_face", id=photo, name="Discarded candidate", box=[0.62, 0.2, 0.25, 0.25]
            )
        self.assertFalse(
            self.db.execute("SELECT 1 FROM people WHERE name='Discarded candidate'").fetchone()
        )
        self.call("correct_photo_face", id=photo, sourceId=pid, faceId=manual, targetId=self.target)
        self.assertEqual(self.call("face_suggestions", id=self.target)["exampleCount"], 1)
        self.call("correct_photo_face", id=photo, sourceId=self.target, faceId=manual, remove=True)
        self.assertEqual(len(self.call("photo_people", id=photo)), 1)
