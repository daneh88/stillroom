"""Persistent face-review decisions and correction from an individual photograph."""

import math


def init_schema(db):
    db.execute(
        """CREATE TABLE IF NOT EXISTS hidden_people(
        person_id INTEGER PRIMARY KEY REFERENCES people(id) ON DELETE CASCADE)"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS accepted_batches(
        id INTEGER PRIMARY KEY AUTOINCREMENT, person_id INTEGER NOT NULL, name TEXT NOT NULL,
        created TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')))"""
    )
    # History survives a deleted face or group. IDs are never recycled by the
    # face scanner. Only entries still attached to the original decision can undo.
    db.execute(
        """CREATE TABLE IF NOT EXISTS accepted_faces(
        batch_id INTEGER NOT NULL REFERENCES accepted_batches(id) ON DELETE CASCADE,
        face_id INTEGER NOT NULL, photo_id INTEGER NOT NULL, source_id INTEGER NOT NULL,
        prior_origin TEXT, state TEXT NOT NULL DEFAULT 'recording',
        PRIMARY KEY(batch_id,face_id)) WITHOUT ROWID"""
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS accepted_face_history ON accepted_faces(face_id) WHERE state='active'"
    )
    for name, event in (
        (
            "accepted_face_moved",
            "AFTER UPDATE OF person_id,embedding ON faces WHEN OLD.person_id<>NEW.person_id OR OLD.embedding<>NEW.embedding",
        ),
        ("accepted_face_removed", "AFTER DELETE ON faces"),
    ):
        db.execute(
            f"""CREATE TRIGGER IF NOT EXISTS {name} {event} BEGIN
            UPDATE accepted_faces SET state='changed' WHERE face_id=OLD.id AND state='active'; END"""
        )


def record_acceptance(db, person_id, assignments):
    batch = db.execute(
        """INSERT INTO accepted_batches(person_id,name)
        SELECT id,name FROM people WHERE id=?""",
        (person_id,),
    ).lastrowid
    db.executemany(
        """INSERT INTO accepted_faces(batch_id,face_id,photo_id,source_id,prior_origin)
        SELECT ?,f.id,f.photo_id,f.person_id,e.origin FROM faces f
        LEFT JOIN face_examples e ON e.face_id=f.id WHERE f.id=? AND f.person_id=?""",
        ((batch, face_id, source_id) for face_id, source_id in assignments),
    )
    return batch


def set_hidden(db, person_id, hidden):
    if type(hidden) is not bool:
        raise ValueError("Choose whether to hide or restore this person.")
    if not db.execute("SELECT 1 FROM people WHERE id=? AND name=''", (person_id,)).fetchone():
        raise ValueError("Only an unnamed group can be dismissed.")
    if hidden:
        db.execute("INSERT OR IGNORE INTO hidden_people VALUES(?)", (person_id,))
    else:
        db.execute("DELETE FROM hidden_people WHERE person_id=?", (person_id,))
    return {"ok": True}


def set_cover(db, person_id, face_id):
    from face_matching import CURRENT_FACE_SCAN

    if (
        type(person_id) is not int
        or not db.execute("SELECT 1 FROM people WHERE id=? AND name<>''", (person_id,)).fetchone()
    ):
        raise ValueError("Choose a named person first.")
    if face_id is None:
        db.execute("DELETE FROM person_covers WHERE person_id=?", (person_id,))
    else:
        if (
            type(face_id) is not int
            or not db.execute(
                f"""SELECT 1 FROM unignored_faces f
                JOIN photos ph ON ph.id=f.photo_id WHERE f.id=? AND f.person_id=? AND ph.available=1 AND {CURRENT_FACE_SCAN}""",
                (face_id, person_id),
            ).fetchone()
        ):
            raise ValueError("Choose an available photo of this person.")
        db.execute(
            "INSERT OR REPLACE INTO person_covers(person_id,face_id) VALUES(?,?)",
            (person_id, face_id),
        )
    return {"ok": True}


def recent(db, before):
    rows = db.execute(
        """SELECT b.id,b.name,b.created,count(*),sum(a.state='active')
        FROM (SELECT * FROM accepted_batches WHERE ? IS NULL OR id<? ORDER BY id DESC LIMIT 31) b
        JOIN accepted_faces a ON a.batch_id=b.id GROUP BY b.id ORDER BY b.id DESC""",
        (before, before),
    ).fetchall()
    return {
        "items": [
            dict(id=i, name=n, created=dt, count=c, active=k) for i, n, dt, c, k in rows[:30]
        ],
        "more": len(rows) > 30,
    }


