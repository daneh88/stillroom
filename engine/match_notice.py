"""Persistent read state for the candidates on each person's review screen."""

import face_matching


def init_schema(db):
    db.execute(
        """CREATE TABLE IF NOT EXISTS face_suggestion_seen(
        person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
        face_id INTEGER NOT NULL REFERENCES faces(id) ON DELETE CASCADE,
        PRIMARY KEY(person_id,face_id)) WITHOUT ROWID"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS suggestion_seen_face ON face_suggestion_seen(face_id)")


def merge_person(db, source_id, target_id):
    db.execute(
        """INSERT OR IGNORE INTO face_suggestion_seen(person_id,face_id)
        SELECT ?,face_id FROM face_suggestion_seen WHERE person_id=?""",
        (target_id, source_id),
    )


def _candidate_pairs(db, face_ids=None):
    profiles = face_matching.NamedProfiles(db)
    for candidate in face_matching.review_candidates(db, profiles, face_ids=face_ids):
        yield candidate.person, candidate.row[0]


def summary(db):
    seen = {tuple(row) for row in db.execute("SELECT person_id,face_id FROM face_suggestion_seen")}
    counts = {}
    for person_id, face_id in _candidate_pairs(db):
        counts_for_person = counts.setdefault(
            person_id, {"id": person_id, "newCount": 0, "count": 0}
        )
        counts_for_person["count"] += 1
        if (person_id, face_id) not in seen:
            counts_for_person["newCount"] += 1
    people = [counts[person_id] for person_id in sorted(counts)]
    return {
        "totalNew": sum(p["newCount"] for p in people),
        "totalPending": sum(p["count"] for p in people),
        "people": people,
    }


def rescan(db):
    profiles = face_matching.NamedProfiles(db)
    report = dict(
        scannedFaces=0,
        scannedPhotos=0,
        namedProfiles=len(profiles.ids),
        strongTotal=0,
        weakerTotal=0,
        supportedTotal=0,
        totalNew=0,
        people=[],
    )
    if not profiles.ids:
        return report
    report["scannedFaces"], report["scannedPhotos"] = db.execute(
        "SELECT COUNT(*),COUNT(DISTINCT f.photo_id)" + face_matching.ELIGIBLE_UNNAMED
    ).fetchone()
    seen = {tuple(row) for row in db.execute("SELECT person_id,face_id FROM face_suggestion_seen")}
    counts = {}
    supported = {}
    for match in face_matching.review_candidates(
        db, profiles, include_weaker=True, with_support=True
    ):
        person = counts.setdefault(
            match.person,
            dict(id=match.person, strongCount=0, weakerCount=0, supportedCount=0, newCount=0),
        )
        if match.strong:
            person["strongCount"] += 1
            if (match.person, match.row[0]) not in seen:
                person["newCount"] += 1
        else:
            person["weakerCount"] += 1
            if match.supporting:
                supported.setdefault(match.person, []).append(match)
    for pid, matches in supported.items():
        counts[pid]["supportedCount"] = len(face_matching.supported_matches(db, pid, matches))
    report["people"] = [counts[person] for person in sorted(counts)]
    report["strongTotal"] = sum(person["strongCount"] for person in counts.values())
    report["weakerTotal"] = sum(person["weakerCount"] for person in counts.values())
    report["supportedTotal"] = sum(person["supportedCount"] for person in counts.values())
    report["totalNew"] = sum(person["newCount"] for person in counts.values())
    return report


def mark_seen(db, person_id, face_ids):
    if type(person_id) is not int or person_id < 1:
        raise ValueError("Choose an existing named person.")
    if (
        not isinstance(face_ids, list)
        or len(face_ids) > face_matching.MAX_SUGGESTIONS
        or any(type(face_id) is not int or face_id < 1 for face_id in face_ids)
    ):
        raise ValueError("Choose the suggested faces shown on this page.")
    if not face_ids:
        return {"ok": True, "marked": 0}
    # A person or candidate may have changed between rendering and this call.
    # Restrict revalidation to this page and persist only still-eligible pairs.
    pairs = ((pid, fid) for pid, fid in _candidate_pairs(db, face_ids) if pid == person_id)
    marked = db.executemany(
        "INSERT OR IGNORE INTO face_suggestion_seen VALUES(?,?)", pairs
    ).rowcount
    return {"ok": True, "marked": marked}
