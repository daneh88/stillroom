"""Saved reference faces, import matching and local suggestions for a named person."""

from secrets import token_urlsafe
from typing import NamedTuple

import numpy as np
import people_review
import supporting_examples


MIN_SIMILARITY = 0.52
MIN_LEAD = 0.035
REVIEW_SIMILARITY = 0.38
MAX_SUGGESTIONS = 100
# While a changed file awaits analysis, its previous face crop and vector belong
# to different bytes. Legacy rows with no scan record retain their usual behaviour.
CURRENT_FACE_SCAN = (
    "NOT EXISTS(SELECT 1 FROM face_scans s WHERE s.photo_id=ph.id AND s.content_hash<>ph.hash)"
)


def init_schema(db):
    db.execute(
        """CREATE TABLE IF NOT EXISTS ignored_faces(
        face_id INTEGER PRIMARY KEY REFERENCES faces(id) ON DELETE CASCADE)"""
    )
    db.execute(
        """CREATE VIEW IF NOT EXISTS unignored_faces AS
        SELECT * FROM faces WHERE id NOT IN (SELECT face_id FROM ignored_faces)"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS face_examples(
        face_id INTEGER PRIMARY KEY REFERENCES faces(id) ON DELETE CASCADE,
        origin TEXT NOT NULL CHECK(origin IN ('legacy','group','confirmed')))"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS face_dismissals(
        person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
        face_id INTEGER NOT NULL REFERENCES faces(id) ON DELETE CASCADE,
        PRIMARY KEY(person_id,face_id)) WITHOUT ROWID"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS dismissals_face ON face_dismissals(face_id)")
    db.execute(
        """CREATE TABLE IF NOT EXISTS photo_match_dismissals(
        content_hash TEXT NOT NULL, person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
        undo_token TEXT NOT NULL, PRIMARY KEY(content_hash,person_id)) WITHOUT ROWID"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS face_profile_state(
        id INTEGER PRIMARY KEY CHECK(id=1), revision BLOB NOT NULL)"""
    )
    # The revision is transactional, including if an update subsequently rolls
    # back. Ordinary automatic assignments never invalidate the named profiles.
    has_reference = (
        "EXISTS(SELECT 1 FROM faces f JOIN face_examples e ON e.face_id=f.id WHERE f.photo_id={})"
    )
    for trigger, change in (
        ("example_insert", "AFTER INSERT ON face_examples"),
        ("example_delete", "AFTER DELETE ON face_examples"),
        (
            "example_update",
            "AFTER UPDATE OF person_id,embedding ON faces WHEN "
            "EXISTS(SELECT 1 FROM face_examples WHERE face_id=NEW.id)",
        ),
        ("example_name", "AFTER UPDATE OF name ON people WHEN (OLD.name='')<>(NEW.name='')"),
        (
            "example_available",
            "AFTER UPDATE OF available ON photos WHEN OLD.available<>NEW.available AND "
            + has_reference.format("NEW.id"),
        ),
        (
            "example_file_hash",
            "AFTER UPDATE OF hash ON photos WHEN OLD.hash<>NEW.hash AND "
            + has_reference.format("NEW.id"),
        ),
        (
            "example_scan_hash",
            "AFTER UPDATE OF content_hash ON face_scans WHEN OLD.content_hash<>NEW.content_hash AND "
            + has_reference.format("NEW.photo_id"),
        ),
        (
            "example_scan_added",
            "AFTER INSERT ON face_scans WHEN " + has_reference.format("NEW.photo_id"),
        ),
        (
            "example_scan_removed",
            "AFTER DELETE ON face_scans WHEN " + has_reference.format("OLD.photo_id"),
        ),
    ):
        db.execute(
            f"CREATE TRIGGER IF NOT EXISTS {trigger} {change} BEGIN "
            "UPDATE face_profile_state SET revision=randomblob(16) WHERE id=1; END"
        )
    installed = db.execute(
        "INSERT OR IGNORE INTO face_profile_state VALUES(1,randomblob(16))"
    ).rowcount
    if installed:
        # Older releases stored the named group, but no individual approvals.
        db.execute(
            """INSERT INTO face_examples(face_id,origin)
            SELECT f.id,'legacy' FROM unignored_faces f JOIN people p ON p.id=f.person_id WHERE p.name<>'' """
        )


def mark_group(db, person_id):
    db.execute(
        "INSERT OR IGNORE INTO face_examples SELECT id,'group' FROM unignored_faces WHERE person_id=? AND length(embedding)>0",
        (person_id,),
    )


def people_excluded_from_photo(db, digest):
    return {
        r[0]
        for r in db.execute(
            "SELECT person_id FROM photo_match_dismissals WHERE content_hash=?", (digest,)
        )
    }


def copy_assignment(db, digest, face, used_people):
    # A later copy might have been manually corrected since the first copy
    # was scanned. Compare the same measured face at the same location only.
    _, _, embedding, *box = face
    peers = db.execute(
        """SELECT f.person_id,p.name,e.origin FROM face_scans s
        JOIN unignored_faces f ON f.photo_id=s.photo_id JOIN people p ON p.id=f.person_id
        LEFT JOIN face_examples e ON e.face_id=f.id WHERE s.content_hash=? AND f.embedding=?
        AND f.x=? AND f.y=? AND f.w=? AND f.h=? ORDER BY f.id""",
        (digest, embedding, *box),
    )
    denied = {
        r[0]
        for r in db.execute(
            """SELECT DISTINCT d.person_id FROM face_dismissals d
        JOIN faces f ON f.id=d.face_id WHERE f.embedding=?""",
            (embedding,),
        )
    }
    groups = {}
    unnamed = None
    for person_id, name, origin in peers:
        if person_id in denied or person_id in used_people:
            continue
        if name:
            priority = {"confirmed": 3, "group": 2, "legacy": 1, None: 0}[origin]
            groups[person_id] = max(priority, groups.get(person_id, 0))
        elif unnamed is None:
            unnamed = person_id
    if groups:
        best = max(groups.values())
        choices = [pid for pid, level in groups.items() if level == best]
        if len(choices) == 1:
            return choices[0], denied
    return unnamed, denied


class NamedProfiles:
    def __init__(self, db):
        rows = db.execute(
            f"""SELECT f.person_id, f.embedding, min(f.photo_id), max(f.photo_id)
            FROM face_examples e JOIN unignored_faces f ON f.id=e.face_id JOIN people p ON p.id=f.person_id
            JOIN photos ph ON ph.id=f.photo_id
            WHERE p.name<>'' AND ph.available=1 AND length(f.embedding)>0 AND {CURRENT_FACE_SCAN}
            GROUP BY f.person_id,f.embedding ORDER BY f.person_id"""
        )
        ids, offsets, vectors, sole_photo = [], [], [], []
        for person_id, embedding, first_photo, last_photo in rows:
            if not ids or ids[-1] != person_id:
                ids.append(person_id)
                offsets.append(len(vectors))
            vectors.append(np.frombuffer(embedding, dtype="<f4"))
            sole_photo.append(first_photo if first_photo == last_photo else 0)
        self.ids = ids
        self.offsets = offsets
        self.vectors = np.asarray(vectors, dtype=np.float32)
        self.sole_photo = np.asarray(sole_photo)

    def import_scores(self, vector, photo_id):
        if not self.ids:
            return np.empty(0, dtype=np.float32)
        similarity = np.einsum("ij,j->i", self.vectors, vector)
        similarity[self.sole_photo == photo_id] = -1
        return np.maximum.reduceat(similarity, self.offsets)

    def reference_count(self, index):
        end = self.offsets[index + 1] if index + 1 < len(self.ids) else len(self.vectors)
        return end - self.offsets[index]


def unnamed_representatives(db, photo_id):
    # Unnamed groups have no owner-selected references. Retain the two-sample
    # clustering behaviour until the owner names or merges the group.
    rows = db.execute(
        """
        SELECT p.id,
            (SELECT embedding FROM unignored_faces WHERE person_id=p.id AND photo_id<>? AND length(embedding)>0 ORDER BY id ASC LIMIT 1),
            (SELECT embedding FROM unignored_faces WHERE person_id=p.id AND photo_id<>? AND length(embedding)>0 ORDER BY id DESC LIMIT 1)
        FROM people p WHERE p.name=''
    """,
        (photo_id, photo_id),
    )
    ids, vectors = [], []
    for person_id, first, last in rows:
        if first is not None:
            ids.append(person_id)
            vectors.append((np.frombuffer(first, dtype="<f4"), np.frombuffer(last, dtype="<f4")))
    return ids, np.asarray(vectors)


def match_import(db, vector, named, unnamed, used_people, photo_id):
    unknown_ids, unknown_vectors = unnamed
    ids = named.ids + unknown_ids
    if not ids:
        return None
    scores = named.import_scores(vector, photo_id)
    if unknown_ids:
        scores = np.concatenate((scores, (unknown_vectors @ vector).max(axis=1)))
    best = int(np.argmax(scores))
    person_id = ids[best]
    score = scores[best]
    if person_id in used_people or score < MIN_SIMILARITY:
        return None
    scores[best] = -1
    if score - scores.max() < MIN_LEAD:
        return None
    if (
        best < len(named.ids)
        and db.execute(
            """SELECT 1 FROM face_dismissals d JOIN faces f ON f.id=d.face_id
            WHERE d.person_id=? AND f.embedding=? LIMIT 1""",
            (person_id, vector.tobytes()),
        ).fetchone()
    ):
        return None
    return person_id


def _require_named(db, person_id):
    if not db.execute("SELECT 1 FROM people WHERE id=? AND name<>''", (person_id,)).fetchone():
        raise ValueError("Choose an existing named person.")


class ReviewMatch(NamedTuple):
    person: int
    strong: bool
    score: float
    row: tuple
    supporting: tuple = ()


ELIGIBLE_UNNAMED = f""" FROM unignored_faces f JOIN photos ph ON ph.id=f.photo_id JOIN people p ON p.id=f.person_id
    WHERE p.name='' AND ph.available=1 AND length(f.embedding)>0
    AND NOT EXISTS(SELECT 1 FROM hidden_people h WHERE h.person_id=p.id) AND {CURRENT_FACE_SCAN}"""


def review_candidates(
    db, profiles, *, target=None, face_ids=None, include_weaker=False, with_support=False
):
    """Stream both tiers for a target or rescan, and just clear winners for the badge."""
    if not profiles.ids:
        return
    occupied = {
        tuple(row)
        for row in db.execute(
            """SELECT f.photo_id,f.person_id FROM unignored_faces f
        JOIN people p ON p.id=f.person_id WHERE p.name<>''"""
        )
    }
    dismissed = {
        tuple(row)
        for row in db.execute(
            """SELECT d.person_id,f.embedding FROM face_dismissals d
        JOIN faces f ON f.id=d.face_id"""
        )
    }
    dismissed_photos = {
        tuple(row)
        for row in db.execute("SELECT content_hash,person_id FROM photo_match_dismissals")
    }
    support = (
        supporting_examples.SupportingExamples(db, CURRENT_FACE_SCAN) if with_support else None
    )
    sql = "SELECT f.id,f.photo_id,f.person_id,ph.name,ph.captured,f.embedding,ph.hash"
    sql += (",ph.phash" if with_support else "") + ELIGIBLE_UNNAMED
    if face_ids is not None:
        sql += " AND f.id IN (" + ",".join("?" for _ in face_ids) + ")"
    cursor = db.execute(sql, face_ids or ())
    while rows := cursor.fetchmany(128):
        vectors = np.asarray([np.frombuffer(row[5], dtype="<f4") for row in rows])
        scores = np.maximum.reduceat(vectors @ profiles.vectors.T, profiles.offsets, axis=1)
        indices = np.arange(len(rows))
        winners = scores.argmax(axis=1)
        best = scores[indices, winners]
        scores[indices, winners] = -np.inf
        runner_up = scores.max(axis=1)
        scores[indices, winners] = best
        clear = (best >= MIN_SIMILARITY) & (best - runner_up >= MIN_LEAD)
        if target is None and not include_weaker:
            row_indices = np.flatnonzero(clear)
            person_indices = winners[row_indices]
        else:
            selected = scores if target is None else scores[:, target : target + 1]
            row_indices, person_indices = np.nonzero(
                (selected >= REVIEW_SIMILARITY) & (selected + MIN_LEAD >= best[:, None])
            )
            if target is not None:
                person_indices.fill(target)
        for i, j in zip(row_indices, person_indices):
            person = profiles.ids[j]
            row = rows[i]
            if (
                (row[1], person) not in occupied
                and (person, row[5]) not in dismissed
                and (row[6], person) not in dismissed_photos
            ):
                winner = winners[i] == j
                strong = bool(clear[i] and winner)
                examples = ()
                if (
                    support
                    and winner
                    and not strong
                    and best[i] >= supporting_examples.MIN_SCORES[0]
                    and best[i] - runner_up[i] >= supporting_examples.MIN_LEAD
                ):
                    examples = support.find(person, vectors[i], row[6], row[7], float(runner_up[i]))
                yield ReviewMatch(
                    person, strong, float(scores[i, j]), row[:7] if with_support else row, examples
                )


def contradicted_faces(db, person_id, matches):
    """Find candidates closer to an independently rejected face for this name."""
    if not matches:
        return set()
    references = db.execute(
        f"""SELECT DISTINCT f.embedding, ph.hash FROM face_dismissals d
        JOIN unignored_faces f ON f.id=d.face_id JOIN photos ph ON ph.id=f.photo_id
        WHERE d.person_id=? AND f.person_id<>d.person_id AND ph.available=1
        AND length(f.embedding)>0 AND {CURRENT_FACE_SCAN}
        AND NOT EXISTS(SELECT 1 FROM hidden_people h WHERE h.person_id=f.person_id)""",
        (person_id,),
    ).fetchall()
    if not references:
        return set()
    vectors = np.stack([np.frombuffer(embedding, dtype="<f4") for embedding, _ in references])
    by_hash = {}
    for index, (_, digest) in enumerate(references):
        by_hash.setdefault(digest, []).append(index)
    contradicted = set()
    for start in range(0, len(matches), 128):
        batch = matches[start : start + 128]
        candidates = np.stack([np.frombuffer(match.row[5], dtype="<f4") for match in batch])
        similarities = candidates @ vectors.T
        for match, scores in zip(batch, similarities):
            # Two faces in one original (or its byte-identical copies) do not
            # provide independent evidence about the person in that picture.
            if same_source := by_hash.get(match.row[6]):
                scores[same_source] = -np.inf
            best_negative = scores.max()
            if best_negative >= MIN_SIMILARITY and best_negative - match.score >= MIN_LEAD:
                contradicted.add(match.row[0])
    return contradicted


def _rank(db, person_id, face_id=None, *, with_support=False):
    _require_named(db, person_id)
    profiles = NamedProfiles(db)
    if person_id not in profiles.ids:
        return [], 0
    index = profiles.ids.index(person_id)
    ids = None if face_id is None else [face_id]
    ranked = sorted(
        review_candidates(db, profiles, target=index, face_ids=ids, with_support=with_support),
        key=lambda m: (-m.score, m.row[0]),
    )
    return ranked, profiles.reference_count(index)


def find_suggestions(
    db, person_id, limit=16, *, strength="strong", new_first=False, retain_face_ids=(), offset=0
):
    if type(person_id) is not int or not 0 < person_id <= 2**63 - 1:
        raise ValueError("Choose an existing named person.")
    if type(limit) is not int or limit < 1:
        raise ValueError("Choose a positive number of suggestions.")
    if type(offset) is not int or offset < 0:
        raise ValueError("Choose a valid suggestion page.")
    if strength not in ("strong", "weaker", "supported"):
        raise ValueError("Choose strong, supported or weaker matches.")
    if type(new_first) is not bool:
        raise ValueError("Choose a valid suggestion order.")
    if (
        not isinstance(retain_face_ids, (list, tuple))
        or len(retain_face_ids) > MAX_SUGGESTIONS
        or any(
            type(face_id) is not int or not 0 < face_id <= 2**63 - 1 for face_id in retain_face_ids
        )
    ):
        raise ValueError("Choose the suggested faces shown on this page.")
    ranked, count = _rank(db, person_id, with_support=strength == "supported")
    strong_total = sum(m.strong for m in ranked)
    weaker_total = len(ranked) - strong_total
    if strength == "supported":
        page = supported_matches(db, person_id, [m for m in ranked if m.supporting])
    else:
        page = [m for m in ranked if m.strong == (strength == "strong")]
    if new_first:
        retained = {face: index for index, face in enumerate(dict.fromkeys(retain_face_ids))}
        seen = {
            row[0]
            for row in db.execute(
                "SELECT face_id FROM face_suggestion_seen WHERE person_id=?", (person_id,)
            )
        }
        page.sort(key=lambda m: retained.get(m.row[0], len(retained) + (m.row[0] in seen)))
    if strength == "weaker":
        contradicted = contradicted_faces(db, person_id, page)
        page.sort(key=lambda m: m.row[0] in contradicted)
    items = []
    for match in page[offset : offset + min(limit, MAX_SUGGESTIONS)]:
        face, photo, source, name, captured, _, digest = match.row
        items.append(
            dict(
                faceId=face,
                photoId=photo,
                sourcePersonId=source,
                name=name,
                captured=captured,
                strength=strength,
                photoHash=digest,
            )
        )
        if match.supporting:
            items[-1]["supportingExamples"] = [
                dict(faceId=f, photoId=p) for f, p in match.supporting
            ]
    result = {
        "items": items,
        "total": len(page),
        "exampleCount": count,
        "strongTotal": strong_total,
        "weakerTotal": weaker_total,
    }
    if strength == "supported":
        result["supportedTotal"] = len(page)
    return result


def supported_matches(db, person_id, matches):
    contradicted = contradicted_faces(db, person_id, matches)
    return [m for m in matches if m.row[0] not in contradicted]


def confirm_faces(db, person_id, assignments):
    """Apply validated (face, source group) pairs together in the caller's transaction."""
    if not assignments:
        return
    batch = people_review.record_acceptance(db, person_id, assignments)
    db.executemany(
        "UPDATE faces SET person_id=? WHERE id=?",
        ((person_id, face_id) for face_id, _ in assignments),
    )
    db.executemany(
        "INSERT OR REPLACE INTO face_examples VALUES(?,'confirmed')",
        ((face_id,) for face_id, _ in assignments),
    )
    sources = {source for _, source in assignments}
    db.executemany(
        "DELETE FROM people WHERE id=? AND name='' AND NOT EXISTS "
        "(SELECT 1 FROM faces WHERE person_id=?)",
        ((source, source) for source in sources),
    )
    db.execute("UPDATE accepted_faces SET state='active' WHERE batch_id=?", (batch,))


