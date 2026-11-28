"""Memories: anniversaries, people through the years, trips and the best of each year."""

import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
from catalogue import Catalogue, connect

HOME, LISBON = (51.5072, -0.1276), (38.7223, -9.1393)


class MemoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = Catalogue(Path(tmp.name) / "data", ROOT / "engine/models")
        self.addCleanup(self.app.close)
        self.next = 1

    def call(self, method, **kwargs):
        return self.app.request(method, kwargs)

    def photo(
        self,
        captured,
        where=None,
        person=None,
        place=("London", "England", "United Kingdom"),
        size=(4000, 3000),
    ):
        pid = self.next
        self.next += 1
        with closing(connect(self.app.database)) as db, db:
            db.execute(
                """INSERT INTO photos(id,path,path_key,folder,folder_key,name,captured,hash,width,height,format)
                VALUES(?,?,?,'/f','/f',?,?,?,?,?,'jpeg')""",
                (pid, f"/f/{pid}.jpg", f"/f/{pid}.jpg", f"{pid}.jpg", captured, f"h{pid}", *size),
            )
            if where:
                db.execute(
                    "INSERT OR IGNORE INTO places(label,town,region,country,country_code,lat,lon) VALUES(?,?,?,?,'',?,?)",
                    (", ".join(place), *place, *where),
                )
                place_id = db.execute(
                    "SELECT id FROM places WHERE label=?", (", ".join(place),)
                ).fetchone()[0]
                db.execute(
                    "INSERT INTO photo_locations VALUES(?,?,?,?,NULL,'exif',?)",
                    (pid, f"h{pid}", *where, place_id),
                )
            if person:
                found = db.execute("SELECT id FROM people WHERE name=?", (person,)).fetchone()
                person_id = (
                    found[0]
                    if found
                    else db.execute("INSERT INTO people(name) VALUES(?)", (person,)).lastrowid
                )
                db.execute(
                    "INSERT INTO faces(photo_id,person_id,embedding,x,y,w,h) VALUES(?,?,X'',.1,.1,.2,.2)",
                    (pid, person_id),
                )
        return pid

    def memories(self, today):
        return self.call("memories", today=today)

    def test_on_this_day_years_and_leap_day(self):
        a = self.photo("2023-11-27T10:00:00")
        b = self.photo("2020-11-27T18:00:00")
        self.photo("2020-11-20T18:00:00")
        self.photo("2026-11-27T09:00:00")  # today itself is not a memory
        result = self.memories("2026-11-27")
        day = [c for c in result["strip"] if c["kind"] == "on-this-day"]
        self.assertEqual(
            [(c["title"], c["photoIds"]) for c in day], [("3 years ago", [a]), ("6 years ago", [b])]
        )
        self.assertEqual(day[0]["subtitle"], "27 November 2023")
        leap = self.photo("2024-02-29T12:00:00")
        self.assertEqual(
            [
                c["photoIds"]
                for c in self.memories("2025-02-28")["strip"]
                if c["kind"] == "on-this-day"
            ],
            [[leap]],
        )

    def test_week_fallback_over_the_years_and_hiding(self):
        for year in (2018, 2020, 2022):
            self.photo(f"{year}-06-12T10:00:00")
        strip = self.memories("2025-06-14")["strip"]
        self.assertEqual(
            [c["title"] for c in strip if c["kind"] == "on-this-day"],
            ["This week, 2022", "This week, 2020", "This week, 2018"],
        )
        years = next(c for c in strip if c["kind"] == "over-the-years")
        self.assertEqual(years["count"], 3)
        self.call("hide_memory", key=years["key"])
        self.assertFalse(
            any(c["kind"] == "over-the-years" for c in self.memories("2025-06-14")["strip"])
        )

    def test_people_highlights_need_two_years(self):
        for year in (2019, 2021, 2024):
            self.photo(f"{year}-05-01T10:00:00", person="Ada")
        self.photo("2024-05-02T10:00:00", person="Sam")
        people = next(g for g in self.memories("2026-01-10")["groups"] if g["title"] == "People")[
            "cards"
        ]
        self.assertEqual(
            [(c["title"], c["count"], c["subtitle"]) for c in people],
            [("Ada through the years", 3, "2019–2024 · 3 years")],
        )

    def test_trip_detection_away_from_home_with_archived_and_duplicates_left_out(self):
        for day in range(1, 9):
            self.photo(f"2024-0{1 + day % 3}-{day:02d}T09:00:00", HOME)
        trip = [
            self.photo(
                f"2024-05-{d:02d}T{h:02d}:00:00", LISBON, place=("Lisbon", "Lisbon", "Portugal")
            )
            for d in (14, 15, 16)
            for h in (10, 15)
        ]  # Tuesday to Thursday
        self.call("set_photo_flag", photoIds=[trip[0]], field="archived", value=True)
        with closing(connect(self.app.database)) as db, db:
            db.execute("INSERT INTO similar(a,b) VALUES(?,?)", (trip[1], trip[2]))
        trips = next(g for g in self.memories("2026-05-11")["groups"] if g["title"] == "Trips")[
            "cards"
        ]
        self.assertEqual(len(trips), 1)
        self.assertEqual(
            (trips[0]["title"], trips[0]["subtitle"]), ("Trip to Lisbon", "May 2024 · 3 days")
        )
        self.assertEqual(trips[0]["count"], 4)
        self.assertNotIn(trip[0], trips[0]["photoIds"])
        strip = self.memories("2026-05-11")["strip"]
        self.assertTrue(any(c["kind"] == "trip" for c in strip))
        self.assertEqual(self.memories("2026-05-11"), self.memories("2026-05-11"))


if __name__ == "__main__":
    unittest.main()
