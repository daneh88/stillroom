import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
from catalogue import Catalogue, connect
import scanning

MODELS = ROOT / "engine" / "models"
FIXTURE = ROOT / "tests" / "fixtures" / "faces" / "outdoors.jpg"


def wait_for(condition):
    until = time.monotonic() + 35
    while time.monotonic() < until:
        result = condition()
        if result:
            return result
        time.sleep(0.04)
    raise AssertionError("Timed out waiting for library work.")


class CatalogueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.source = self.base / "Famille été 家"
        self.source.mkdir()
        self.library = Catalogue(self.base/"data",MODELS)
        self.addCleanup(lambda: self.library.close())

    def call(self, method, **params):
        return self.library.request(method,params)

    def finish(self):
        def done():
            report = self.call("status")
            return report if report["job"]["state"] in ("idle","error") else None
        return wait_for(done)

    def ingest(self, **extra):
        self.call("import",path=str(self.source),**{"mode":"index",**extra})
        return self.finish()

    def test_faces_search_dedup_dates_and_recycling(self):
        # The source and its lower-quality derivative are real, separately encoded images.
        with Image.open(FIXTURE) as image:
            exif = Image.Exif()
            exif[36867] = "2018:09:13 18:45:27"
            image.save(self.source/"été_original.jpg", quality=96, exif=exif)
            image.thumbnail((340,340))
            image.save(self.source/"small.jpg",quality=85)
        shutil.copyfile(self.source/"été_original.jpg",self.source/"copy.jpg")
        (self.source/"broken.png").write_bytes(b"damaged")
        status = self.ingest()
        self.assertEqual((status["total"],status["exact"],status["job"]["errors"]),(3,1,1),status)
        self.assertGreater(status["similar"],0)
        self.assertGreater(status["people"],0)
        name = self.call("photos",query="été_original")["items"][0]
        self.assertEqual(name["captured"],"2018-09-13T18:45:27")
        self.assertEqual(len(self.call("folders")),1)
        self.assertEqual(self.call("photos",folder=str(self.source),limit=1)["total"],3)
        self.call("photo",id=name["id"])
        self.assertTrue((self.base/"data"/"previews"/f"{name['id']}.jpg").is_file())
        person = self.call("people")[0]
        self.call("name_person",id=person["id"],name="Renée")
        self.assertGreater(self.call("photos",query="Renée")["total"],0)
        near = self.call("duplicates",kind="similar")["items"][0]
        self.call("keep_both",a=near["a"]["id"],b=near["b"]["id"])
        self.call("rescan")
        after = self.finish()
        self.assertEqual(after["similar"],status["similar"]-1)
        pair = self.call("duplicates",kind="exact")["items"][0]
        selected, kept = pair["a"], pair["b"]
        selected_path = Path(selected["path"])
        backup = selected_path.read_bytes()
        stamp = selected_path.stat()
        selected_path.write_bytes(b"x" * len(backup))
        os.utime(selected_path,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
        with self.assertRaisesRegex(ValueError,"changed"):
            self.call("recycle",id=selected["id"],keepId=kept["id"])
        self.assertTrue(selected_path.exists())
        selected_path.write_bytes(backup)
        os.utime(selected_path,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
        with patch("catalogue.recycle_file", lambda p: p.rename(self.base/"recycled.jpg")):
            self.call("recycle",id=selected["id"],keepId=kept["id"])
        self.assertEqual(self.call("status")["total"],2)
        self.assertFalse(selected_path.exists())
        self.assertEqual(Path(kept["path"]).read_bytes(),backup)

    def test_copy_collisions_idempotency_and_offline_recovery(self):
        dest = self.base/"Library"
        dest.mkdir()
        originals = []
        for name, colour in (("a","red"),("b","blue")):
            source = self.source/name/"same.jpg"
            source.parent.mkdir()
            exif = Image.Exif()
            exif[36867] = "2022:05:04 08:07:06"
            Image.new("RGB",(120,80),colour).save(source,exif=exif)
            originals.append(source.read_bytes())
        folder = dest/"2022"/"05"/"04"
        folder.mkdir(parents=True)
        (folder/"same.jpg").write_bytes(b"preserve existing file")
        status = self.ingest(mode="copy",destination=str(dest))
        self.assertEqual((status["total"],status["job"]["errors"]),(2,0),status)
        self.assertEqual((folder/"same.jpg").read_bytes(),b"preserve existing file")
        self.assertEqual({p.read_bytes() for p in folder.glob("same (*)*")},set(originals))
        self.assertEqual({p.read_bytes() for p in self.source.rglob("*.jpg")},set(originals))
        self.call("rescan")
        self.assertEqual(self.finish()["total"],2)
        self.assertEqual(len(list(folder.iterdir())),3)
        # Index-in-place entries go offline while the copied files remain available.
        self.assertEqual(self.ingest()["total"],4)
        offline = self.base/"unplugged"
        self.source.rename(offline)
        self.call("rescan")
        self.assertEqual(self.finish()["total"],2)
        offline.rename(self.source)
        self.call("rescan")
        self.assertEqual(self.finish()["total"],4)
        a = self.call("duplicates",kind="exact")["items"][0]
        managed = next(p for p in a.values() if str(dest) in p["path"])
        original = next(p for p in a.values() if p["id"] != managed["id"])
        with patch("catalogue.recycle_file",lambda p:p.rename(self.base/"removed.jpg")):
            self.call("recycle",id=managed["id"],keepId=original["id"])
        self.call("rescan")
        self.assertEqual(self.finish()["total"],3)
        self.assertFalse(Path(managed["path"]).exists())
        self.assertTrue(Path(original["path"]).is_file())
        (self.base/"removed.jpg").rename(managed["path"])
        self.call("rescan")
        self.assertEqual(self.finish()["total"],4)
        with self.assertRaisesRegex(ValueError,"separate"):
            self.call("import",path=str(self.source),mode="copy",destination=str(self.source/"a"))

    def test_paused_jobs_and_unicode_ipc_survive_restart(self):
        for i in range(9):
            Image.new("RGB",(90,80),(i*20,80,150)).save(self.source/f"étoile-{i}.jpg")
        entered, release = threading.Event(), threading.Event()
        original = scanning.index_input
        def hold(*args):
            entered.set()
            if not release.wait(8):
                raise RuntimeError("Test pause timed out")
            return original(*args)
        with patch("scanning.index_input",hold):
            self.call("import",path=str(self.source),mode="index")
            self.assertTrue(entered.wait(5))
            self.call("pause")
            release.set()
            self.assertEqual(self.call("status")["job"]["state"],"paused")
            self.library.close()
        self.library = Catalogue(self.base/"data",MODELS)
        self.assertEqual(self.call("status")["job"]["state"],"paused")
        self.call("resume")
        self.assertEqual(self.finish()["total"],9)
        self.library.close()
        command = [sys.executable,str(ROOT/"engine"/"worker.py"),"--data-dir",str(self.base/"data"),"--models-dir",str(MODELS)]
        line = json.dumps({"id":21,"method":"photos","params":{"query":"étoile","limit":1}},ensure_ascii=False)
        reply = subprocess.run(command,input=line+"\n",capture_output=True,encoding="utf-8",timeout=12,check=True)
        result = json.loads(reply.stdout)
        self.assertEqual(result["id"],21)
        self.assertEqual(result["result"]["total"],9)
        self.assertIn("家",result["result"]["items"][0]["path"])

    def test_formats_rotation_and_missing_photo(self):
        for ext, fmt in (("png","PNG"),("webp","WEBP"),("bmp","BMP"),("gif","GIF"),("tiff","TIFF"),("heic","HEIF")):
            Image.new("RGB",(100,70), "olive").save(self.source/("photo."+ext),fmt)
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB",(100,70),"teal").save(self.source/"rotated.jpg",exif=exif)
        state = self.ingest()
        self.assertEqual((state["total"],state["job"]["errors"]),(7,0),state)
        photo = self.call("photos",query="rotated.jpg")["items"][0]
        self.assertEqual((photo["width"],photo["height"]),(70,100))
        (self.source/"rotated.jpg").unlink()
        self.call("rescan")
        self.assertEqual(self.finish()["total"],6)
        with self.assertRaisesRegex(ValueError,"available"):
            self.call("photo",id=photo["id"])

    def test_indexed_substrings_and_shared_root_removal(self):
        child = self.source/"trips"
        child.mkdir()
        first = child/"Sept_20% beach.jpg"
        second = self.source/"other.jpg"
        shutil.copyfile(FIXTURE,first)
        shutil.copyfile(FIXTURE,second)
        self.ingest()
        self.call("import",path=str(child),mode="index")
        self.finish()
        self.assertEqual(self.call("photos",query="pt_20% BEA")["total"],1)
        self.assertEqual(self.call("photos",query="%")["total"],1)
        self.assertEqual(self.call("photos",query='"OR"')["total"],0)
        self.assertEqual(self.call("photos",query='*" OR ?')["total"],0)
        source_root = next(r for r in self.call("status")["roots"] if r["path"]==str(self.source))
        self.call("remove_root",id=source_root["id"])
        self.assertEqual(self.call("status")["total"],1)
        self.assertEqual(self.call("photos")["items"][0]["path"],str(first))
        self.assertTrue(second.is_file())
        self.assertEqual(self.ingest()["total"],2)


if __name__ == "__main__":
    unittest.main()