def _review_photo(db, person_id, face_id, source_person_id, decision, digest, undo_token):
    if not isinstance(digest, str) or not digest:
        raise ValueError("Review the current photo before saving this decision.")
    key = (digest, person_id)
    existing = db.execute(
        "SELECT undo_token FROM photo_match_dismissals WHERE content_hash=? AND person_id=?", key
    ).fetchone()
    if decision == "undo_dismiss_photo":
        if (
            not isinstance(undo_token, str)
            or not undo_token
            or (existing and existing[0] != undo_token)
        ):
            raise ValueError("This photo decision has changed.")
        # Address the original content even if the file has since moved, changed or
        # disappeared. A newer decision for the same content has its own token.
        db.execute(
            "DELETE FROM photo_match_dismissals WHERE content_hash=? AND person_id=? AND undo_token=?",
            (*key, undo_token),
        )
        return {"ok": True}

    current = db.execute(
        f"""SELECT 1 FROM unignored_faces f JOIN photos ph ON ph.id=f.photo_id
        JOIN people p ON p.id=f.person_id WHERE f.id=? AND p.id=? AND p.name=''
        AND ph.available=1 AND ph.hash=? AND {CURRENT_FACE_SCAN}""",
        (face_id, source_person_id, digest),
    ).fetchone()
    if not current or (not existing and not _rank(db, person_id, face_id)[0]):
        raise ValueError("This suggestion has changed. Review the current suggestions.")
    if existing:
        return {"ok": True, "undoToken": existing[0]}
    token = token_urlsafe(24)
    db.execute("INSERT INTO photo_match_dismissals VALUES(?,?,?)", (*key, token))
    return {"ok": True, "undoToken": token}


