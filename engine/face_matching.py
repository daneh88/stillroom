"""Saved reference faces, import matching and local suggestions for a named person."""
import numpy as np
import people_review


MIN_SIMILARITY = 0.52
MIN_LEAD = 0.035
REVIEW_SIMILARITY = 0.38
MAX_SUGGESTIONS = 100


def init_schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS face_examples(
        face_id INTEGER PRIMARY KEY REFERENCES faces(id) ON DELETE CASCADE,
        origin TEXT NOT NULL CHECK(origin IN ('legacy','group','confirmed')))""")
    db.execute("""CREATE TABLE IF NOT EXISTS face_dismissals(
        person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
        face_id INTEGER NOT NULL REFERENCES faces(id) ON DELETE CASCADE,
        PRIMARY KEY(person_id,face_id)) WITHOUT ROWID""")
    db.execute("CREATE INDEX IF NOT EXISTS dismissals_face ON face_dismissals(face_id)")
    db.execute("""CREATE TABLE IF NOT EXISTS face_profile_state(
        id INTEGER PRIMARY KEY CHECK(id=1), revision BLOB NOT NULL)""")
    # The revision is transactional, including if an update subsequently rolls
    # back. Ordinary automatic assignments never invalidate the named profiles.
    for trigger,change in (
        ("example_insert","AFTER INSERT ON face_examples"),
        ("example_delete","AFTER DELETE ON face_examples"),
        ("example_update","AFTER UPDATE OF person_id,embedding ON faces WHEN "
         "EXISTS(SELECT 1 FROM face_examples WHERE face_id=NEW.id)"),
        ("example_name","AFTER UPDATE OF name ON people WHEN (OLD.name='')<>(NEW.name='')"),
        ("example_available","AFTER UPDATE OF available ON photos WHEN OLD.available<>NEW.available "
         "AND EXISTS(SELECT 1 FROM faces f JOIN face_examples e ON e.face_id=f.id WHERE f.photo_id=NEW.id)"),
    ):
        db.execute(f"CREATE TRIGGER IF NOT EXISTS {trigger} {change} BEGIN "
                   "UPDATE face_profile_state SET revision=randomblob(16) WHERE id=1; END")
    installed = db.execute("INSERT OR IGNORE INTO face_profile_state VALUES(1,randomblob(16))").rowcount
    if installed:
        # Older releases stored the named group, but no individual approvals.
        db.execute("""INSERT INTO face_examples(face_id,origin)
            SELECT f.id,'legacy' FROM faces f JOIN people p ON p.id=f.person_id WHERE p.name<>'' """)


def mark_group(db, person_id):
    db.execute("INSERT OR IGNORE INTO face_examples SELECT id,'group' FROM faces WHERE person_id=? AND length(embedding)>0", (person_id,))


def copy_assignment(db, digest, face, used_people):
    # A later copy might have been manually corrected since the first copy
    # was scanned. Compare the same measured face at the same location only.
    _, _, embedding, *box = face
    peers = db.execute("""SELECT f.person_id,p.name,e.origin FROM face_scans s
        JOIN faces f ON f.photo_id=s.photo_id JOIN people p ON p.id=f.person_id
        LEFT JOIN face_examples e ON e.face_id=f.id WHERE s.content_hash=? AND f.embedding=?
        AND f.x=? AND f.y=? AND f.w=? AND f.h=? ORDER BY f.id""",(digest,embedding,*box))
    denied = {r[0] for r in db.execute("""SELECT DISTINCT d.person_id FROM face_dismissals d
        JOIN faces f ON f.id=d.face_id WHERE f.embedding=?""",(embedding,))}
    groups = {}
    unnamed = None
    for person_id,name,origin in peers:
        if person_id in denied or person_id in used_people:
            continue
        if name:
            priority = {"confirmed":3,"group":2,"legacy":1,None:0}[origin]
            groups[person_id] = max(priority,groups.get(person_id,0))
        elif unnamed is None:
            unnamed = person_id
    if groups:
        best = max(groups.values())
        choices = [pid for pid,level in groups.items() if level==best]
        if len(choices)==1:
            return choices[0], denied
    return unnamed, denied


class NamedProfiles:
    def __init__(self, db):
        rows = db.execute("""SELECT f.person_id, f.embedding, min(f.photo_id), max(f.photo_id)
            FROM face_examples e JOIN faces f ON f.id=e.face_id JOIN people p ON p.id=f.person_id
            JOIN photos ph ON ph.id=f.photo_id
            WHERE p.name<>'' AND ph.available=1 GROUP BY f.person_id,f.embedding ORDER BY f.person_id""")
        ids, offsets, vectors, sole_photo = [], [], [], []
        for person_id, embedding, first_photo, last_photo in rows:
            if not ids or ids[-1]!=person_id:
                ids.append(person_id)
                offsets.append(len(vectors))
            vectors.append(np.frombuffer(embedding,dtype="<f4"))
            sole_photo.append(first_photo if first_photo==last_photo else 0)
        self.ids = ids
        self.offsets = offsets
        self.vectors = np.asarray(vectors,dtype=np.float32)
        self.sole_photo = np.asarray(sole_photo)

    def import_scores(self, vector, photo_id):
        if not self.ids:
            return np.empty(0,dtype=np.float32)
        similarity = np.einsum("ij,j->i",self.vectors,vector)
        similarity[self.sole_photo==photo_id] = -1
        return np.maximum.reduceat(similarity,self.offsets)

    def reference_sets(self, person_id):
        if person_id not in self.ids:
            return self.vectors[:0], self.vectors
        index = self.ids.index(person_id)
        first = self.offsets[index]
        last = self.offsets[index+1] if index+1<len(self.ids) else len(self.vectors)
        return self.vectors[first:last], np.concatenate((self.vectors[:first],self.vectors[last:]))


def unnamed_representatives(db, photo_id):
    # Unnamed groups have no owner-selected references. Retain the two-sample
    # clustering behaviour until the owner names or merges the group.
    rows = db.execute("""
        SELECT p.id,
            (SELECT embedding FROM faces WHERE person_id=p.id AND photo_id<>? AND length(embedding)>0 ORDER BY id ASC LIMIT 1),
            (SELECT embedding FROM faces WHERE person_id=p.id AND photo_id<>? AND length(embedding)>0 ORDER BY id DESC LIMIT 1)
        FROM people p WHERE p.name=''
    """, (photo_id, photo_id))
    ids, vectors = [], []
    for person_id, first, last in rows:
        if first is not None:
            ids.append(person_id)
            vectors.append((np.frombuffer(first,dtype="<f4"),np.frombuffer(last,dtype="<f4")))
    return ids, np.asarray(vectors)


def match_import(db, vector, named, unnamed, used_people, photo_id):
    unknown_ids, unknown_vectors = unnamed
    ids = named.ids + unknown_ids
    if not ids:
        return None
    scores = named.import_scores(vector,photo_id)
    if unknown_ids:
        scores = np.concatenate((scores,(unknown_vectors @ vector).max(axis=1)))
    best = int(np.argmax(scores))
    person_id = ids[best]
    score = scores[best]
    if person_id in used_people or score < MIN_SIMILARITY:
        return None
    scores[best] = -1
    if score-scores.max() < MIN_LEAD:
        return None
    if best<len(named.ids) and db.execute("""SELECT 1 FROM face_dismissals d JOIN faces f ON f.id=d.face_id
            WHERE d.person_id=? AND f.embedding=? LIMIT 1""", (person_id,vector.tobytes())).fetchone():
        return None
    return person_id


def _require_named(db, person_id):
    if not db.execute("SELECT 1 FROM people WHERE id=? AND name<>''",(person_id,)).fetchone():
        raise ValueError("Choose an existing named person.")


def _rank(db, person_id, face_id=None, *, include_embedding=False):
    _require_named(db,person_id)
    examples, rivals = NamedProfiles(db).reference_sets(person_id)
    if not len(examples):
        return [], 0
    dismissed = {row[0] for row in db.execute("""SELECT f.embedding FROM face_dismissals d
        JOIN faces f ON f.id=d.face_id WHERE d.person_id=?""",(person_id,))}
    sql = """SELECT f.id,f.photo_id,f.person_id,ph.name,ph.captured,f.embedding
        FROM faces f JOIN photos ph ON ph.id=f.photo_id JOIN people p ON p.id=f.person_id
        WHERE p.name='' AND ph.available=1 AND length(f.embedding)>0
        AND NOT EXISTS(SELECT 1 FROM hidden_people h WHERE h.person_id=p.id) AND NOT EXISTS(
            SELECT 1 FROM faces sibling WHERE sibling.photo_id=f.photo_id AND sibling.person_id=?)"""
    params = (person_id,)
    if face_id is not None:
        sql += " AND f.id=?"
        params = (person_id,face_id)
    cursor = db.execute(sql,params)
    ranked = []
    while rows := cursor.fetchmany(128):
        rows = [row for row in rows if row[5] not in dismissed]
        if not rows:
            continue
        batch = np.asarray([np.frombuffer(row[5],dtype="<f4") for row in rows])
        scores = (batch @ examples.T).max(axis=1)
        eligible = np.flatnonzero(scores>=REVIEW_SIMILARITY)
        if len(eligible) and len(rivals):
            competing = (batch[eligible] @ rivals.T).max(axis=1)
            # A close call may be offered for review, but never automatically
            # reassigned. Suppress a suggestion if a rival is plainly stronger.
            eligible = eligible[scores[eligible]+MIN_LEAD>=competing]
        width = 6 if include_embedding else 5
        ranked.extend((float(scores[i]),rows[i][:width]) for i in eligible)
    ranked.sort(key=lambda item:(-item[0],item[1][0]))
    return ranked, len(examples)


def find_suggestions(db, person_id, limit=16, *, new_first=False, retain_face_ids=()):
    if type(person_id) is not int or not 0 < person_id <= 2**63 - 1:
        raise ValueError("Choose an existing named person.")
    if type(limit) is not int or limit<1:
        raise ValueError("Choose a positive number of suggestions.")
    if type(new_first) is not bool:
        raise ValueError("Choose a valid suggestion order.")
    if (not isinstance(retain_face_ids, (list, tuple)) or len(retain_face_ids) > MAX_SUGGESTIONS or
            any(type(face_id) is not int or not 0 < face_id <= 2**63 - 1 for face_id in retain_face_ids)):
        raise ValueError("Choose the suggested faces shown on this page.")
    ranked, count = _rank(db,person_id)
    if new_first:
        retained = {face: index for index, face in enumerate(dict.fromkeys(retain_face_ids))}
        seen = {row[0] for row in db.execute("SELECT face_id FROM face_suggestion_seen WHERE person_id=?",
                                             (person_id,))}
        # The stable sort preserves similarity order within the unseen and seen groups.
        ranked.sort(key=lambda item: retained.get(item[1][0], len(retained) + (item[1][0] in seen)))
    items = [dict(faceId=face,photoId=photo,sourcePersonId=source,name=name,captured=captured)
             for _,(face,photo,source,name,captured) in ranked[:min(limit,MAX_SUGGESTIONS)]]
    return {"items":items,"total":len(ranked),"exampleCount":count}


def confirm_faces(db, person_id, assignments):
    """Apply validated (face, source group) pairs together in the caller's transaction."""
    if not assignments:
        return
    batch = people_review.record_acceptance(db, person_id, assignments)
    db.executemany("UPDATE faces SET person_id=? WHERE id=?",
                   ((person_id, face_id) for face_id, _ in assignments))
    db.executemany("INSERT OR REPLACE INTO face_examples VALUES(?,'confirmed')",
                   ((face_id,) for face_id, _ in assignments))
    sources = {source for _, source in assignments}
    db.executemany("DELETE FROM people WHERE id=? AND name='' AND NOT EXISTS "
                   "(SELECT 1 FROM faces WHERE person_id=?)", ((source, source) for source in sources))
    db.execute("UPDATE accepted_faces SET state='active' WHERE batch_id=?",(batch,))


def review_suggestion(db, person_id, face_id, source_person_id, decision):
    if decision not in ("confirm","dismiss"):
        raise ValueError("Choose Confirm or Dismiss.")
    _require_named(db,person_id)
    row = db.execute("""SELECT f.person_id,e.origin FROM faces f
        LEFT JOIN face_examples e ON e.face_id=f.id WHERE f.id=?""",(face_id,)).fetchone()
    if decision=="confirm" and row and row[0]==person_id and row[1]=="confirmed":
        return {"ok":True}
    if decision=="dismiss" and db.execute("SELECT 1 FROM face_dismissals WHERE person_id=? AND face_id=?",
                                         (person_id,face_id)).fetchone():
        return {"ok":True}
    if not row or row[0]!=source_person_id or not _rank(db,person_id,face_id)[0]:
        raise ValueError("This suggestion has changed. Review the current suggestions.")
    if decision=="dismiss":
        db.execute("INSERT INTO face_dismissals VALUES(?,?)",(person_id,face_id))
    else:
        confirm_faces(db, person_id, [(face_id, source_person_id)])
    return {"ok":True}
