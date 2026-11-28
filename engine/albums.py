"""Manual album choices and live membership derived from recognised people."""

from datetime import date

import tags as visual_tags
import video_media

SCHEMA = """
CREATE TABLE IF NOT EXISTS albums(
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS album_people(
    album_id INTEGER NOT NULL REFERENCES albums(id) ON DELETE CASCADE,
    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    PRIMARY KEY(album_id, person_id)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS album_people_person ON album_people(person_id, album_id);
CREATE TABLE IF NOT EXISTS album_choices(
    album_id INTEGER NOT NULL REFERENCES albums(id) ON DELETE CASCADE,
    photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
    included INTEGER NOT NULL CHECK(included IN (0, 1)),
    PRIMARY KEY(album_id, photo_id)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS faces_person_photo ON faces(person_id, photo_id);
CREATE VIEW IF NOT EXISTS album_members AS
    SELECT album_id, photo_id FROM album_choices WHERE included = 1
    UNION
    SELECT ap.album_id, f.photo_id
    FROM album_people ap JOIN unignored_faces f ON f.person_id = ap.person_id
    WHERE NOT EXISTS (
        SELECT 1 FROM album_choices c WHERE c.album_id = ap.album_id
            AND c.photo_id = f.photo_id AND c.included = 0);
"""


def _ids(values, label):
    if not isinstance(values, list) or any(
        type(value) is not int or not 0 < value <= 2**63 - 1 for value in values
    ):
        raise ValueError(f"Choose valid {label}.")
    return list(dict.fromkeys(values))


def init_rules(db):
    if db.execute("SELECT 1 FROM settings WHERE key='album_ignored_faces_1'").fetchone():
        return
    db.executescript(
        f"""
        BEGIN;
        CREATE TABLE IF NOT EXISTS album_rules(album_id INTEGER PRIMARY KEY REFERENCES albums(id) ON DELETE CASCADE,
            people_mode TEXT NOT NULL, date_from TEXT NOT NULL, date_to TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS album_tags(album_id INTEGER REFERENCES albums(id) ON DELETE CASCADE,
            name TEXT NOT NULL COLLATE NOCASE, PRIMARY KEY(album_id,name)) WITHOUT ROWID;
        DROP VIEW album_members;
        CREATE VIEW album_members AS
        SELECT album_id,photo_id FROM album_choices WHERE included=1
        UNION
        SELECT ap.album_id,f.photo_id FROM album_people ap JOIN unignored_faces f ON f.person_id=ap.person_id
        WHERE NOT EXISTS(SELECT 1 FROM album_rules r WHERE r.album_id=ap.album_id)
          AND NOT EXISTS(SELECT 1 FROM album_choices c WHERE c.album_id=ap.album_id AND c.photo_id=f.photo_id AND c.included=0)
        UNION
        SELECT r.album_id,p.id FROM album_rules r JOIN photos p ON p.available=1
        WHERE {video_media.PRIMARY_ITEM}
          AND (r.date_from='' OR p.captured>=r.date_from) AND (r.date_to='' OR substr(p.captured,1,10)<=r.date_to)
          AND NOT EXISTS(SELECT 1 FROM album_choices c WHERE c.album_id=r.album_id AND c.photo_id=p.id AND c.included=0)
          AND (r.date_from<>'' OR r.date_to<>'' OR EXISTS(SELECT 1 FROM album_people WHERE album_id=r.album_id)
               OR EXISTS(SELECT 1 FROM album_tags WHERE album_id=r.album_id))
          AND (NOT EXISTS(SELECT 1 FROM album_people WHERE album_id=r.album_id) OR CASE WHEN r.people_mode='all' THEN
              NOT EXISTS(SELECT 1 FROM album_people ap WHERE ap.album_id=r.album_id AND NOT EXISTS(
                      SELECT 1 FROM unignored_faces f WHERE f.photo_id=p.id AND f.person_id=ap.person_id))
            ELSE EXISTS(SELECT 1 FROM unignored_faces f JOIN album_people ap ON ap.person_id=f.person_id
                      WHERE f.photo_id=p.id AND ap.album_id=r.album_id) END)
          AND NOT EXISTS(SELECT 1 FROM album_tags t WHERE t.album_id=r.album_id AND NOT EXISTS(
              SELECT 1 FROM photo_tags pt JOIN tag_scans s USING(content_hash)
              WHERE pt.content_hash=p.hash AND pt.name=t.name AND s.model_version='{visual_tags.MODEL_VERSION}'));
        INSERT OR IGNORE INTO settings VALUES('advanced_album_rules_1','1');
        INSERT INTO settings VALUES('album_ignored_faces_1','1');
        COMMIT;
    """
    )


def _rules(params):
    mode = params.get("peopleMode", "any")
    names = params.get("tags", [])
    if (
        mode not in ("any", "all")
        or not isinstance(names, list)
        or len(names) > 100
        or any(not isinstance(name, str) or not name.strip() or len(name) > 200 for name in names)
    ):
        raise ValueError("Choose valid people and tag filters.")
    start, end = params.get("dateFrom", ""), params.get("dateTo", "")
    for value in (start, end):
        if not isinstance(value, str) or (value and date.fromisoformat(value).isoformat() != value):
            raise ValueError("Enter a date in YYYY-MM-DD format.")
    if start and end and start > end:
        raise ValueError("The end date must follow the start date.")
    return (
        mode,
        sorted({name.strip().casefold(): name.strip() for name in names}.values()),
        start,
        end,
    )