def batch_items(db, batch, after):
    rows = db.execute(
        """SELECT a.face_id,a.photo_id,ph.name,a.state,ph.available
        FROM accepted_faces a LEFT JOIN photos ph ON ph.id=a.photo_id
        WHERE a.batch_id=? AND a.face_id>? ORDER BY a.face_id LIMIT 49""",
        (batch, after),
    ).fetchall()
    return {
        "items": [
            dict(faceId=f, photoId=p, name=n or "Unavailable photo", state=s, available=bool(v))
            for f, p, n, s, v in rows[:48]
        ],
        "more": len(rows) > 48,
    }


def undo(db, batch, face_id=None):
    rows = db.execute(
        """SELECT a.face_id,a.source_id,a.prior_origin FROM accepted_faces a
        JOIN accepted_batches b ON b.id=a.batch_id JOIN faces f ON f.id=a.face_id AND f.person_id=b.person_id
        JOIN face_examples e ON e.face_id=f.id AND e.origin='confirmed'
        WHERE a.batch_id=? AND a.state='active' AND (? IS NULL OR a.face_id=?)""",
        (batch, face_id, face_id),
    ).fetchall()
    destinations = {}
    for face, source, origin in rows:
        if source not in destinations:
            group = db.execute("SELECT name FROM people WHERE id=?", (source,)).fetchone()
            if group is None:
                db.execute("INSERT INTO people(id) VALUES(?)", (source,))
            # If the source has since been named, preserve that later choice.
            destinations[source] = (
                source
                if not group or not group[0]
                else db.execute("INSERT INTO people DEFAULT VALUES").lastrowid
            )
        db.execute(
            "UPDATE accepted_faces SET state='undone' WHERE batch_id=? AND face_id=?", (batch, face)
        )
        db.execute("UPDATE faces SET person_id=? WHERE id=?", (destinations[source], face))
        db.execute("DELETE FROM face_examples WHERE face_id=?", (face,))
        if origin:
            db.execute("INSERT INTO face_examples VALUES(?,?)", (face, origin))
    return {"undone": len(rows)}


def photo_faces(db, photo_id):
    from face_matching import CURRENT_FACE_SCAN

    rows = db.execute(
        f"""SELECT f.id,p.id,p.name,h.person_id,length(f.embedding)=0,
              p.name<>'' AND length(f.embedding)>0 AND e.origin IS NOT 'confirmed' AND ph.available=1 AND {CURRENT_FACE_SCAN},
              f.x,f.y,f.w,f.h FROM unignored_faces f JOIN people p ON p.id=f.person_id
              JOIN photos ph ON ph.id=f.photo_id LEFT JOIN face_examples e ON e.face_id=f.id
              LEFT JOIN hidden_people h ON h.person_id=p.id WHERE f.photo_id=? ORDER BY f.x,f.y,f.id""",
        (photo_id,),
    )
    return [
        dict(
            faceId=f,
            personId=p,
            name=n,
            hidden=bool(h),
            manual=m,
            canConfirmExample=bool(eligible),
            box=[x, y, w, height],
        )
        for f, p, n, h, m, eligible, x, y, w, height in rows
    ]


def named_target(db, params):
    import faces

    if params.get("targetId"):
        target = db.execute(
            "SELECT id FROM people WHERE id=? AND name<>''", (params["targetId"],)
        ).fetchone()
        if not target:
            raise ValueError("Choose an existing named person.")
        return target[0]
    raw = params.get("name")
    if not isinstance(raw, str) or not (name := faces._tidy_name(raw)) or len(name) > 200:
        raise ValueError("Enter a name of 1–200 characters.")
    matches = [
        pid
        for pid, label in db.execute("SELECT id,name FROM people WHERE name<>''")
        if faces._tidy_name(label).casefold() == name.casefold()
    ]
    if len(matches) > 1:
        raise ValueError("Choose the intended person from the list of existing names.")
    return (
        matches[0]
        if matches
        else db.execute("INSERT INTO people(name) VALUES(?)", (name,)).lastrowid
    )


