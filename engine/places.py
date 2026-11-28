"""Where photographs were taken: GPS metadata, offline place names and manual fixes.

Everything stays on this PC. Place names come from a bundled GeoNames extract
(models/places.tsv.gz, CC BY 4.0); no location ever leaves the computer.
"""

import contextlib
import gzip
import math
import re
import threading
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image

SCHEMA = """
CREATE TABLE IF NOT EXISTS places(id INTEGER PRIMARY KEY AUTOINCREMENT,label TEXT NOT NULL UNIQUE,
  town TEXT NOT NULL,region TEXT NOT NULL,country TEXT NOT NULL,country_code TEXT NOT NULL,lat REAL NOT NULL,lon REAL NOT NULL);
CREATE TABLE IF NOT EXISTS photo_locations(photo_id INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
  content_hash TEXT NOT NULL,lat REAL NOT NULL,lon REAL NOT NULL,altitude REAL,source TEXT NOT NULL,
  place_id INTEGER REFERENCES places(id));
CREATE INDEX IF NOT EXISTS photo_locations_place ON photo_locations(place_id);
CREATE TABLE IF NOT EXISTS location_overrides(photo_id INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
  content_hash TEXT NOT NULL,lat REAL,lon REAL);
CREATE TABLE IF NOT EXISTS metadata_checked(photo_id INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
  content_hash TEXT NOT NULL,version TEXT NOT NULL);
"""
VERSION = "meta-1"
# A file that could not be read (offline drive, locked or damaged file) is recorded with this
# version so it is counted and shown, and retried once at the start of each session.
UNREADABLE = VERSION + ":unreadable"
GPS_IFD = 0x8825
NEARBY_KM = 40.0


def _valid(lat, lon):
    return (
        lat is not None
        and lon is not None
        and math.isfinite(lat)
        and math.isfinite(lon)
        and -90 <= lat <= 90
        and -180 <= lon <= 180
        and not (abs(lat) < 1e-6 and abs(lon) < 1e-6)
    )


def _degrees(value):
    """EXIF stores degrees, minutes and seconds as three rationals."""
    try:
        parts = [float(part) for part in value]
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if not parts or len(parts) > 3 or any(not math.isfinite(p) or p < 0 for p in parts):
        return None
    parts += [0.0] * (3 - len(parts))
    return parts[0] + parts[1] / 60 + parts[2] / 3600


def _text(value):
    if isinstance(value, bytes):
        value = value.decode("ascii", "ignore")
    return value.strip("\x00 ").upper() if isinstance(value, str) else ""


def read_gps(exif):
    """Return (lat, lon, altitude) from a Pillow Exif object, or None."""
    try:
        gps = exif.get_ifd(GPS_IFD)
    except Exception:
        return None
    if not gps:
        return None
    lat, lon = _degrees(gps.get(2)), _degrees(gps.get(4))
    if lat is None or lon is None:
        return None
    if _text(gps.get(1)) == "S":
        lat = -lat
    if _text(gps.get(3)) == "W":
        lon = -lon
    if not _valid(lat, lon):
        return None
    altitude = None
    with contextlib.suppress(TypeError, ValueError, ZeroDivisionError):
        if gps.get(6) is not None:
            altitude = float(gps[6]) * (-1 if gps.get(5) in (1, b"\x01") else 1)
            if not math.isfinite(altitude):
                altitude = None
    return lat, lon, altitude


ISO6709 = re.compile(r"^\s*([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)?")


def read_iso6709(text):
    """Parse QuickTime's '+51.5074-000.1278+010.000/' location string."""
    if isinstance(text, bytes):
        text = text.decode("utf8", "ignore")
    match = ISO6709.match(text or "")
    if not match:
        return None
    lat, lon = float(match.group(1)), float(match.group(2))
    if not _valid(lat, lon):
        return None
    altitude = float(match.group(3)) if match.group(3) else None
    return lat, lon, altitude


