"""Durable dismissal, reversible confirmations and per-photo corrections."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"engine"))
from catalogue import Catalogue, connect
import faces
import media


class PeopleReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)/"Catalogue"
        self.library = Catalogue(self.data,ROOT/"engine/models")
        self.addCleanup(lambda:self.library.close())
        self.db = connect(self.library.database)
        self.addCleanup(lambda:self.db.close())
        self.target = self.group()
        self.face(self.target,1.0)
        self.source = self.group()
        self.first = self.face(self.source,.44)
        self.second = self.face(self.source,.46)
        self.db.commit()
        self.call("name_person",id=self.target,name="Robin")

    def group(self):
        return self.db.execute("INSERT INTO people DEFAULT VALUES").lastrowid

    def face(self,person,score):
        sequence = self.db.execute("SELECT count(*) FROM photos").fetchone()[0]
        source = ROOT/"tests/fixtures/faces/indoors.jpg"
        path = Path(self.tmp.name)/f"photo-{sequence}.jpg"
        shutil.copyfile(source,path)
        size,mtime = media.signature(path)
        photo = self.db.execute("""INSERT INTO photos(path,path_key,folder,folder_key,name,captured,hash,bytes,mtime)
             VALUES(?,?,'.','.',?,'2020-01-01',?,?,?)""",
             (str(path),media.key(path),path.name,media.file_hash(path),size,mtime)).lastrowid
        vec = np.zeros(128,dtype="<f4")
        vec[0],vec[1] = score,(1-score**2)**.5
        return self.db.execute("""INSERT INTO faces(photo_id,person_id,embedding,x,y,w,h)
             VALUES(?,?,?,.1,.1,.2,.2)""",(photo,person,vec.tobytes())).lastrowid

    def call(self,method,**params):
        return self.library.request(method,params)

    def photo(self,face):
        return self.db.execute("SELECT photo_id FROM faces WHERE id=?",(face,)).fetchone()[0]

    def restart(self):
        self.db.close()
        self.library.close()
        self.library = Catalogue(self.data,ROOT/"engine/models")
        self.db = connect(self.library.database)

    def test_hide_reopen_restore_and_cached_import(self):
        preview = self.call("preview_match_batch",id=self.target)
        self.assertEqual(preview["count"],2)
        self.call("set_person_hidden",id=self.source,hidden=True)
        self.restart()
        self.assertEqual([p["id"] for p in self.call("people")],[self.target])
        self.assertEqual(self.call("status")["people"],1)
        self.assertEqual(self.call("match_suggestion_summary")["totalPending"],0)
        self.assertEqual(self.call("face_suggestions",id=self.target)["total"],0)
        self.assertEqual(self.call("hidden_people")[0]["count"],2)
        self.assertEqual(self.call("photos")["total"],3)
        with self.assertRaises(ValueError):
            self.call("name_person",id=self.source,name="Old dialog")
        self.call("set_person_hidden",id=self.source,hidden=False)
        self.assertEqual(self.call("match_suggestion_summary")["totalNew"],2)
        preview = self.call("preview_match_batch",id=self.target)
        self.call("set_person_hidden",id=self.source,hidden=True)
        self.assertEqual(self.call("accept_match_batch",id=self.target,token=preview["token"]),{"accepted":0,"skipped":2})
        # Exact copies and subsequent recognisable imports inherit the hidden group.
        engine = faces.FaceEngine(ROOT/"engine/models",self.data)
        photo = self.photo(self.first)
        _,embedding,*box = self.db.execute("SELECT id,embedding,x,y,w,h FROM faces WHERE id=?",(self.first,)).fetchone()
        self.db.execute("INSERT INTO face_scans VALUES(?,?)",(photo,"test-face"))
        shutil.copyfile(ROOT/"tests/fixtures/faces/indoors.jpg",engine.crop_dir/f"{self.first}.jpg")
        copy = self.face(self.source,.44)
        copy_photo = self.photo(copy)
        self.db.execute("DELETE FROM faces WHERE id=?",(copy,))
        self.assertTrue(engine.copy_cached(self.db,copy_photo,"test-face"))
        self.assertEqual(self.db.execute("SELECT person_id FROM faces WHERE photo_id=?",(copy_photo,)).fetchone()[0],self.source)
        profiles = engine.named_profiles(self.db)
        reps = faces.face_matching.unnamed_representatives(self.db,99999)
        self.assertEqual(faces.face_matching.match_import(self.db,np.frombuffer(embedding,dtype="<f4"),profiles,reps,set(),99999),self.source)

    def test_history_survives_restart_and_excludes_later_correction(self):
        preview = self.call("preview_match_batch",id=self.target)
        self.call("accept_match_batch",id=self.target,token=preview["token"])
        self.restart()
        batch = self.call("recently_accepted")["items"][0]
        self.assertEqual((batch["name"],batch["count"],batch["active"]),("Robin",2,2))
        self.assertEqual(len(self.call("accepted_batch_items",id=batch["id"])["items"]),2)
        self.call("correct_photo_face",id=self.photo(self.first),faceId=self.first,sourceId=self.target,name="Casey")
        self.assertEqual(self.call("undo_face_acceptance",id=batch["id"]),{"undone":1})
        self.assertEqual(self.call("undo_face_acceptance",id=batch["id"]),{"undone":0})
        items = self.call("accepted_batch_items",id=batch["id"])["items"]
        self.assertEqual([i["state"] for i in items],["changed","undone"])
        self.assertEqual(self.call("photo_people",id=self.photo(self.first))[0]["name"],"Casey")
        self.assertEqual(self.call("photo_people",id=self.photo(self.second))[0]["personId"],self.source)
        self.assertFalse(self.db.execute("SELECT 1 FROM face_examples WHERE face_id=?",(self.second,)).fetchone())
        # Explicitly rejecting the old name persists even if the face is later separated.
        self.assertTrue(self.db.execute("SELECT 1 FROM face_dismissals WHERE person_id=? AND face_id=?",(self.target,self.first)).fetchone())

    def test_single_undo_and_manual_face_without_fake_reference(self):
        self.call("review_face_suggestion",id=self.target,faceId=self.second,sourcePersonId=self.source,decision="confirm")
        batch = self.call("recently_accepted")["items"][0]
        self.assertEqual(self.call("undo_face_acceptance",id=batch["id"],faceId=self.second)["undone"],1)
        photo = self.photo(self.first)
        result = self.call("add_manual_face",id=photo,name="Casey",box=[.62,.2,.25,.25])
        manual = result["faceId"]
        self.assertTrue((self.data/"faces"/f"{manual}.jpg").is_file())
        rows = self.call("photo_people",id=photo)
        tagged = next(r for r in rows if r["faceId"]==manual)
        pid = tagged["personId"]
        self.assertTrue(tagged["manual"])
        self.assertEqual(self.call("photos",person=pid)["total"],1)
        self.assertEqual(self.call("face_suggestions",id=pid)["exampleCount"],0)
        with self.assertRaisesRegex(ValueError,"existing face"):
            self.call("add_manual_face",id=photo,name="Discarded candidate",box=[.62,.2,.25,.25])
        self.assertFalse(self.db.execute("SELECT 1 FROM people WHERE name='Discarded candidate'").fetchone())
        self.call("correct_photo_face",id=photo,sourceId=pid,faceId=manual,targetId=self.target)
        self.assertEqual(self.call("face_suggestions",id=self.target)["exampleCount"],1)
        self.call("correct_photo_face",id=photo,sourceId=self.target,faceId=manual,remove=True)
        self.assertEqual(len(self.call("photo_people",id=photo)),1)