def review_suggestion(
    db, person_id, face_id, source_person_id, decision, *, photo_hash=None, undo_token=None
):
    if decision not in (
        "confirm",
        "dismiss",
        "ignore",
        "unignore",
        "dismiss_photo",
        "undo_dismiss_photo",
    ):
        raise ValueError("Choose a valid face review action.")
    if any(
        type(value) is not int or not 0 < value <= 2**63 - 1
        for value in (person_id, face_id, source_person_id)
    ):
        raise ValueError("Choose an existing face suggestion.")
    _require_named(db, person_id)
    if decision in ("dismiss_photo", "undo_dismiss_photo"):
        return _review_photo(
            db, person_id, face_id, source_person_id, decision, photo_hash, undo_token
        )
    row = db.execute(
        """SELECT f.person_id,e.origin,p.name FROM faces f JOIN people p ON p.id=f.person_id
        LEFT JOIN face_examples e ON e.face_id=f.id WHERE f.id=?""",
        (face_id,),
    ).fetchone()
    if decision == "confirm" and row and row[0] == person_id and row[1] == "confirmed":
        return {"ok": True}
    if (
        decision == "dismiss"
        and db.execute(
            "SELECT 1 FROM face_dismissals WHERE person_id=? AND face_id=?", (person_id, face_id)
        ).fetchone()
    ):
        return {"ok": True}
    if decision in ("ignore", "unignore") and row and row[0] == source_person_id and not row[2]:
        if decision == "unignore":
            db.execute("DELETE FROM ignored_faces WHERE face_id=?", (face_id,))
            return {"ok": True}
        if db.execute("SELECT 1 FROM ignored_faces WHERE face_id=?", (face_id,)).fetchone():
            return {"ok": True}
    if (
        not row
        or row[0] != source_person_id
        or decision == "unignore"
        or not _rank(db, person_id, face_id)[0]
    ):
        raise ValueError("This suggestion has changed. Review the current suggestions.")
    if decision == "ignore":
        db.execute("INSERT INTO ignored_faces VALUES(?)", (face_id,))
    elif decision == "dismiss":
        db.execute("INSERT INTO face_dismissals VALUES(?,?)", (person_id, face_id))
    else:
        confirm_faces(db, person_id, [(face_id, source_person_id)])
    return {"ok": True}