def gps_datetime(exif):
    """The satellite date and time (UTC), as local naive ISO text, or None."""
    try:
        gps = exif.get_ifd(GPS_IFD)
        stamp, clock = _text(gps.get(29)), gps.get(7)
        year, month, day = map(int, re.match(r"(\d{4})[:-](\d{2})[:-](\d{2})", stamp).groups())
        hours, minutes, seconds = (int(float(part)) for part in clock)
        from datetime import timezone

        moment = datetime(
            year, month, day, hours, minutes, seconds, tzinfo=timezone.utc
        ).astimezone()
        return moment.replace(tzinfo=None).isoformat(timespec="seconds")
    except Exception:
        return None


def _haversine(lat, lon, lats, lons):
    lat1, lon1 = math.radians(lat), math.radians(lon)
    lat2, lon2 = np.radians(lats), np.radians(lons)
    a = (
        np.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    )
    return 12742.0 * np.arcsin(np.sqrt(np.minimum(a, 1.0)))


class Gazetteer:
    """Nearest-town lookup over the bundled GeoNames extract, indexed by whole-degree cells."""

    _shared = {}
    _lock = threading.Lock()

    @classmethod
    def load(cls, models_dir):
        path = Path(models_dir) / "places.tsv.gz"
        with cls._lock:
            if path not in cls._shared:
                cls._shared[path] = cls(path) if path.is_file() else None
            return cls._shared[path]

    def __init__(self, path):
        names, regions, countries, codes, lats, lons, pops = [], [], [], [], [], [], []
        with gzip.open(path, "rt", encoding="utf8") as stream:
            for line in stream:
                cols = line.rstrip("\n").split("\t")
                if len(cols) != 7:
                    continue
                names.append(cols[0])
                regions.append(cols[1])
                countries.append(cols[2])
                codes.append(cols[3])
                lats.append(float(cols[4]))
                lons.append(float(cols[5]))
                pops.append(int(cols[6] or 0))
        self.names, self.regions, self.countries, self.codes = names, regions, countries, codes
        self.lats, self.lons, self.population = np.array(lats), np.array(lons), np.array(pops)
        self.cells = {}
        for index, key in enumerate(
            zip(np.floor(self.lats).astype(int), np.floor(self.lons).astype(int))
        ):
            self.cells.setdefault(key, []).append(index)
        self.cells = {key: np.array(value) for key, value in self.cells.items()}

    def _candidates(self, lat, lon, reach):
        row, col = math.floor(lat), math.floor(lon)
        span = min(180, math.ceil(reach / max(0.05, math.cos(math.radians(lat)))))
        found = [
            self.cells[(r, (c + 180) % 360 - 180)]
            for r in range(row - reach, row + reach + 1)
            for c in range(col - span, col + span + 1)
            if (r, (c + 180) % 360 - 180) in self.cells
        ]
        return np.concatenate(found) if found else np.array([], dtype=int)

    def nearest(self, lat, lon):
        """Return a place dict for the nearest town within 40 km, else its region and country."""
        for reach in (1, 3):
            idx = self._candidates(lat, lon, reach)
            if len(idx):
                distance = _haversine(lat, lon, self.lats[idx], self.lons[idx])
                # Larger towns win over a nearby hamlet: central London is "London",
                # but a photo in a village 20 km from a city keeps the village's name.
                population = self.population[idx]
                weight = 1 + np.log10(np.maximum(population, 1000) / 1000)
                choice = int(np.argmin(np.where(distance <= NEARBY_KM, distance / weight, np.inf)))
                # Inside a big city's built-up area, name the city rather than a district
                # listed as its own place (Baixa in Lisbon, the City of London).
                urban = (population >= 100000) & (
                    distance <= 2.5 * (np.maximum(population, 1) / 100000) ** 0.4
                )
                if urban.any():
                    choice = int(np.argmax(np.where(urban, population, -1)))
                near = bool(distance[choice] <= NEARBY_KM)
                best = int(idx[choice if near else int(np.argmin(distance))])
                return {
                    "town": self.names[best] if near else "",
                    "region": self.regions[best],
                    "country": self.countries[best],
                    "country_code": self.codes[best],
                }
        return None

    def search(self, text, limit=12):
        text = text.strip().casefold()
        if len(text) < 2:
            return []
        hits = [i for i, name in enumerate(self.names) if name.casefold().startswith(text)]
        hits.sort(key=lambda i: -self.population[i])
        return [
            {
                "name": self.names[i],
                "region": self.regions[i],
                "country": self.countries[i],
                "lat": float(self.lats[i]),
                "lon": float(self.lons[i]),
            }
            for i in hits[:limit]
        ]


