"""Timeline collections, capture date corrections and non-destructive burst stacks."""

from datetime import date
from itertools import groupby


SCHEMA = """
CREATE TABLE IF NOT EXISTS photo_flags(
    photo_id INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
    favourite INTEGER NOT NULL DEFAULT 0, archived INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS capture_overrides(
    photo_id INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
    content_hash TEXT NOT NULL, captured TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS stack_picks(
    choice INTEGER PRIMARY KEY AUTOINCREMENT,
    photo_id INTEGER UNIQUE NOT NULL REFERENCES photos(id) ON DELETE CASCADE);
"""


def ids(params):
    values = params.get("photoIds")
    if (
        not isinstance(values, list)
        or not values
        or any(type(v) is not int or not 0 < v <= 2**63 - 1 for v in values)
    ):
        raise ValueError("Choose at least one photo.")
    return list(dict.fromkeys(values))


def items(db, photo_ids, photo_dict):
    # SQLite builds differ in the maximum number of bound parameters.
    by_id = {}
    for offset in range(0, len(photo_ids), 400):
        chunk = photo_ids[offset : offset + 400]
        rows = db.execute(
            f"""SELECT p.*,COALESCE(f.favourite,0) AS is_favourite,
            COALESCE(f.archived,0) AS is_archived FROM photos p
            LEFT JOIN photo_flags f ON f.photo_id=p.id WHERE p.available=1
            AND p.id IN ({','.join('?' for _ in chunk)})""",
            chunk,
        )
        for row in rows:
            by_id[row["id"]] = {
                **photo_dict(row),
                "favourite": bool(row["is_favourite"]),
                "archived": bool(row["is_archived"]),
            }
    return [by_id[value] for value in photo_ids if value in by_id]


def _burst_groups(db, visible):
    """Join near-identical shots from the same folder and capture session."""
    parent = {}

    def root(photo_id):
        while photo_id in parent:
            parent[photo_id] = parent.get(parent[photo_id], parent[photo_id])
            photo_id = parent[photo_id]
        return photo_id

    def join(left, right):
        if left in visible and right in visible:
            a, b = root(left), root(right)
            if a != b:
                parent[max(a, b)] = min(a, b)

    # Start from known similarity pairs. Without this join order SQLite can
    # compare every pair of photos in a large folder before consulting similar.
    for left, right in db.execute(
        """SELECT s.a,s.b FROM similar s
        CROSS JOIN photos a ON a.id=s.a CROSS JOIN photos b ON b.id=s.b
        WHERE a.available=1 AND b.available=1 AND a.folder_key=b.folder_key
        AND ABS(unixepoch(a.captured)-unixepoch(b.captured))<=120"""
    ):
        join(left, right)
    # Equality copies are deliberately absent from the near-match index.
    # Use adjacent rows per digest; a pairwise self join is quadratic for bursts.
    for _, equal_rows in groupby(
        db.execute(
            """SELECT id,folder_key,hash,unixepoch(captured)
        FROM photos WHERE available=1 AND hash IN (
        SELECT hash FROM photos WHERE available=1 GROUP BY hash HAVING count(*)>1)
        ORDER BY hash,folder_key,captured,id"""
        ),
        key=lambda r: (r[1], r[2]),
    ):
        previous = None
        for row in equal_rows:
            if row[0] not in visible or row[3] is None:
                continue
            if previous is not None and row[3] - previous[3] <= 120:
                join(previous[0], row[0])
            previous = row
    groups = {}
    for photo_id in parent:
        rep = root(photo_id)
        groups.setdefault(rep, [rep]).append(photo_id)
    return groups.values()


def index(db, params, source, values):
    collection = params.get("collection", "library")
    if collection == "archive":
        source += " AND p.id IN (SELECT photo_id FROM photo_flags WHERE archived=1)"
    elif collection == "favourites":
        source += " AND p.id IN (SELECT photo_id FROM photo_flags WHERE favourite=1)"
    elif collection == "library":
        if not params.get("query"):
            source += " AND p.id NOT IN (SELECT photo_id FROM photo_flags WHERE archived=1)"
    else:
        raise ValueError("Choose a timeline collection.")
    direction = "ASC" if params.get("order") == "oldest" else "DESC"
    rows = list(
        db.execute(
            "SELECT p.id,p.captured,p.width*p.height"
            + source
            + f" ORDER BY p.captured {direction},p.id {direction}",
            values,
        )
    )
    stacks = {}
    hidden = set()
    if params.get("stacks") and len(rows) > 1:
        rank = {r[0]: (r[2] or 0, -r[0]) for r in rows}
        picks = dict(db.execute("SELECT photo_id,choice FROM stack_picks"))
        for members in _burst_groups(db, rank):
            cover = max(members, key=lambda i: (picks.get(i, 0), rank[i]))
            stacks[cover] = sorted(members)
            hidden.update(i for i in members if i != cover)
    groups = []
    for capture_day, group in groupby(
        (r for r in rows if r[0] not in hidden), key=lambda r: r[1][:10]
    ):
        groups.append({"date": capture_day, "ids": [r[0] for r in group]})
    return {"days": groups, "stacks": stacks, "total": len(rows)}


def edit(db, method, params):
    db.execute("BEGIN IMMEDIATE")
    selected = ids(params)
    if method == "set_stack_pick":
        if len(selected) != 1:
            raise ValueError("Choose one top pick.")
        stmt = "INSERT OR REPLACE INTO stack_picks(photo_id) SELECT id FROM photos WHERE id=? AND available=1"
        changed = db.execute(stmt, selected).rowcount
    elif method == "correct_photo_dates":
        raw_date = params.get("date")
        try:
            valid = date.fromisoformat(raw_date).isoformat()
            if valid != raw_date:
                raise ValueError()
        except (TypeError, ValueError):
            raise ValueError("Choose a valid capture date.") from None
        changed = db.executemany(
            """INSERT OR REPLACE INTO capture_overrides(photo_id,content_hash,captured)
            SELECT id,hash,? || substr(captured,11) FROM photos WHERE id=? AND available=1""",
            ((valid, i) for i in selected),
        ).rowcount
        db.executemany(
            """UPDATE photos SET captured=(SELECT captured FROM capture_overrides WHERE photo_id=photos.id)
            WHERE id=? AND available=1""",
            ((i,) for i in selected),
        )
    else:
        field = params.get("field")
        value = params.get("value")
        if field not in ("archived", "favourite") or type(value) is not bool:
            raise ValueError("Choose an archive or favourite setting.")
        changed = db.executemany(
            f"""INSERT INTO photo_flags(photo_id,{field})
            SELECT id,? FROM photos WHERE id=? AND available=1
            ON CONFLICT(photo_id) DO UPDATE SET {field}=excluded.{field}""",
            ((int(value), i) for i in selected),
        ).rowcount
    if changed != len(selected):
        raise ValueError("A selected photo is no longer available.")
    return {"updated": changed}
