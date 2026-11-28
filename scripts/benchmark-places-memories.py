"""Time Memories and Places reads on a large generated catalogue.

Usage: python scripts/benchmark-places-memories.py [photos=50000] [runs=5]

No image files are created; rows are written straight into a temporary catalogue, which is
enough to measure the SQL and Python work behind each call. Background work is paused so it
does not write during the timings. "first" is a call after the catalogue changed; "repeat" is
the median of the following calls with no change in between.
"""

import random
import statistics
import sys
import tempfile
import time
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
from catalogue import Catalogue, connect  # noqa: E402

TOTAL = int(sys.argv[1]) if len(sys.argv) > 1 else 50000
RUNS = int(sys.argv[2]) if len(sys.argv) > 2 else 5
TODAY = "2026-11-27"


def populate(app):
    rng = random.Random(7)
    start = datetime(2011, 1, 1)
    places = [
        (f"Town {i}", "Region", f"Country {i % 25}", rng.uniform(-50, 60), rng.uniform(-120, 140))
        for i in range(400)
    ]
    home = places[0]
    with closing(connect(app.database)) as db, db:
        db.executemany(
            "INSERT INTO places(label,town,region,country,country_code,lat,lon) VALUES(?,?,?,?,'',?,?)",
            [(f"{t}, {r}, {c}", t, r, c, la, lo) for t, r, c, la, lo in places],
        )
        db.executemany("INSERT INTO people(name) VALUES(?)", [(f"Person {i}",) for i in range(30)])
        photos, locations, faces, flags = [], [], [], []
        for pid in range(1, TOTAL + 1):
            moment = start + timedelta(
                seconds=rng.randrange(int((datetime(2026, 11, 20) - start).total_seconds()))
            )
            photos.append(
                (
                    pid,
                    f"/f/{pid}.jpg",
                    f"/f/{pid}.jpg",
                    f"{pid}.jpg",
                    moment.isoformat(timespec="seconds"),
                    f"h{pid}",
                    4000,
                    3000,
                )
            )
            if rng.random() < 0.6:
                place_id = 1 if rng.random() < 0.55 else rng.randrange(2, len(places) + 1)
                _, _, _, la, lo = places[place_id - 1]
                locations.append(
                    (
                        pid,
                        f"h{pid}",
                        la + rng.uniform(-0.05, 0.05),
                        lo + rng.uniform(-0.05, 0.05),
                        place_id,
                    )
                )
            if rng.random() < 0.3:
                faces.append((pid, rng.randrange(1, 31)))
            if rng.random() < 0.04:
                flags.append((pid,))
        db.executemany(
            """INSERT INTO photos(id,path,path_key,folder,folder_key,name,captured,hash,width,height,format)
            VALUES(?,?,?,'/f','/f',?,?,?,?,?,'jpeg')""",
            photos,
        )
        db.executemany("INSERT INTO photo_locations VALUES(?,?,?,?,NULL,'exif',?)", locations)
        db.executemany(
            "INSERT INTO faces(photo_id,person_id,embedding,x,y,w,h) VALUES(?,?,X'',.1,.1,.2,.2)",
            faces,
        )
        db.executemany("INSERT INTO photo_flags(photo_id,favourite) VALUES(?,1)", flags)
        db.execute("UPDATE settings SET value='1' WHERE key='paused'")
        db.executemany(
            "INSERT OR IGNORE INTO similar(a,b) VALUES(?,?)",
            [(i, i + 1) for i in range(1, TOTAL, 40)],
        )
    return home


def timed(app, method, params):
    times = []
    for _ in range(RUNS):
        began = time.perf_counter()
        app.request(method, params)
        times.append((time.perf_counter() - began) * 1000)
    return times[0], statistics.median(times[1:] or times)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        app = Catalogue(Path(tmp) / "data", ROOT / "engine/models")
        try:
            began = time.perf_counter()
            populate(app)
            print(
                f"{TOTAL} photos generated in {time.perf_counter() - began:.1f} s; {RUNS} runs each"
            )
            busiest = app.request("places_summary", {})["places"][0]["id"]
            for method, params in [
                ("memories", {"today": TODAY}),
                ("map_points", {}),
                ("places_summary", {}),
                ("photos", {"place": busiest, "limit": 120}),
                ("photos", {"limit": 120}),
            ]:
                first, repeat = timed(app, method, params)
                label = method + (" (busiest place)" if "place" in params else "")
                print(f"{label:28} first {first:8.1f} ms   repeat {repeat:8.1f} ms")
        finally:
            app.close()


if __name__ == "__main__":
    main()
