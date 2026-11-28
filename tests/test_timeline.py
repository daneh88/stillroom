import os
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
from catalogue import Catalogue, connect
import timeline


class TimelineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = Catalogue(self.root / "data", ROOT / "engine/models")
        self.addCleanup(self.app.close)

    def call(self, method, **kwargs):
        return self.app.request(method, kwargs)

    def seed(self, count):
        with closing(connect(self.app.database)) as db, db:
            db.executemany(
                """INSERT INTO photos(id,path,path_key,folder,folder_key,name,captured,hash,width,height,format)
                VALUES(?,?,?,'/family','/family',?,?,?,?,?, 'jpeg')""",
                (
                    (
                        i,
                        f"/family/{i}.jpg",
                        f"/family/{i}.jpg",
                        f"{i}.jpg",
                        f"{2000+i%25:04d}-{1+i%12:02d}-{1+i%28:02d}T10:00:00",
                        str(i),
                        400,
                        300,
                    )
                    for i in range(1, count + 1)
                ),
            )

    def test_date_index_entire_library_archive_search_favourite_and_atomic_failures(self):
        self.seed(1300)
        self.call("set_photo_flag", photoIds=[1], field="favourite", value=True)
        self.call("set_photo_flag", photoIds=[1, 2], field="archived", value=True)
        index = self.call("timeline_index", order="oldest")
        self.assertEqual(index["total"], 1298)
        days = [d["date"] for d in index["days"]]
        self.assertEqual(days, sorted(days))
        self.assertEqual({d[:4] for d in days}, {str(y) for y in range(2000, 2025)})
        self.assertEqual(self.call("timeline_index", collection="archive")["total"], 2)
        self.assertEqual(self.call("timeline_index", collection="favourites")["total"], 1)
        found = self.call("timeline_index", query="/family/1.jpg")
        self.assertEqual(found["days"][0]["ids"], [1])
        with self.assertRaisesRegex(ValueError, "no longer available"):
            self.call("set_photo_flag", photoIds=[1, 9001], field="archived", value=False)
        self.assertTrue(self.call("timeline_items", photoIds=[1])[0]["archived"])
        self.assertEqual(
            self.call("set_photo_flag", photoIds=[1, 1], field="archived", value=False),
            {"updated": 1},
        )
        self.assertEqual(self.call("timeline_index")["total"], 1299)
        hydrated = self.call("timeline_items", photoIds=[2, 1])
        self.assertEqual([p["id"] for p in hydrated], [2, 1])
        self.assertTrue(hydrated[1]["favourite"])
        self.assertFalse(hydrated[1]["archived"])

    def test_burst_stacks_keep_all_originals_and_persist_top_pick(self):
        self.seed(6)
        with closing(connect(self.app.database)) as db, db:
            db.execute("UPDATE photos SET captured='2018-06-05T14:10:00' WHERE id<6")
            db.execute("UPDATE photos SET captured='2018-06-05T14:15:00' WHERE id=6")
            db.execute("UPDATE photos SET hash='1' WHERE id=3")
            db.execute("UPDATE photos SET folder_key='/other' WHERE id=4")
            db.executemany("INSERT INTO similar VALUES(?,?)", [(1, 2), (1, 4), (1, 6)])
        first = self.call("timeline_index", stacks=True)
        self.assertEqual(first["total"], 6)
        self.assertEqual(first["stacks"], {1: [1, 2, 3]})
        self.assertEqual(sum(len(d["ids"]) for d in first["days"]), 4)
        self.call("set_stack_pick", photoIds=[2])
        self.assertEqual(self.call("timeline_index", stacks=True)["stacks"], {2: [1, 2, 3]})
        self.assertEqual(sum(len(d["ids"]) for d in self.call("timeline_index")["days"]), 6)
        self.call("set_photo_flag", photoIds=[2], field="archived", value=True)
        self.assertEqual(self.call("timeline_index", stacks=True)["stacks"], {1: [1, 3]})

    def test_empty_similarity_index_does_not_compare_every_photo_in_a_folder(self):
        self.seed(1500)
        with closing(connect(self.app.database)) as db:
            # Indexed burst detection needs far fewer than this many SQLite VM
            # operations. A cross-product over one busy folder exceeds it.
            db.set_progress_handler(lambda: 1, 500_000)
            result = timeline.index(db, {"stacks": True}, *self.app.photo_source(db, {}))
            self.assertEqual(result["total"], 1500)
            self.assertFalse(result["stacks"])

    def test_corrected_days_survive_reindex_and_leave_original_bytes_intact(self):
        folder = self.root / "originals"
        folder.mkdir()
        original = folder / "scan.jpg"
        image = Image.new("RGB", (72, 95), "green")
        exif = Image.Exif()
        exif[36867] = "2025:02:01 10:10:17"
        image.save(original, exif=exif)
        content = original.read_bytes()

        def idle():
            start = time.monotonic()
            while time.monotonic() - start < 30:
                if self.call("status")["job"]["state"] == "idle":
                    return
                time.sleep(0.04)
            self.fail("Scanner did not finish")

        self.call("import", path=str(folder), mode="index")
        idle()
        photo = self.call("photos")["items"][0]["id"]
        for invalid in (None, "2024-02-30", "20240305"):
            with self.assertRaisesRegex(ValueError, "valid capture date"):
                self.call("correct_photo_dates", photoIds=[photo], date=invalid)
        with self.assertRaisesRegex(ValueError, "no longer available"):
            self.call("correct_photo_dates", photoIds=[photo, 999], date="1999-06-19")
        self.assertTrue(self.call("photos")["items"][0]["captured"].startswith("2025"))
        self.call("correct_photo_dates", photoIds=[photo], date="1999-06-19")
        os.utime(original, (time.time() + 5, time.time() + 5))
        self.call("rescan")
        idle()
        self.assertEqual(self.call("photo", id=photo)["captured"], "1999-06-19T10:10:17")
        self.assertEqual(
            self.call("timeline_index", dateFrom="1999-06-19", dateTo="1999-06-19")["total"], 1
        )
        self.assertEqual(original.read_bytes(), content)
