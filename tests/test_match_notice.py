"""Unread suggestion counts must track the same faces people can review."""

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
import faces
import match_notice


def vector(*coordinates):
    values = np.zeros(128, dtype="<f4")
    for axis, weight in coordinates:
        values[axis] = weight
    return (values / np.linalg.norm(values)).tobytes()


class MatchNoticeTests(unittest.TestCase):
    def test_individual_rejection_reorders_weaker_faces_without_hiding_them(self):
        other_group = self.db.execute("INSERT INTO people DEFAULT VALUES").lastrowid
        rejected = self.face(other_group, vector((0, 0.49), (2, 0.84), (3, 0.24)))
        similar = self.face(self.unknown, vector((0, 0.48), (2, 0.88)))
        other = self.face(self.unknown, vector((0, 0.44), (4, 0.9)))
        strong = self.face(self.unknown, vector((0, 0.75), (2, 0.66)))
        self.db.execute("UPDATE photos SET hash='photo-'||id")
        photo = self.db.execute("SELECT photo_id FROM faces WHERE id=?", (rejected,)).fetchone()[0]

        def weaker_ids():
            return [
                item["faceId"]
                for item in faces.find_suggestions(self.db, self.alex, strength="weaker")["items"]
            ]

        faces.review_suggestion(self.db, self.alex, rejected, other_group, "dismiss")
        self.assertEqual(weaker_ids(), [other, similar])
        self.assertEqual(faces.find_suggestions(self.db, self.alex)["items"][0]["faceId"], strong)
        self.assertEqual(match_notice.summary(self.db)["totalPending"], 1)

        # Global/other-person decisions and the same original do not teach an
        # additional negative example for the named person.
        for sql, args in (
            ("UPDATE photos SET available=0 WHERE id=?", (photo,)),
            ("INSERT INTO face_scans VALUES(?,'replaced-bytes')", (photo,)),
            ("INSERT INTO ignored_faces VALUES(?)", (rejected,)),
            ("INSERT INTO hidden_people VALUES(?)", (other_group,)),
            (
                "UPDATE photos SET hash=(SELECT hash FROM photos WHERE id=(SELECT photo_id FROM faces WHERE id=?)) WHERE id=?",
                (similar, photo),
            ),
        ):
            with self.subTest(sql=sql):
                self.db.execute("SAVEPOINT changed")
                self.db.execute(sql, args)
                self.assertEqual(weaker_ids(), [similar, other])
                self.db.execute("ROLLBACK TO changed")
                self.db.execute("RELEASE changed")
        self.db.execute(
            "UPDATE face_dismissals SET person_id=? WHERE face_id=?", (self.robin, rejected)
        )
        self.db.execute(
            "INSERT INTO photo_match_dismissals VALUES(?,?,?)",
            ("photo-" + str(photo), self.alex, "token"),
        )
        self.assertEqual(weaker_ids(), [similar, other])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "library.db"
        self.db = self.connect()
        self.addCleanup(lambda: self.db.close())
        self.db.execute(
            "CREATE TABLE photos(id INTEGER PRIMARY KEY,available INTEGER DEFAULT 1,hash TEXT DEFAULT 'test',"
            "name TEXT DEFAULT 'face.jpg',captured TEXT DEFAULT '2025-01-01',phash TEXT)"
        )
        faces.init_schema(self.db)
        self.alex = self.named("Alex", 0)
        self.robin = self.named("Robin", 1)
        self.unknown = self.db.execute("INSERT INTO people DEFAULT VALUES").lastrowid
        match_notice.init_schema(self.db)

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def face(self, person_id, embedding, photo_id=None):
        if photo_id is None:
            photo_id = self.db.execute("INSERT INTO photos DEFAULT VALUES").lastrowid
        return self.db.execute(
            """INSERT INTO faces(photo_id,person_id,embedding,x,y,w,h)
            VALUES(?,?,?,0,0,1,1)""",
            (photo_id, person_id, embedding),
        ).lastrowid

    def named(self, name, axis):
        person_id = self.db.execute("INSERT INTO people DEFAULT VALUES").lastrowid
        self.face(person_id, vector((axis, 1)))
        faces.name_person(self.db, person_id, name)
        return person_id

    def test_summary_matches_review_and_handles_exclusions(self):
        shared = self.face(self.unknown, vector((0, 1), (1, 1)))
        rejected = self.face(self.unknown, vector((0, 1), (3, 2)))
        self.face(self.unknown, vector((0, 1), (3, 2)))
        faces.review_suggestion(self.db, self.alex, rejected, self.unknown, "dismiss")
        rival = self.face(self.unknown, vector((0, 0.5), (1, 1)))
        self.face(self.unknown, vector((2, 1)))
        unavailable = self.face(self.unknown, vector((0, 1)))
        self.db.execute(
            "UPDATE photos SET available=0 WHERE id=(SELECT photo_id FROM faces WHERE id=?)",
            (unavailable,),
        )
        alex_photo = self.db.execute(
            "SELECT photo_id FROM faces WHERE person_id=?", (self.alex,)
        ).fetchone()[0]
        self.face(self.unknown, vector((0, 1)), alex_photo)

        expected = set()
        for pid in (self.alex, self.robin):
            page = faces.find_suggestions(self.db, pid, 100)
            expected.update((pid, i["faceId"]) for i in page["items"])
        self.assertEqual(expected, {(self.robin, rival)})
        for pid in (self.alex, self.robin):
            weak = faces.find_suggestions(self.db, pid, 100, strength="weaker")
            self.assertIn(shared, [item["faceId"] for item in weak["items"]])
        self.assertEqual(set(match_notice._candidate_pairs(self.db)), expected)
        self.assertEqual(
            match_notice.summary(self.db),
            {
                "totalNew": 1,
                "totalPending": 1,
                "people": [{"id": self.robin, "newCount": 1, "count": 1}],
            },
        )
        self.assertEqual(
            match_notice.mark_seen(self.db, self.alex, [rival, rejected, unavailable]),
            {"ok": True, "marked": 0},
        )

    def test_partial_page_seen_per_person_reopen_and_import(self):
        for _ in range(105):
            self.face(self.unknown, vector((0, 1), (1, 0.7)))
            self.face(self.unknown, vector((0, 0.3), (1, 1)))
        page = faces.find_suggestions(self.db, self.alex, 100)["items"]
        displayed = [i["faceId"] for i in page]
        self.assertEqual(len(displayed), 100)
        for marked in (100, 0):
            self.assertEqual(
                match_notice.mark_seen(self.db, self.alex, displayed),
                {"ok": True, "marked": marked},
            )
        self.db.commit()
        self.db.close()
        self.db = self.connect()
        match_notice.init_schema(self.db)
        self.face(self.unknown, vector((0, 1), (4, 1)))
        self.assertEqual(
            match_notice.summary(self.db),
            {
                "totalNew": 111,
                "totalPending": 211,
                "people": [
                    {"id": self.alex, "newCount": 6, "count": 106},
                    {"id": self.robin, "newCount": 105, "count": 105},
                ],
            },
        )
        faces.review_suggestion(self.db, self.alex, displayed[0], self.unknown, "confirm")
        # Each review affects only the named person and face in that decision.
        self.assertEqual(
            match_notice.summary(self.db),
            {
                "totalNew": 111,
                "totalPending": 210,
                "people": [
                    {"id": self.alex, "newCount": 6, "count": 105},
                    {"id": self.robin, "newCount": 105, "count": 105},
                ],
            },
        )

    def test_reads_writes_merge_and_cascade(self):
        candidate = self.face(self.unknown, vector((0, 1), (3, 1)))
        totals = match_notice.summary(self.db)
        self.assertEqual(match_notice.summary(self.db), totals)
        self.assertEqual(
            match_notice.mark_seen(self.db, self.alex, [candidate, candidate]),
            {"ok": True, "marked": 1},
        )
        faces.merge_people(self.db, self.alex, self.robin, match_notice.merge_person)
        self.assertEqual(
            match_notice.summary(self.db),
            {
                "totalNew": 0,
                "totalPending": 1,
                "people": [{"id": self.robin, "newCount": 0, "count": 1}],
            },
        )
        self.db.execute(
            "DELETE FROM photos WHERE id=(SELECT photo_id FROM faces WHERE id=?)", (candidate,)
        )
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM face_suggestion_seen").fetchone()[0], 0
        )
        self.assertEqual(
            match_notice.summary(self.db), {"totalNew": 0, "totalPending": 0, "people": []}
        )
        self.assertEqual(
            match_notice.mark_seen(self.db, self.alex, [candidate]), {"ok": True, "marked": 0}
        )

    def test_rescan_uses_latest_references_preserves_decisions_and_reports_both_tiers(self):
        group_photo = self.db.execute("INSERT INTO photos DEFAULT VALUES").lastrowid
        seen = self.face(self.unknown, vector((0, 1), (3, 0.4)), group_photo)
        self.face(self.unknown, vector((0, 1), (1, 1)), group_photo)  # plausible for either person
        match_notice.mark_seen(self.db, self.alex, [seen])
        rejected = self.face(self.unknown, vector((0, 1), (4, 0.6)))
        faces.review_suggestion(self.db, self.alex, rejected, self.unknown, "dismiss")
        for _ in range(2):
            photo = self.db.execute("INSERT INTO photos(hash) VALUES('identical')").lastrowid
            copy = self.face(self.unknown, vector((1, 1), (5, 0.25)), photo)
        faces.review_suggestion(
            self.db, self.robin, copy, self.unknown, "dismiss_photo", photo_hash="identical"
        )
        ignored = self.face(self.unknown, vector((1, 1), (4, 0.3)))
        faces.review_suggestion(self.db, self.robin, ignored, self.unknown, "ignore")
        hidden = self.db.execute("INSERT INTO people DEFAULT VALUES").lastrowid
        self.face(hidden, vector((1, 1)))
        self.db.execute("INSERT INTO hidden_people VALUES(?)", (hidden,))
        missing = self.db.execute("INSERT INTO photos(available) VALUES(0)").lastrowid
        self.face(self.unknown, vector((1, 1)), missing)
        occupied = self.db.execute(
            "SELECT photo_id FROM faces WHERE person_id=?", (self.alex,)
        ).fetchone()[0]
        self.face(self.unknown, vector((0, 1)), occupied)
        self.face(self.unknown, b"")  # manually drawn region has no recognition vector
        self.face(self.unknown, vector((2, 1)))

        writes = self.db.total_changes
        report = match_notice.rescan(self.db)
        self.assertEqual(
            report,
            dict(
                scannedFaces=7,
                scannedPhotos=6,
                namedProfiles=2,
                strongTotal=1,
                weakerTotal=2,
                supportedTotal=0,
                totalNew=0,
                people=[
                    dict(id=self.alex, strongCount=1, weakerCount=1, supportedCount=0, newCount=0),
                    dict(id=self.robin, strongCount=0, weakerCount=1, supportedCount=0, newCount=0),
                ],
            ),
        )
        self.assertEqual(self.db.total_changes, writes)
        pat = self.named("Pat", 2)
        next_report = match_notice.rescan(self.db)
        self.assertEqual(next_report["namedProfiles"], 3)
        self.assertEqual(
            next_report["people"],
            report["people"]
            + [dict(id=pat, strongCount=1, weakerCount=0, supportedCount=0, newCount=1)],
        )
        self.assertEqual(next_report["totalNew"], 1)
        self.assertEqual(match_notice.summary(self.db)["totalNew"], 1)
        self.db.execute("DELETE FROM face_examples")
        empty = match_notice.rescan(self.db)
        self.assertEqual(
            empty,
            dict(
                scannedFaces=0,
                scannedPhotos=0,
                namedProfiles=0,
                strongTotal=0,
                weakerTotal=0,
                supportedTotal=0,
                totalNew=0,
                people=[],
            ),
        )

    def test_rescan_weaker_results_are_reviewable_beyond_one_hundred(self):
        ids = [self.face(self.unknown, vector((0, 1), (1, 1))) for _ in range(116)]
        report = match_notice.rescan(self.db)
        self.assertEqual((report["strongTotal"], report["weakerTotal"]), (0, 232))
        first = faces.find_suggestions(self.db, self.alex, 100, strength="weaker")
        following = faces.find_suggestions(self.db, self.alex, 100, strength="weaker", offset=100)
        self.assertEqual([i["faceId"] for i in first["items"] + following["items"]], ids)
        self.assertEqual((first["total"], following["total"]), (116, 116))
        for invalid in (-1, True, 1.5):
            with self.subTest(offset=invalid), self.assertRaises(ValueError):
                faces.find_suggestions(self.db, self.alex, strength="weaker", offset=invalid)

    def test_supported_review_needs_three_independent_confirmed_photos(self):
        def add(owner, weight, axis, key, phash, origin="confirmed"):
            photo = self.db.execute(
                "INSERT INTO photos(hash,phash) VALUES(?,?)", (key, phash)
            ).lastrowid
            fid = self.face(owner, vector((12, weight), (axis, (1 - weight**2) ** 0.5)), photo)
            if origin:
                self.db.execute("INSERT INTO face_examples VALUES(?,?)", (fid, origin))
            return fid, photo

        refs = [
            add(self.alex, weight, axis, key, phash)
            for weight, axis, key, phash in (
                (0.51, 2, "a", "0000000000000000"),
                (0.49, 3, "b", "ffffffff00000000"),
                (0.47, 4, "c", "aaaaaaaaaaaaaaaa"),
            )
        ]
        add(self.alex, 0.50, 5, "group", "f0f0f0f0f0f0f0f0", "group")
        add(self.alex, 0.50, 6, "legacy", "3333333333333333", "legacy")
        candidate, photo = add(self.unknown, 1, 7, "query", "00ff00ff00ff00ff", None)
        add(
            self.alex, 0.49, 3, "exact-copy-of-face", "eeeeeeeeeeeeeeee"
        )  # identical embedding to b
        add(self.alex, 0.50, 7, "a", "5555555555555555")  # same bytes as first reference
        add(self.alex, 0.50, 8, "new-a", "0000000000000001")  # resized version of a
        add(self.alex, 0.505, 9, "query", "7777777777777777")  # same bytes as current query
        add(self.alex, 0.505, 10, "new-query", "00ff00ff00ff00fe")  # resized query

        def supported():
            res = faces.find_suggestions(self.db, self.alex, strength="supported")
            self.assertEqual(match_notice.rescan(self.db)["supportedTotal"], res["total"])
            self.assertEqual(res["supportedTotal"], res["total"])
            return res["items"]

        expected = supported()
        self.assertEqual(len(expected), 1)
        self.assertEqual(expected[0]["faceId"], candidate)
        self.assertEqual(
            expected[0]["supportingExamples"], [dict(faceId=f, photoId=p) for f, p in refs]
        )
        self.assertEqual(faces.find_suggestions(self.db, self.alex, strength="weaker")["total"], 1)
        self.assertEqual(match_notice.summary(self.db)["totalPending"], 0)
        self.assertEqual(match_notice.mark_seen(self.db, self.alex, [candidate])["marked"], 0)

        # The third reference is required even with the duplicates and group or legacy examples above.
        self.db.execute("INSERT INTO face_scans VALUES(?,'replaced-content')", (refs[2][1],))
        self.assertEqual(supported(), [])
        self.db.execute("UPDATE face_scans SET content_hash='c' WHERE photo_id=?", (refs[2][1],))
        self.assertEqual(supported(), expected)
        rival, _ = add(self.robin, 0.495, 11, "rival", "4444444444444444")
        self.assertEqual(supported(), [])
        self.db.execute("DELETE FROM faces WHERE id=?", (rival,))
        rejection, _ = add(self.unknown, 0.80, 19, "prior-rejection", "fcfcfcfcfcfcfcfc", None)
        self.db.execute("INSERT INTO face_dismissals VALUES(?,?)", (self.alex, rejection))
        self.assertEqual(supported(), [])
        self.assertIn(
            candidate,
            [
                m["faceId"]
                for m in faces.find_suggestions(self.db, self.alex, strength="weaker")["items"]
            ],
        )
        self.db.execute("DELETE FROM faces WHERE id=?", (rejection,))
        faces.review_suggestion(self.db, self.alex, candidate, self.unknown, "dismiss")
        self.assertEqual(supported(), [])
        self.db.execute("DELETE FROM faces WHERE id=?", (candidate,))

        additions = [
            add(self.unknown, 0.998, 20 + i, "query-" + str(i), None, None)[0] for i in range(18)
        ]
        last = faces.find_suggestions(self.db, self.alex, strength="supported", offset=16)
        self.assertEqual(last["total"], 18)
        self.assertEqual([m["faceId"] for m in last["items"]], additions[-2:])
        faces.review_suggestion(self.db, self.alex, additions[-1], self.unknown, "confirm")
        self.assertNotIn(additions[-1], [m["faceId"] for m in supported()])
        self.assertEqual(
            self.db.execute("SELECT person_id FROM faces WHERE id=?", (additions[-1],)).fetchone()[
                0
            ],
            self.alex,
        )

    def test_replaced_file_waits_for_current_faces_before_matching(self):
        candidate = self.face(self.unknown, vector((0, 1)))
        photo = self.db.execute("SELECT photo_id FROM faces WHERE id=?", (candidate,)).fetchone()[0]
        reference = self.db.execute(
            "SELECT photo_id FROM faces WHERE person_id=?", (self.alex,)
        ).fetchone()[0]
        self.db.executemany("INSERT INTO face_scans VALUES(?,'test')", [(photo,), (reference,)])
        engine = faces.FaceEngine(ROOT / "engine/models", self.path.parent)
        self.assertIn(self.alex, engine.named_profiles(self.db).ids)
        self.assertEqual(match_notice.rescan(self.db)["strongTotal"], 1)
        self.db.execute("UPDATE photos SET hash='new-file' WHERE id=?", (photo,))
        self.assertEqual(match_notice.rescan(self.db)["scannedFaces"], 0)
        with self.assertRaisesRegex(ValueError, "changed"):
            faces.review_suggestion(self.db, self.alex, candidate, self.unknown, "confirm")
        self.db.execute("UPDATE face_scans SET content_hash='new-file' WHERE photo_id=?", (photo,))
        self.db.execute("UPDATE photos SET hash='new-reference' WHERE id=?", (reference,))
        self.assertNotIn(self.alex, engine.named_profiles(self.db).ids)
        report = match_notice.rescan(self.db)
        self.assertEqual(
            (report["scannedFaces"], report["namedProfiles"], report["strongTotal"]), (1, 1, 0)
        )
        self.db.execute(
            "UPDATE face_scans SET content_hash='new-reference' WHERE photo_id=?", (reference,)
        )
        self.assertIn(self.alex, engine.named_profiles(self.db).ids)
        self.assertEqual(match_notice.rescan(self.db)["strongTotal"], 1)


if __name__ == "__main__":
    unittest.main()