def label(place):
    parts = [place["town"], place["region"], place["country"]]
    seen, out = set(), []
    for part in parts:
        if part and part.casefold() not in seen:
            seen.add(part.casefold())
            out.append(part)
    return ", ".join(out)


def place_id(db, gazetteer, lat, lon):
    if gazetteer is None:
        return None
    place = gazetteer.nearest(lat, lon)
    if not place:
        return None
    text = label(place)
    db.execute(
        """INSERT INTO places(label,town,region,country,country_code,lat,lon) VALUES(?,?,?,?,?,?,?)
                  ON CONFLICT(label) DO NOTHING""",
        (text, place["town"], place["region"], place["country"], place["country_code"], lat, lon),
    )
    return db.execute("SELECT id FROM places WHERE label=?", (text,)).fetchone()[0]


def store(db, gazetteer, photo_id, content_hash, found, source):
    """Record a photo's position. A manual location for the same contents always wins."""
    override = db.execute(
        "SELECT lat,lon FROM location_overrides WHERE photo_id=? AND content_hash=?",
        (photo_id, content_hash),
    ).fetchone()
    if override:
        if override[0] is None:
            db.execute("DELETE FROM photo_locations WHERE photo_id=?", (photo_id,))
            return
        found, source = (override[0], override[1], None), "manual"
    if not found:
        db.execute("DELETE FROM photo_locations WHERE photo_id=? AND source<>'manual'", (photo_id,))
        return
    lat, lon, altitude = found
    db.execute(
        """INSERT INTO photo_locations(photo_id,content_hash,lat,lon,altitude,source,place_id) VALUES(?,?,?,?,?,?,?)
        ON CONFLICT(photo_id) DO UPDATE SET content_hash=excluded.content_hash,lat=excluded.lat,lon=excluded.lon,
        altitude=excluded.altitude,source=excluded.source,place_id=excluded.place_id""",
        (photo_id, content_hash, lat, lon, altitude, source, place_id(db, gazetteer, lat, lon)),
    )


def set_manual(db, gazetteer, photo_ids, lat=None, lon=None):
    """Pin photos to a place chosen by the owner, or clear their location (lat=None)."""
    if lat is not None and not _valid(float(lat), float(lon)):
        raise ValueError("Choose a place on the map.")
    rows = db.execute(
        "SELECT id,hash FROM photos WHERE available=1 AND id IN (%s)"
        % ",".join("?" * len(photo_ids)),
        photo_ids,
    ).fetchall()
    if len(rows) != len(set(photo_ids)):
        raise ValueError("Some photos are no longer available.")
    for pid, digest in rows:
        db.execute(
            "INSERT OR REPLACE INTO location_overrides VALUES(?,?,?,?)",
            (pid, digest, None if lat is None else float(lat), None if lon is None else float(lon)),
        )
        store(db, gazetteer, pid, digest, None, "manual")
    return {"ok": True, "count": len(rows)}


def read_file(path, is_video):
    """Header-only read of a file's location and capture date (no pixel decode)."""
    import media
    import video_media

    if is_video:
        info, _ = video_media._quicktime(path)
        return info.get("location"), info.get("captured")
    with Image.open(path) as image:
        exif = image.getexif()
        fallback = path.stat().st_mtime
        captured = media.capture_date(image, fallback)
        if captured == datetime.fromtimestamp(fallback).isoformat(timespec="seconds"):
            captured = None
        return read_gps(exif), captured


