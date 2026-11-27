"""Persistent read state for the candidates on each person's review screen."""
import numpy as np

import face_matching


def init_schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS face_suggestion_seen(
        person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
        face_id INTEGER NOT NULL REFERENCES faces(id) ON DELETE CASCADE,
        PRIMARY KEY(person_id,face_id)) WITHOUT ROWID""")
    db.execute("CREATE INDEX IF NOT EXISTS suggestion_seen_face ON face_suggestion_seen(face_id)")


def merge_person(db, source_id, target_id):
    db.execute("""INSERT OR IGNORE INTO face_suggestion_seen(person_id,face_id)
        SELECT ?,face_id FROM face_suggestion_seen WHERE person_id=?""", (target_id,source_id))


def _candidate_pairs(db, face_ids=None):
    profiles = face_matching.NamedProfiles(db)
    if not profiles.ids:
        return
    occupied = {tuple(row) for row in db.execute("""SELECT f.photo_id,f.person_id FROM faces f
        JOIN people p ON p.id=f.person_id WHERE p.name<>''""")}
    dismissed = {tuple(row) for row in db.execute("""SELECT d.person_id,f.embedding FROM face_dismissals d
        JOIN faces f ON f.id=d.face_id""")}
    query = """SELECT f.id,f.photo_id,f.embedding FROM faces f
        JOIN people p ON p.id=f.person_id JOIN photos ph ON ph.id=f.photo_id
        WHERE p.name='' AND ph.available=1 AND length(f.embedding)>0
        AND NOT EXISTS(SELECT 1 FROM hidden_people h WHERE h.person_id=p.id)"""
    params = () if face_ids is None else face_ids
    if face_ids is not None:
        query += " AND f.id IN (" + ",".join("?" for _ in face_ids) + ")"
    cursor = db.execute(query, params)
    while rows := cursor.fetchmany(128):
        vectors = np.asarray([np.frombuffer(row[2],dtype="<f4") for row in rows])
        scores = np.maximum.reduceat(vectors @ profiles.vectors.T, profiles.offsets, axis=1)
        # Compare with the best named identity. For the leading identity its
        # own score always passes; for all others this is their strongest rival.
        eligible = ((scores >= face_matching.REVIEW_SIMILARITY) &
                    (scores + face_matching.MIN_LEAD >= scores.max(axis=1,keepdims=True)))
        for row_index, person_index in zip(*np.nonzero(eligible)):
            face_id, photo_id, embedding = rows[row_index]
            person_id = profiles.ids[person_index]
            if (photo_id,person_id) not in occupied and (person_id,embedding) not in dismissed:
                yield person_id, face_id


def summary(db):
    seen = {tuple(row) for row in db.execute("SELECT person_id,face_id FROM face_suggestion_seen")}
    counts = {}
    for person_id,face_id in _candidate_pairs(db):
        counts_for_person = counts.setdefault(person_id, {"id":person_id,"newCount":0,"count":0})
        counts_for_person["count"] += 1
        if (person_id,face_id) not in seen:
            counts_for_person["newCount"] += 1
    people = [counts[person_id] for person_id in sorted(counts)]
    return {"totalNew":sum(p["newCount"] for p in people),
            "totalPending":sum(p["count"] for p in people), "people":people}


def mark_seen(db, person_id, face_ids):
    if type(person_id) is not int or person_id < 1:
        raise ValueError("Choose an existing named person.")
    if (not isinstance(face_ids,list) or len(face_ids) > face_matching.MAX_SUGGESTIONS or
            any(type(face_id) is not int or face_id < 1 for face_id in face_ids)):
        raise ValueError("Choose the suggested faces shown on this page.")
    if not face_ids:
        return {"ok":True,"marked":0}
    # A person or candidate may have changed between rendering and this call.
    # Restrict revalidation to this page and persist only still-eligible pairs.
    pairs = ((pid,fid) for pid,fid in _candidate_pairs(db,face_ids) if pid == person_id)
    marked = db.executemany("INSERT OR IGNORE INTO face_suggestion_seen VALUES(?,?)", pairs).rowcount
    return {"ok":True,"marked":marked}
