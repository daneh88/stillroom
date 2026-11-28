"""The catalogue's schema version, kept in SQLite's user_version header field.

Stillroom adds tables with CREATE TABLE IF NOT EXISTS, so an older Stillroom
can still open a catalogue that only gained tables. Bump VERSION only when a
change would make an older Stillroom misread the catalogue (a renamed or
repurposed column, a changed value format). Older builds then refuse to open
it instead of damaging it. Version 1 is the Stillroom 1.7 schema; catalogues
from earlier releases read as 0 and are upgraded on open.
"""

VERSION = 1


def read(db):
    return db.execute("PRAGMA user_version").fetchone()[0]


def require_supported(db, message):
    """Raise before any write when the catalogue comes from a newer Stillroom."""
    found = read(db)
    if found > VERSION:
        raise ValueError(message)
    return found


def stamp(db):
    if read(db) < VERSION:
        db.execute(f"PRAGMA user_version={int(VERSION)}")