class Backfill:
    """Read locations and missed capture dates for photos indexed by earlier versions."""

    BATCH = 24

    def __init__(self, app):
        self.app = app
        self.done = False
        self.retried = False

    def step(self, db):
        if self.done:
            return False
        if db.execute("SELECT value FROM settings WHERE key='paused'").fetchone()[0] == "1":
            return False
        if not self.retried:
            with db:
                db.execute("DELETE FROM metadata_checked WHERE version=?", (UNREADABLE,))
            self.retried = True
        rows = db.execute(
            """SELECT p.*,EXISTS(SELECT 1 FROM video_files v WHERE v.photo_id=p.id) video,
              (SELECT captured FROM capture_overrides o WHERE o.photo_id=p.id AND o.content_hash=p.hash) corrected
              FROM photos p WHERE p.available=1 AND NOT EXISTS(SELECT 1 FROM metadata_checked m
              WHERE m.photo_id=p.id AND m.content_hash=p.hash AND m.version IN (?,?)) ORDER BY p.id LIMIT ?""",
            (VERSION, UNREADABLE, self.BATCH),
        ).fetchall()
        if not rows:
            self.done = True
            return False
        gazetteer = Gazetteer.load(self.app.models)
        changed = set()
        for row in rows:
            if self.app.stop.is_set():
                return False
            with self.app.files_lock, db:
                try:
                    from catalogue import checked_file

                    found, captured = read_file(checked_file(row), bool(row["video"]))
                except Exception:
                    db.execute(
                        "INSERT OR REPLACE INTO metadata_checked VALUES(?,?,?)",
                        (row["id"], row["hash"], UNREADABLE),
                    )
                    changed.add("places")
                    continue
                else:
                    store(
                        db,
                        gazetteer,
                        row["id"],
                        row["hash"],
                        found,
                        "video" if row["video"] else "exif",
                    )
                    if found:
                        changed.add("places")
                    fallback = datetime.fromtimestamp(row["mtime"] / 1e9).isoformat(
                        timespec="seconds"
                    )
                    if (
                        captured
                        and not row["corrected"]
                        and row["captured"] == fallback
                        and captured != fallback
                    ):
                        db.execute("UPDATE photos SET captured=? WHERE id=?", (captured, row["id"]))
                        changed.update(("photos", "timeline"))
                db.execute(
                    "INSERT OR REPLACE INTO metadata_checked VALUES(?,?,?)",
                    (row["id"], row["hash"], VERSION),
                )
        if changed:
            self.app.notify(*sorted(changed))
        return True


VISIBLE = """p.available=1 AND p.id NOT IN (SELECT photo_id FROM photo_flags WHERE archived=1)
 AND NOT EXISTS(SELECT 1 FROM live_pairs lp JOIN photos still ON still.id=lp.still_id
 WHERE lp.movie_id=p.id AND still.available=1)"""
READS = {"map_points", "places_summary", "place_search", "map_labels"}
WRITES = {"set_location"}


def photo_filter(parts, values, params):
    """Narrow a photo query to a named place, a map rectangle or photos without a location."""
    if params.get("place") is not None:
        parts.append("p.id IN (SELECT photo_id FROM photo_locations WHERE place_id=?)")
        values.append(int(params["place"]))
    if params.get("bounds") is not None:
        south, west, north, east = (float(v) for v in params["bounds"])
        span = "l.lon BETWEEN ? AND ?" if west <= east else "(l.lon>=? OR l.lon<=?)"
        parts.append(
            f"p.id IN (SELECT l.photo_id FROM photo_locations l WHERE l.lat BETWEEN ? AND ? AND {span})"
        )
        values.extend((south, north, west, east))
    if params.get("country"):
        parts.append(
            "p.id IN (SELECT l.photo_id FROM photo_locations l JOIN places pl ON pl.id=l.place_id WHERE pl.country=?)"
        )
        values.append(str(params["country"]))
    if params.get("located") is False:
        parts.append("p.id NOT IN (SELECT photo_id FROM photo_locations)")


def photo_location(db, photo_id):
    row = db.execute(
        """SELECT l.lat,l.lon,l.source,pl.label,pl.id FROM photo_locations l
        LEFT JOIN places pl ON pl.id=l.place_id WHERE l.photo_id=?""",
        (photo_id,),
    ).fetchone()
    return (
        {"lat": row[0], "lon": row[1], "source": row[2], "label": row[3] or "", "placeId": row[4]}
        if row
        else None
    )


