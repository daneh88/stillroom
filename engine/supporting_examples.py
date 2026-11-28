"""Independent confirmed photos supporting an individual face review."""

import numpy as np


MIN_SCORES = (0.50, 0.48, 0.46)
MIN_LEAD = 0.045
NEAR_FACE = 0.88
NEAR_PHOTO_BITS = 8


def _fingerprint(value):
    return int(value, 16) if value else None


def _similar_photo(left, right):
    return left is not None and right is not None and (left ^ right).bit_count() <= NEAR_PHOTO_BITS


class SupportingExamples:
    def __init__(self, db, current_scan):
        self.db = db
        self.current_scan = current_scan
        self.profiles = {}

    def _load(self, person):
        rows = self.db.execute(
            f"""SELECT f.id,f.photo_id,ph.hash,ph.phash,f.embedding
            FROM unignored_faces f JOIN face_examples e ON e.face_id=f.id JOIN photos ph ON ph.id=f.photo_id
            WHERE f.person_id=? AND e.origin='confirmed' AND ph.available=1 AND length(f.embedding)>0
            AND {self.current_scan} ORDER BY f.id""",
            (person,),
        )
        photos, vectors = [], []
        for face, photo, digest, phash, embedding in rows:
            photos.append((face, photo, digest, _fingerprint(phash)))
            vectors.append(np.frombuffer(embedding, dtype="<f4"))
        return photos, np.asarray(vectors, dtype=np.float32)

    def find(self, person, query, digest, phash, rival):
        if person not in self.profiles:
            self.profiles[person] = self._load(person)
        photos, vectors = self.profiles[person]
        if len(photos) < len(MIN_SCORES):
            return ()
        query_phash = _fingerprint(phash)
        scores = np.einsum("ij,j->i", vectors, query)
        indices = np.flatnonzero((scores >= MIN_SCORES[-1]) & (scores < NEAR_FACE))
        ordered = indices[np.argsort(-scores[indices], kind="stable")]
        selected = []
        for i in ordered:
            score = float(scores[i])
            if score < MIN_SCORES[len(selected)] or (not selected and score - rival < MIN_LEAD):
                break
            _, _, ref_digest, ref_phash = photos[i]
            if ref_digest == digest or _similar_photo(query_phash, ref_phash):
                continue
            if any(
                photos[j][2] == ref_digest
                or _similar_photo(photos[j][3], ref_phash)
                or vectors[i] @ vectors[j] >= NEAR_FACE
                for j in selected
            ):
                continue
            selected.append(i)
            if len(selected) == len(MIN_SCORES):
                return tuple((photos[j][0], photos[j][1]) for j in selected)
        return ()