def filter_rules(parts, values, params):
    mode, names, start, end = _rules(params)
    people = _ids(params.get("personIds", []), "people")
    if people:
        marks = ",".join("?" for _ in people)
        test = f"SELECT f.person_id FROM unignored_faces f WHERE f.photo_id=p.id AND f.person_id IN ({marks})"
        if mode == "all":
            parts.append("(SELECT COUNT(DISTINCT person_id) FROM (" + test + "))=?")
            values.extend([*people, len(people)])
        else:
            parts.append("EXISTS(" + test + ")")
            values.extend(people)
    for name in names:
        parts.append(
            "p.hash IN (SELECT content_hash FROM photo_tags JOIN tag_scans USING(content_hash) WHERE name=? AND model_version=?)"
        )
        values.extend((name, visual_tags.MODEL_VERSION))
    if start:
        parts.append("p.captured>=?")
        values.append(start)
    if end:
        parts.append("substr(p.captured,1,10)<=?")
        values.append(end)


def require_album(db, album_id):
    if (
        type(album_id) is not int
        or not 0 < album_id <= 2**63 - 1
        or not db.execute("SELECT 1 FROM albums WHERE id=?", (album_id,)).fetchone()
    ):
        raise ValueError("This album no longer exists.")
    return album_id


def list_albums(db):
    # Rank the matching photos once so the cover agrees with the newest-first
    # album grid, including when multiple photos share the same capture time.
    rows = db.execute(
        """
        WITH ranked AS (
            SELECT m.album_id, p.id, row_number() OVER (
                PARTITION BY m.album_id ORDER BY p.captured DESC, p.id DESC
            ) AS position
            FROM album_members m JOIN photos p ON p.id=m.photo_id WHERE p.available=1
        )
        SELECT a.id, a.name, count(r.id), max(CASE WHEN r.position=1 THEN r.id END)
        FROM albums a LEFT JOIN ranked r ON r.album_id=a.id
        GROUP BY a.id ORDER BY a.name COLLATE NOCASE, a.id
    """
    )
    albums = {
        album_id: dict(id=album_id, name=name, count=count, coverId=cover, personIds=[])
        for album_id, name, count, cover in rows
    }
    for album_id, person_id in db.execute(
        "SELECT album_id,person_id FROM album_people ORDER BY album_id,person_id"
    ):
        albums[album_id]["personIds"].append(person_id)
    for aid, mode, start, end in db.execute(
        "SELECT album_id,people_mode,date_from,date_to FROM album_rules"
    ):
        albums[aid].update(peopleMode=mode, dateFrom=start, dateTo=end, tags=[])
    for aid, name in db.execute("SELECT album_id,name FROM album_tags ORDER BY name"):
        albums[aid]["tags"].append(name)
    return list(albums.values())


def _set_choices(db, album_id, values, included):
    photo_ids = _ids(values, "photos")
    written = db.executemany(
        """
        INSERT INTO album_choices(album_id, photo_id, included)
        SELECT ?, id, ? FROM photos WHERE id=? AND available=1
        ON CONFLICT(album_id, photo_id) DO UPDATE SET included=excluded.included
    """,
        ((album_id, included, photo_id) for photo_id in photo_ids),
    )
    if written.rowcount != len(photo_ids):
        raise ValueError("A selected photo is no longer available.")


def save_album(db, params, create):
    name = params.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200:
        raise ValueError("Enter an album name of 1 to 200 characters.")
    people = _ids(params.get("personIds", [] if create else None), "people")
    if create:
        album_id = db.execute("INSERT INTO albums(name) VALUES(?)", (name.strip(),)).lastrowid
    else:
        album_id = require_album(db, params.get("id"))
        db.execute("UPDATE albums SET name=? WHERE id=?", (name.strip(), album_id))
        db.execute("DELETE FROM album_people WHERE album_id=?", (album_id,))
    written = db.executemany(
        "INSERT INTO album_people(album_id,person_id) SELECT ?,id FROM people WHERE id=?",
        ((album_id, person_id) for person_id in people),
    )
    if written.rowcount != len(people):
        raise ValueError("A selected person no longer exists. Choose their current group.")
    if create or any(key in params for key in ("peopleMode", "tags", "dateFrom", "dateTo")):
        mode, names, start, end = _rules(params)
        db.execute("DELETE FROM album_tags WHERE album_id=?", (album_id,))
        db.execute("DELETE FROM album_rules WHERE album_id=?", (album_id,))
        if mode == "all" or names or start or end:
            db.execute("INSERT INTO album_rules VALUES(?,?,?,?)", (album_id, mode, start, end))
            db.executemany(
                "INSERT INTO album_tags VALUES(?,?)", ((album_id, name) for name in names)
            )
    if create and "photoIds" in params:
        _set_choices(db, album_id, params["photoIds"], True)
    return {"id": album_id}


def merge_person(db, source_id, target_id):
    # The caller deletes the old person in this same transaction. Cascading
    # deletes then clean up just the source rules.
    db.execute(
        """
        INSERT OR IGNORE INTO album_people(album_id, person_id)
        SELECT album_id, ? FROM album_people WHERE person_id=?
    """,
        (target_id, source_id),
    )


def dispatch(db, method, params):
    if method == "albums":
        db.execute("BEGIN")
        return list_albums(db)
    db.execute("BEGIN IMMEDIATE")
    if method in ("create_album", "update_album"):
        return save_album(db, params, create=method == "create_album")
    album_id = require_album(db, params.get("id"))
    if method == "delete_album":
        db.execute("DELETE FROM albums WHERE id=?", (album_id,))
    else:
        _set_choices(db, album_id, params.get("photoIds"), method == "album_add")
    return {"ok": True}
