"""Session snapshots of the suggestions the owner chose to confirm together."""

from collections import Counter
from dataclasses import dataclass
from hashlib import blake2s
from secrets import token_urlsafe
from time import monotonic

import face_matching


def _eligible_faces(db, person_id):
    ranked, _ = face_matching._rank(db, person_id)
    per_photo = Counter(match.row[1] for match in ranked)
    # An individual review can choose a face in a group shot. Bulk approval
    # leaves every plausible face in that shot available for individual review.
    unique = set()
    conflicts = 0
    for match in ranked:
        if not match.strong:
            continue
        face, photo, source, _, _, embedding, _ = match.row
        if per_photo[photo] == 1:
            signature = blake2s(embedding, digest_size=16).digest()
            unique.add((face, photo, source, signature))
        else:
            conflicts += 1
    return unique, conflicts


@dataclass
class _Batch:
    person_id: int
    expires: float
    faces: set
    receipt: dict | None = None


class MatchBatches:
    """One instance per catalogue. The caller serialises access with files_lock."""

    MAX_BATCHES = 16
    LIFETIME = 3600

    def __init__(self):
        self.batches = {}

    def preview(self, db, person_id):
        """Read one consistent ranking in the caller's read transaction."""
        eligible, conflicts = _eligible_faces(db, person_id)
        now = monotonic()
        self.batches = {
            token: batch for token, batch in self.batches.items() if batch.expires > now
        }
        if len(self.batches) >= self.MAX_BATCHES:
            del self.batches[next(iter(self.batches))]
        token = token_urlsafe(24)
        self.batches[token] = _Batch(person_id, now + self.LIFETIME, eligible)
        return {"token": token, "id": person_id, "count": len(eligible), "conflicts": conflicts}

    def accept(self, db, person_id, token):
        """Recheck the complete ranking in the caller's BEGIN IMMEDIATE transaction."""
        batch = self.batches.get(token) if isinstance(token, str) else None
        if batch is None or batch.person_id != person_id or batch.expires <= monotonic():
            raise ValueError("This match preview has expired. Review the current suggestions.")
        if batch.receipt is not None:
            return batch.receipt.copy()

        with db:
            current = set()
            if (
                batch.faces
                and db.execute(
                    "SELECT 1 FROM people WHERE id=? AND name<>''", (person_id,)
                ).fetchone()
            ):
                current, _ = _eligible_faces(db, person_id)
            assignments = [
                (face, source) for face, _, source, _ in batch.faces.intersection(current)
            ]
            face_matching.confirm_faces(db, person_id, assignments)
            receipt = {"accepted": len(assignments), "skipped": len(batch.faces) - len(assignments)}
        # Publish only after COMMIT succeeds. A retry can never reapply a saved
        # receipt or overwrite an owner's subsequent correction.
        batch.receipt = receipt
        batch.faces.clear()
        return receipt.copy()