def dispatch(app, db, method, p):
    if method == "map_labels":
        gazetteer = Gazetteer.load(app.models)
        if gazetteer is None:
            return {"cities": []}
        keep = np.nonzero(gazetteer.population >= 40000)[0]
        keep = keep[np.argsort(-gazetteer.population[keep])]
        return {
            "cities": [
                [
                    gazetteer.names[i],
                    round(float(gazetteer.lats[i]), 3),
                    round(float(gazetteer.lons[i]), 3),
                    int(gazetteer.population[i]),
                ]
                for i in keep
            ]
        }
    if method == "map_points":
        db.execute("BEGIN")
        rows = db.execute(
            f"""SELECT p.id,l.lat,l.lon,COALESCE(f.favourite,0) fav,l.place_id FROM photo_locations l
            JOIN photos p ON p.id=l.photo_id LEFT JOIN photo_flags f ON f.photo_id=p.id
            WHERE {VISIBLE} ORDER BY p.captured DESC,p.id DESC"""
        ).fetchall()
        return {"points": [[r[0], round(r[1], 5), round(r[2], 5), r[3], r[4]] for r in rows]}
    if method == "places_summary":
        db.execute("BEGIN")
        countries = db.execute(
            f"""SELECT pl.country,pl.country_code,COUNT(*) n,AVG(l.lat) lat,AVG(l.lon) lon,
            MAX(p.id) cover FROM photo_locations l JOIN places pl ON pl.id=l.place_id JOIN photos p ON p.id=l.photo_id
            WHERE {VISIBLE} GROUP BY pl.country ORDER BY n DESC,pl.country"""
        ).fetchall()
        towns = db.execute(
            f"""SELECT pl.id,pl.label,pl.town,pl.region,pl.country,COUNT(*) n,AVG(l.lat) lat,AVG(l.lon) lon,
            MAX(p.id) cover FROM photo_locations l JOIN places pl ON pl.id=l.place_id JOIN photos p ON p.id=l.photo_id
            WHERE {VISIBLE} GROUP BY pl.id ORDER BY n DESC,pl.label LIMIT 300"""
        ).fetchall()
        missing = db.execute(
            f"SELECT COUNT(*) FROM photos p WHERE {VISIBLE} AND p.id NOT IN (SELECT photo_id FROM photo_locations)"
        ).fetchone()[0]
        pending = db.execute(
            """SELECT COUNT(*) FROM photos p WHERE p.available=1 AND NOT EXISTS(SELECT 1 FROM metadata_checked m
            WHERE m.photo_id=p.id AND m.content_hash=p.hash AND m.version IN (?,?))""",
            (VERSION, UNREADABLE),
        ).fetchone()[0]
        unreadable = db.execute(
            """SELECT COUNT(*) FROM photos p JOIN metadata_checked m ON m.photo_id=p.id
            AND m.content_hash=p.hash WHERE p.available=1 AND m.version=?""",
            (UNREADABLE,),
        ).fetchone()[0]
        return {
            "countries": [dict(r) for r in countries],
            "places": [dict(r) for r in towns],
            "missing": missing,
            "pending": pending,
            "unreadable": unreadable,
        }
    if method == "place_search":
        text = str(p.get("text") or "").strip()
        db.execute("BEGIN")
        known = (
            db.execute(
                """SELECT pl.id,pl.label,AVG(l.lat) lat,AVG(l.lon) lon,COUNT(*) n FROM places pl
            JOIN photo_locations l ON l.place_id=pl.id WHERE instr(lower(pl.label),lower(?))>0
            GROUP BY pl.id ORDER BY n DESC LIMIT 8""",
                (text,),
            ).fetchall()
            if len(text) >= 2
            else []
        )
        gazetteer = Gazetteer.load(app.models)
        found = gazetteer.search(text) if gazetteer else []
        return {
            "library": [dict(r) for r in known],
            "world": [
                {
                    **f,
                    "label": label(
                        {"town": f["name"], "region": f["region"], "country": f["country"]}
                    ),
                }
                for f in found
            ],
        }
    if method == "set_location":
        ids = [int(i) for i in p.get("photoIds") or []][:5000]
        if not ids:
            raise ValueError("Select photos first.")
        with app.files_lock:
            db.execute("BEGIN IMMEDIATE")
            if p.get("clear"):
                return set_manual(db, Gazetteer.load(app.models), ids)
            return set_manual(db, Gazetteer.load(app.models), ids, p.get("lat"), p.get("lon"))
    raise ValueError("Unknown place operation")
