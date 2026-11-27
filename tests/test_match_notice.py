"""Unread suggestion counts must track the same faces people can review."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"engine"))
import faces
import match_notice


def vector(*coordinates):
    values = np.zeros(128,dtype="<f4")
    for axis, weight in coordinates:
        values[axis] = weight
    return (values / np.linalg.norm(values)).tobytes()


class MatchNoticeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"library.db"
        self.db = self.connect()
        self.addCleanup(lambda:self.db.close())
        self.db.execute("CREATE TABLE photos(id INTEGER PRIMARY KEY,available INTEGER DEFAULT 1,hash TEXT DEFAULT 'test',"
                        "name TEXT DEFAULT 'face.jpg',captured TEXT DEFAULT '2025-01-01')")
        faces.init_schema(self.db)
        self.alex = self.named("Alex",0)
        self.robin = self.named("Robin",1)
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
        return self.db.execute("""INSERT INTO faces(photo_id,person_id,embedding,x,y,w,h)
            VALUES(?,?,?,0,0,1,1)""",(photo_id,person_id,embedding)).lastrowid

    def named(self, name, axis):
        person_id = self.db.execute("INSERT INTO people DEFAULT VALUES").lastrowid
        self.face(person_id,vector((axis,1)))
        faces.name_person(self.db,person_id,name)
        return person_id

    def test_summary_matches_review_and_handles_exclusions(self):
        shared = self.face(self.unknown,vector((0,1),(1,1)))
        rejected = self.face(self.unknown,vector((0,1),(3,2)))
        self.face(self.unknown,vector((0,1),(3,2)))
        faces.review_suggestion(self.db,self.alex,rejected,self.unknown,"dismiss")
        rival = self.face(self.unknown,vector((0,.5),(1,1)))
        self.face(self.unknown,vector((2,1)))
        unavailable = self.face(self.unknown,vector((0,1)))
        self.db.execute("UPDATE photos SET available=0 WHERE id=(SELECT photo_id FROM faces WHERE id=?)",
                        (unavailable,))
        alex_photo = self.db.execute("SELECT photo_id FROM faces WHERE person_id=?",(self.alex,)).fetchone()[0]
        self.face(self.unknown,vector((0,1)),alex_photo)

        expected = set()
        for pid in (self.alex,self.robin):
            page = faces.find_suggestions(self.db,pid,100)
            expected.update((pid,i["faceId"]) for i in page["items"])
        self.assertEqual(expected,{(self.robin,rival)})
        for pid in (self.alex,self.robin):
            weak = faces.find_suggestions(self.db,pid,100,strength="weaker")
            self.assertIn(shared,[item["faceId"] for item in weak["items"]])
        self.assertEqual(set(match_notice._candidate_pairs(self.db)),expected)
        self.assertEqual(match_notice.summary(self.db),{
            "totalNew":1,"totalPending":1,"people":[
                {"id":self.robin,"newCount":1,"count":1}]})
        self.assertEqual(match_notice.mark_seen(self.db,self.alex,[rival,rejected,unavailable]),
                         {"ok":True,"marked":0})

    def test_partial_page_seen_per_person_reopen_and_import(self):
        for _ in range(105):
            self.face(self.unknown,vector((0,1),(1,.7)))
            self.face(self.unknown,vector((0,.3),(1,1)))
        page = faces.find_suggestions(self.db,self.alex,100)["items"]
        displayed = [i["faceId"] for i in page]
        self.assertEqual(len(displayed),100)
        for marked in (100,0):
            self.assertEqual(match_notice.mark_seen(self.db,self.alex,displayed),{"ok":True,"marked":marked})
        self.db.commit()
        self.db.close()
        self.db = self.connect()
        match_notice.init_schema(self.db)
        self.face(self.unknown,vector((0,1),(4,1)))
        self.assertEqual(match_notice.summary(self.db),{
            "totalNew":111,"totalPending":211,"people":[
                {"id":self.alex,"newCount":6,"count":106},{"id":self.robin,"newCount":105,"count":105}]})
        faces.review_suggestion(self.db,self.alex,displayed[0],self.unknown,"confirm")
        # Each review affects only the named person and face in that decision.
        self.assertEqual(match_notice.summary(self.db),{"totalNew":111,"totalPending":210,
            "people":[{"id":self.alex,"newCount":6,"count":105},{"id":self.robin,"newCount":105,"count":105}]})

    def test_reads_writes_merge_and_cascade(self):
        candidate = self.face(self.unknown,vector((0,1),(3,1)))
        totals = match_notice.summary(self.db)
        self.assertEqual(match_notice.summary(self.db),totals)
        self.assertEqual(match_notice.mark_seen(self.db,self.alex,[candidate,candidate]),{"ok":True,"marked":1})
        faces.merge_people(self.db,self.alex,self.robin,match_notice.merge_person)
        self.assertEqual(match_notice.summary(self.db),{"totalNew":0,"totalPending":1,
            "people":[{"id":self.robin,"newCount":0,"count":1}]})
        self.db.execute("DELETE FROM photos WHERE id=(SELECT photo_id FROM faces WHERE id=?)",(candidate,))
        self.assertEqual(self.db.execute("SELECT count(*) FROM face_suggestion_seen").fetchone()[0],0)
        self.assertEqual(match_notice.summary(self.db),{"totalNew":0,"totalPending":0,"people":[]})
        self.assertEqual(match_notice.mark_seen(self.db,self.alex,[candidate]),{"ok":True,"marked":0})


if __name__=="__main__":
    unittest.main()
