"""Photo locations: GPS metadata, offline place names, manual fixes and the back-fill."""

import os
import sys
import tempfile
import unittest
from contextlib import closing
from fractions import Fraction
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
from catalogue import Catalogue, connect
import media
import places
from test_catalogue import wait_for

MODELS = ROOT / "engine" / "models"
FIXTURE = ROOT / "tests" / "fixtures" / "scenes" / "coast.webp"


def dms(value):
    value = abs(value)
    degrees = int(value)
    minutes = int((value - degrees) * 60)
    seconds = round((value - degrees - minutes / 60) * 3600, 2)
    return (Fraction(degrees), Fraction(minutes), Fraction(seconds).limit_denominator(100))


def photo(path, lat=None, lon=None, taken=None, xmp=None):
    exif = Image.Exif()
    if taken:
        exif.get_ifd(34665)[36867] = taken
    if lat is not None:
        gps = exif.get_ifd(places.GPS_IFD)
        gps[1], gps[2] = ("N" if lat >= 0 else "S"), dms(lat)
        gps[3], gps[4] = ("E" if lon >= 0 else "W"), dms(lon)
    with Image.open(FIXTURE) as image:
        extra = {"xmp": xmp} if xmp else {}
        image.convert("RGB").save(path, quality=90, exif=exif, **extra)
    return path


class ParsingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def read(self, path):
        with Image.open(path) as image:
            return places.read_gps(image.getexif())

    def test_gps_hemispheres_and_rejections(self):
        for lat, lon in ((50.2104, -5.4810), (-33.8688, 151.2093), (64.1466, -21.9426)):
            with self.subTest(lat=lat, lon=lon):
                found = self.read(photo(self.dir / "a.jpg", lat, lon))
                self.assertAlmostEqual(found[0], lat, places=3)
                self.assertAlmostEqual(found[1], lon, places=3)
        self.assertIsNone(self.read(photo(self.dir / "zero.jpg", 0.0, 0.0)))
        self.assertIsNone(self.read(photo(self.dir / "none.jpg")))
        exif = Image.Exif()
        exif.get_ifd(places.GPS_IFD).update(
            {1: "N", 2: (Fraction(95), Fraction(0), Fraction(0)), 3: "E", 4: (1, 2, 3)}
        )
        self.assertIsNone(places.read_gps(exif))

    def test_iso6709_and_xmp_dates(self):
        self.assertEqual(
            places.read_iso6709("+51.5074-000.1278+010.500/"), (51.5074, -0.1278, 10.5)
        )
        self.assertEqual(places.read_iso6709(b"-33.8688+151.2093/")[:2], (-33.8688, 151.2093))
        self.assertIsNone(places.read_iso6709("+00.0000+000.0000/"))
        self.assertIsNone(places.read_iso6709("not a place"))
        xmp = (
            b'<x:xmpmeta><rdf:Description photoshop:DateCreated="2014-06-21T09:15:02"/></x:xmpmeta>'
        )
        path = photo(self.dir / "xmp.jpg", xmp=xmp)
        with Image.open(path) as image:
            self.assertEqual(media.capture_date(image, 0), "2014-06-21T09:15:02")

    def test_gazetteer_names_towns_and_falls_back_to_country(self):
        gazetteer = places.Gazetteer.load(MODELS)
        cornwall = gazetteer.nearest(50.2104, -5.4810)
        self.assertEqual(cornwall["country"], "United Kingdom")
        self.assertTrue(cornwall["town"])
        self.assertEqual(gazetteer.nearest(-33.8688, 151.2093)["country"], "Australia")
        remote = gazetteer.nearest(79.0, -40.0)
        self.assertTrue(remote is None or remote["town"] == "")
        self.assertIn("Lisbon", [hit["name"] for hit in gazetteer.search("Lisbo")])


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.source = self.base / "Photos"
        self.source.mkdir()
        self.library = Catalogue(self.base / "data", MODELS)
        self.addCleanup(lambda: self.library.close())

    def call(self, method, **params):
        return self.library.request(method, params)

    def finish(self):
        return wait_for(
            lambda: (lambda s: s if s["job"]["state"] in ("idle", "error") else None)(
                self.call("status")
            )
        )

    def ingest(self):
        self.call("import", path=str(self.source), mode="index")
        return self.finish()

    def test_import_names_places_searches_and_keeps_manual_fixes(self):
        photo(self.source / "cove.jpg", 50.2104, -5.4810, "2021:08:14 11:02:00")
        photo(self.source / "harbour.jpg", -33.8568, 151.2153, "2019:01:03 18:30:00")
        photo(self.source / "kitchen.jpg", taken="2020:02:02 08:00:00")
        self.ingest()
        summary = self.call("places_summary")
        self.assertEqual(
            {c["country"] for c in summary["countries"]}, {"United Kingdom", "Australia"}
        )
        self.assertEqual(summary["missing"], 1)
        self.assertEqual(len(self.call("map_points")["points"]), 2)
        found = self.call("photos", query="Australia")
        self.assertEqual([p["name"] for p in found["items"]], ["harbour.jpg"])
        uk = next(p for p in summary["places"] if p["country"] == "United Kingdom")
        self.assertEqual(
            [p["name"] for p in self.call("photos", place=uk["id"])["items"]], ["cove.jpg"]
        )
        self.assertEqual(
            [p["name"] for p in self.call("photos", located=False)["items"]], ["kitchen.jpg"]
        )
        kitchen = self.call("photos", located=False)["items"][0]["id"]
        self.call("set_location", photoIds=[kitchen], lat=38.7223, lon=-9.1393)
        self.assertIn("Portugal", {c["country"] for c in self.call("places_summary")["countries"]})
        # Re-indexing the same contents keeps the owner's choice.
        (self.base / "data" / "thumbs" / f"{kitchen}.jpg").unlink()
        self.call("rescan")
        self.finish()
        with closing(connect(self.library.database)) as db:
            row = db.execute(
                "SELECT source,lat FROM photo_locations WHERE photo_id=?", (kitchen,)
            ).fetchone()
        self.assertEqual((row[0], round(row[1], 2)), ("manual", 38.72))
        self.call("set_location", photoIds=[kitchen], clear=True)
        self.assertEqual(self.call("places_summary")["missing"], 1)

    def test_backfill_adds_locations_and_repairs_fallback_dates(self):
        path = photo(self.source / "old.jpg", 41.3851, 2.1734, "2016:05:01 10:00:00")
        self.ingest()
        pid = self.call("photos")["items"][0]["id"]
        fallback = media.datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")
        # Recreate a library indexed by 1.6: no location and a file-time date.
        with self.library.files_lock, closing(connect(self.library.database)) as db, db:
            db.execute("DELETE FROM photo_locations")
            db.execute("DELETE FROM metadata_checked")
            db.execute("UPDATE photos SET captured=? WHERE id=?", (fallback, pid))
            self.library.metadata.done = False
        self.library.wake.set()
        wait_for(
            lambda: self.call("places_summary")["pending"] == 0
            and self.call("places_summary")["countries"]
        )
        self.assertEqual(self.call("places_summary")["countries"][0]["country"], "Spain")
        self.assertEqual(self.call("photos")["items"][0]["captured"], "2016-05-01T10:00:00")

    def test_backfill_counts_unreadable_files_and_retries_next_session(self):
        photo(self.source / "gone.jpg", 41.3851, 2.1734, "2016:05:01 10:00:00")
        self.ingest()
        with self.library.files_lock, closing(connect(self.library.database)) as db, db:
            db.execute("DELETE FROM photo_locations")
            db.execute("DELETE FROM metadata_checked")
            # The file changed on disk after indexing, so the backfill cannot trust it.
            db.execute("UPDATE photos SET mtime=mtime+1")
            self.library.metadata.done = False
        self.library.wake.set()
        wait_for(lambda: self.call("places_summary")["unreadable"] == 1)
        summary = self.call("places_summary")
        self.assertEqual(summary["pending"], 0)
        self.assertEqual(summary["countries"], [])
        # A new session clears the failure and reads the file again once it is trustworthy.
        with self.library.files_lock, closing(connect(self.library.database)) as db, db:
            db.execute("UPDATE photos SET mtime=mtime-1")
        self.library.metadata.done = False
        self.library.metadata.retried = False
        self.library.wake.set()
        wait_for(lambda: self.call("places_summary")["countries"])
        self.assertEqual(self.call("places_summary")["unreadable"], 0)


if __name__ == "__main__":
    unittest.main()
