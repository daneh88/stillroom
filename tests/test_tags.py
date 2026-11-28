import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
import tags


class PhotoTags(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = tags.TagEngine(ROOT / "engine" / "models")

    def test_pixels_classify_scenes_and_distinguish_context_suggestions(self):
        fixtures = ROOT / "tests" / "fixtures"
        cases = {
            "tags/match.jpg": ({"Football"}, {"Holiday", "Beach", "Office"}),
            "tags/resort.jpg": ({"Holiday", "Beach"}, {"Football", "Office"}),
            "tags/meadow.jpg": ({"Sunshine", "Countryside"}, {"Football", "Holiday", "Beach"}),
            "tags/desk.jpg": ({"Office"}, {"Sunshine", "Holiday", "Football", "Beach"}),
            "scenes/coast.webp": ({"Coast", "Beach"}, {"Holiday", "Football"}),
            "scenes/cafe.webp": ({"Coffee"}, {"Holiday", "Football"}),
            "scenes/sailing.webp": ({"Boats"}, {"Holiday", "Football"}),
            "scenes/dog.webp": ({"Dogs"}, {"Holiday", "Football"}),
        }
        for path, (wanted, absent) in cases.items():
            with self.subTest(path=path), Image.open(fixtures / path) as image:
                rows = self.engine.classify(image)
                lookup = {r["name"]: r for r in rows}
                self.assertTrue(wanted.issubset(lookup), lookup)
                self.assertTrue(absent.isdisjoint(lookup), lookup)
                self.assertTrue(all(r["inferred"] == (r["name"] == "Holiday") for r in rows))
        self.assertEqual(self.engine.classify(Image.new("RGB", (240, 120), "blue")), [])

    def test_exact_copies_share_versioned_tags_and_missing_files_are_excluded(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE photos(id INTEGER PRIMARY KEY,hash TEXT,available INT)")
        tags.init_schema(db)
        db.executemany(
            "INSERT INTO photos VALUES(?,?,?)", [(1, "same", 1), (2, "same", 1), (3, "same", 0)]
        )
        with Image.open(ROOT / "tests/fixtures/tags/match.jpg") as picture:
            self.engine.process(db, "same", picture)
        offline = tags.TagEngine(ROOT / "missing-models")
        offline.process(db, "same", None)
        self.assertIsNone(offline.session)
        self.assertEqual(tags.for_photo(db, 1), tags.for_photo(db, 2))
        self.assertEqual(tags.for_photo(db, 3), [])
        self.assertIn(dict(name="Football", count=2, inferred=False), tags.list_tags(db))
        db.execute("UPDATE tag_scans SET model_version='older'")
        self.assertFalse(tags.cached(db, "same"))
        self.assertEqual(tags.for_photo(db, 1), [])
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaisesRegex(FileNotFoundError, "tagging model"):
                tags.TagEngine(empty).process(db, "new", Image.new("RGB", (224, 224)))
        self.assertFalse(tags.cached(db, "new"))


if __name__ == "__main__":
    unittest.main()