def correct_face(db, p):
    from face_matching import CURRENT_FACE_SCAN

    row = db.execute(
        f"""SELECT f.person_id,g.name,length(f.embedding),ph.available=1 AND {CURRENT_FACE_SCAN}
        FROM unignored_faces f JOIN people g ON g.id=f.person_id JOIN photos ph ON ph.id=f.photo_id
        WHERE f.id=? AND f.photo_id=?""",
        (p["faceId"], p["id"]),
    ).fetchone()
    if not row or row[0] != p["sourceId"]:
        raise ValueError("This face has changed. Open it again to choose a name.")
    face = p["faceId"]
    if p.get("remove") is True:
        if not row[1]:
            raise ValueError("This face already has no name.")
        if row[2]:
            import faces

            return faces.split_face(db, face)
        db.execute("DELETE FROM faces WHERE id=?", (face,))
        return {"ok": True}
    target = named_target(db, p)
    if target == row[0]:
        if row[2]:
            if not row[3]:
                raise ValueError(
                    "This face is unavailable or its photo has changed. Reopen it after scanning."
                )
            db.execute(
                """INSERT INTO face_examples VALUES(?,'confirmed')
                ON CONFLICT(face_id) DO UPDATE SET origin='confirmed' WHERE origin<>'confirmed'""",
                (face,),
            )
        return {"ok": True}
    if db.execute(
        "SELECT 1 FROM unignored_faces WHERE photo_id=? AND person_id=?", (p["id"], target)
    ).fetchone():
        raise ValueError("That person is already tagged in this photo.")
    if row[1] and row[2]:
        db.execute("INSERT OR IGNORE INTO face_dismissals VALUES(?,?)", (row[0], face))
    db.execute("UPDATE faces SET person_id=? WHERE id=?", (target, face))
    db.execute("DELETE FROM face_dismissals WHERE person_id=? AND face_id=?", (target, face))
    if row[2]:
        db.execute("INSERT OR REPLACE INTO face_examples VALUES(?,'confirmed')", (face,))
    db.execute(
        "DELETE FROM people WHERE id=? AND name='' AND NOT EXISTS(SELECT 1 FROM faces WHERE person_id=?)",
        (row[0], row[0]),
    )
    return {"ok": True}


def manual_face(db, app, p):
    import faces
    import media
    from catalogue import active_photo, checked_file

    photo = active_photo(db, p["id"])
    box = p.get("box")
    if (
        not isinstance(box, list)
        or len(box) != 4
        or any(type(v) not in (float, int) or not math.isfinite(v) or v < 0 for v in box)
        or min(box[2:]) <= 0
        or box[0] + box[2] > 1.000001
        or box[1] + box[3] > 1.000001
    ):
        raise ValueError("Select the face within the photo.")
    existing = list(
        db.execute("SELECT person_id,x,y,w,h FROM unignored_faces WHERE photo_id=?", (photo["id"],))
    )
    target = named_target(db, p)
    if any(row[0] == target for row in existing):
        raise ValueError("That person is already tagged in this photo.")
    if any(faces._overlap(box, row[1:]) > 0.35 for row in existing):
        raise ValueError("Choose the existing face in this part of the photo.")
    image = media.read_image(checked_file(photo), 1600)
    face = db.execute(
        """INSERT INTO faces(photo_id,person_id,embedding,x,y,w,h)
        VALUES(?,?,X'',?,?,?,?)""",
        (photo["id"], target, *box),
    ).lastrowid
    faces.FaceEngine(app.models, app.data)._write_crop(image, box, face)
    return {"ok": True, "faceId": face}


READS = {"hidden_people", "recently_accepted", "accepted_batch_items", "photo_people"}
WRITES = {
    "set_person_hidden",
    "set_person_cover",
    "undo_face_acceptance",
    "correct_photo_face",
    "add_manual_face",
}


def dispatch(db, app, method, params):
    if method == "hidden_people":
        import faces

        return faces.people(db, hidden=True)
    if method == "recently_accepted":
        return recent(db, params.get("before"))
    if method == "accepted_batch_items":
        return batch_items(db, params["id"], params.get("after", 0))
    if method == "photo_people":
        return photo_faces(db, params["id"])
    with app.files_lock:
        db.execute("BEGIN IMMEDIATE")
        if method == "set_person_hidden":
            return set_hidden(db, params["id"], params.get("hidden"))
        if method == "set_person_cover":
            return set_cover(db, params["id"], params["faceId"])
        if method == "undo_face_acceptance":
            return undo(db, params["id"], params.get("faceId"))
        if method == "correct_photo_face":
            return correct_face(db, params)
        return manual_face(db, app, params)
