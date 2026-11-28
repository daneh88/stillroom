"""Memories: On this day, people through the years, trips and the best of each year.

Everything is worked out from the catalogue on this PC. A memory is a titled set
of distinct, good-looking photos; screenshots, documents, archived photos and
near-identical frames are left out.
"""

import math
from collections import defaultdict
from datetime import date, timedelta

import tags

SCHEMA = """
CREATE TABLE IF NOT EXISTS memory_hidden(key TEXT PRIMARY KEY, hidden_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
"""
WRITES = {"hide_memory"}
CARD_LIMIT = 40
MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]
SKIP_TAGS = ("Documents", "Screenshots")


def day_label(day):
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def _parse(captured):
    try:
        return date(int(captured[:4]), int(captured[5:7]), int(captured[8:10]))
    except (TypeError, ValueError):
        return None


def _distance_km(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 12742 * math.asin(min(1, math.sqrt(h)))


class Library:
    """A one-pass snapshot of the photos memories can use."""

    def __init__(self, db):
        # Face counts are aggregated once and joined, rather than counted per photo, which keeps
        # this snapshot fast on large libraries (see scripts/benchmark-places-memories.py).
        rows = db.execute(
            f"""WITH counts AS (SELECT u.photo_id,COUNT(*) faces,
                COUNT(DISTINCT CASE WHEN g.name<>'' THEN g.id END) named
                FROM unignored_faces u LEFT JOIN people g ON g.id=u.person_id GROUP BY u.photo_id)
            SELECT p.id,p.captured,p.hash,p.width,p.height,COALESCE(f.favourite,0) fav,
              COALESCE(c.named,0) named,COALESCE(c.faces,0) faces,
              l.lat,l.lon,pl.town,pl.region,pl.country
            FROM photos p LEFT JOIN counts c ON c.photo_id=p.id LEFT JOIN photo_flags f ON f.photo_id=p.id
            LEFT JOIN photo_locations l ON l.photo_id=p.id LEFT JOIN places pl ON pl.id=l.place_id
            WHERE p.available=1 AND COALESCE(f.archived,0)=0
              AND NOT EXISTS(SELECT 1 FROM video_files v WHERE v.photo_id=p.id)
              AND p.hash NOT IN (SELECT t.content_hash FROM photo_tags t JOIN tag_scans s USING(content_hash)
                                 WHERE s.model_version=? AND t.inferred=0 AND t.name IN ({",".join("?" * len(SKIP_TAGS))}))
            """,
            (tags.MODEL_VERSION, *SKIP_TAGS),
        ).fetchall()
        # Sorted here: an ORDER BY makes SQLite walk the date index row by row, about 4x slower.
        rows.sort(key=lambda r: (r["captured"] or "", r["id"]))
        self.photos = {}
        seen_hash = set()
        for r in rows:
            day = _parse(r["captured"])
            if not day or r["hash"] in seen_hash:
                continue
            seen_hash.add(r["hash"])
            megapixels = (r["width"] or 0) * (r["height"] or 0) / 1e6
            score = (
                3.0 * r["fav"]
                + 1.4 * min(r["named"], 3)
                + 0.4 * min(r["faces"], 4)
                + 0.35 * math.log1p(megapixels)
            )
            self.photos[r["id"]] = {
                "id": r["id"],
                "day": day,
                "captured": r["captured"],
                "score": score,
                "where": (r["lat"], r["lon"]) if r["lat"] is not None else None,
                "town": r["town"] or "",
                "region": r["region"] or "",
                "country": r["country"] or "",
            }
        self.similar = defaultdict(set)
        for a, b in db.execute("SELECT a,b FROM similar"):
            if a in self.photos and b in self.photos:
                self.similar[a].add(b)
                self.similar[b].add(a)
        self.people = defaultdict(list)
        for pid, person, name in db.execute(
            """SELECT DISTINCT u.photo_id,g.id,g.name FROM unignored_faces u
              JOIN people g ON g.id=u.person_id WHERE g.name<>'' AND g.id NOT IN (SELECT person_id FROM hidden_people)"""
        ):
            if pid in self.photos:
                self.people[(person, name)].append(pid)

    def best(self, ids, limit=CARD_LIMIT):
        """The highest-scoring photos, skipping near-identical frames, in date order."""
        chosen, blocked = [], set()
        for pid in sorted(
            set(ids), key=lambda i: (-self.photos[i]["score"], self.photos[i]["captured"], i)
        ):
            if pid in blocked:
                continue
            chosen.append(pid)
            blocked |= self.similar[pid]
            if len(chosen) >= limit:
                break
        chosen.sort(key=lambda i: (self.photos[i]["captured"], i))
        return chosen

    def cover(self, ids):
        return max(ids, key=lambda i: (self.photos[i]["score"], self.photos[i]["captured"]))


def card(lib, key, kind, title, subtitle, ids, limit=CARD_LIMIT):
    chosen = lib.best(ids, limit)
    if not chosen:
        return None
    days = [lib.photos[i]["day"] for i in chosen]
    return {
        "key": key,
        "kind": kind,
        "title": title,
        "subtitle": subtitle,
        "coverId": lib.cover(chosen),
        "photoIds": chosen,
        "count": len(chosen),
        "dateFrom": min(days).isoformat(),
        "dateTo": max(days).isoformat(),
    }


def _same_day(day, today):
    if (day.month, day.day) == (today.month, today.day):
        return True
    # In a non-leap year, 28 February also remembers 29 February.
    return (
        (today.month, today.day) == (2, 28)
        and (day.month, day.day) == (2, 29)
        and not _leap(today.year)
    )


def _leap(year):
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _near_day(day, today, days=3):
    try:
        anniversary = day.replace(year=today.year)
    except ValueError:
        anniversary = date(today.year, 2, 28)
    gap = abs((anniversary - today).days)
    return min(gap, 365 - gap) <= days


def on_this_day(lib, today):
    by_year = defaultdict(list)
    for p in lib.photos.values():
        if p["day"].year < today.year and _same_day(p["day"], today):
            by_year[p["day"].year].append(p["id"])
    cards = []
    if by_year:
        for year in sorted(by_year, reverse=True):
            ago = today.year - year
            day = lib.photos[by_year[year][0]]["day"]
            cards.append(
                card(
                    lib,
                    f"day:{year}-{today:%m%d}",
                    "on-this-day",
                    "1 year ago" if ago == 1 else f"{ago} years ago",
                    day_label(day),
                    by_year[year],
                )
            )
        return [c for c in cards if c]
    # No exact anniversary: remember the same week instead.
    for p in lib.photos.values():
        if p["day"].year < today.year and _near_day(p["day"], today):
            by_year[p["day"].year].append(p["id"])
    for year in sorted(by_year, reverse=True)[:3]:
        cards.append(
            card(
                lib,
                f"week:{year}-{today:%m%d}",
                "on-this-day",
                f"This week, {year}",
                f"{today.year - year} years ago" if today.year - year > 1 else "A year ago",
                by_year[year],
            )
        )
    return [c for c in cards if c]


def over_the_years(lib, today):
    by_year = defaultdict(list)
    for p in lib.photos.values():
        if p["day"].year < today.year and _near_day(p["day"], today):
            by_year[p["day"].year].append(p["id"])
    if len(by_year) < 3:
        return []
    picks = [pid for year in sorted(by_year) for pid in lib.best(by_year[year], 3)]
    years = sorted(by_year)
    return [
        c
        for c in [
            card(
                lib,
                f"years:{today:%m%d}",
                "over-the-years",
                "Over the years",
                f"This time of year, {years[0]}–{years[-1]}",
                picks,
            )
        ]
        if c
    ]


def people_highlights(lib, today, limit=None):
    cards = []
    candidates = []
    for (person, name), ids in lib.people.items():
        years = defaultdict(list)
        for pid in ids:
            years[lib.photos[pid]["day"].year].append(pid)
        if len(years) >= 2:
            candidates.append((person, name, years))
    candidates.sort(key=lambda c: c[0])
    if limit and candidates:
        # Feature different people on different days.
        start = today.toordinal() % len(candidates)
        candidates = (candidates[start:] + candidates[:start])[:limit]
    for person, name, years in candidates:
        picks = [pid for year in sorted(years) for pid in lib.best(years[year], 3)]
        first, last = min(years), max(years)
        cards.append(
            card(
                lib,
                f"person:{person}",
                "people",
                f"{name} through the years",
                f"{first}–{last} · {len(years)} years",
                picks,
            )
        )
    return [c for c in cards if c]


def trips(lib, today=None):
    located = [p for p in lib.photos.values() if p["where"]]
    if len(located) < 3:
        return []
    days_at = defaultdict(set)
    for p in located:
        days_at[(p["town"] or p["region"], p["country"])].add(p["day"])
    home_key = max(days_at, key=lambda k: (len(days_at[k]), k))
    home_points = [
        p["where"] for p in located if (p["town"] or p["region"], p["country"]) == home_key
    ]
    home = (
        sum(w[0] for w in home_points) / len(home_points),
        sum(w[1] for w in home_points) / len(home_points),
    )
    away = sorted(
        (p for p in located if _distance_km(p["where"], home) > 50),
        key=lambda p: (p["captured"], p["id"]),
    )
    groups, current = [], []
    for p in away:
        if current and (p["day"] - current[-1]["day"]).days > 1:
            groups.append(current)
            current = []
        current.append(p)
    if current:
        groups.append(current)
    cards = []
    for group in groups:
        start, end = group[0]["day"], group[-1]["day"]
        length = (end - start).days + 1
        if len(group) < 3 or length > 14:
            continue
        towns = defaultdict(int)
        countries = defaultdict(int)
        for p in group:
            towns[p["town"] or p["region"] or p["country"]] += 1
            countries[p["country"]] += 1
        main_town = max(towns, key=towns.get)
        home_country = home_key[1]
        if len(towns) == 1:
            where = main_town
        elif len(countries) == 1:
            where = (
                next(iter(countries))
                if next(iter(countries)) != home_country
                else max(
                    (p["region"] for p in group if p["region"]),
                    key=[p["region"] for p in group].count,
                    default=main_town,
                )
            )
        else:
            where = " and ".join(sorted(countries, key=countries.get, reverse=True)[:2])
        weekend = length <= 3 and any(
            d.weekday() >= 5 for d in (start + timedelta(n) for n in range(length))
        )
        title = (
            f"Weekend in {where}"
            if weekend
            else (f"Day in {where}" if length == 1 else f"Trip to {where}")
        )
        subtitle = f"{MONTHS[start.month - 1]} {start.year}" + (
            f" · {length} days" if length > 1 else ""
        )
        made = card(
            lib, f"trip:{start.isoformat()}", "trip", title, subtitle, [p["id"] for p in group]
        )
        if made:
            made["anniversary"] = bool(
                today and start.year < today.year and _near_day(start, today, 7)
            )
            cards.append(made)
    cards.sort(key=lambda c: c["dateFrom"], reverse=True)
    return cards


def year_highlights(lib, today):
    by_year = defaultdict(list)
    for p in lib.photos.values():
        if p["day"].year < today.year:
            by_year[p["day"].year].append(p["id"])
    cards = []
    for year in sorted(by_year, reverse=True):
        if len(by_year[year]) >= 6:
            made = card(
                lib,
                f"year:{year}",
                "year",
                f"Best of {year}",
                f"{len(by_year[year])} photos that year",
                by_year[year],
                30,
            )
            if made:
                cards.append(made)
    return cards


def parse_today(params):
    raw = str(params.get("today") or "")
    try:
        return date.fromisoformat(raw) if raw else date.today()
    except ValueError:
        raise ValueError("Use a YYYY-MM-DD date.") from None


def memories(db, today):
    db.execute("BEGIN")
    hidden = {row[0] for row in db.execute("SELECT key FROM memory_hidden")}
    lib = Library(db)
    keep = lambda cards: [c for c in cards if c["key"] not in hidden]
    day = keep(on_this_day(lib, today))
    years = keep(over_the_years(lib, today))
    people = keep(people_highlights(lib, today))
    featured = keep(people_highlights(lib, today, limit=2))
    journeys = keep(trips(lib, today))
    best = keep(year_highlights(lib, today))
    strip = years + day + featured + [t for t in journeys if t.get("anniversary")]
    if best:
        strip.append(best[today.isocalendar()[1] % len(best)])
    return {
        "today": today.isoformat(),
        "strip": strip,
        "groups": [
            {"title": "On this day", "cards": years + day},
            {"title": "People", "cards": people},
            {"title": "Trips", "cards": journeys},
            {"title": "Years", "cards": best},
        ],
    }


def dispatch(db, method, params):
    """Writes only; Catalogue.memories serves the read so it can reuse the last answer."""
    if method == "hide_memory":
        key = str(params.get("key") or "")
        if not key or len(key) > 120:
            raise ValueError("Choose a memory.")
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT OR REPLACE INTO memory_hidden(key) VALUES(?)", (key,))
        return {"ok": True}
    raise ValueError("Unknown memories operation")
