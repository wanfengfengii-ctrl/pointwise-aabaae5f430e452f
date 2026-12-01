from dataclasses import dataclass

from cast.formations import load_formation_members, register_formation, validate_members
from cast.venues import load_venue
from storage import ConflictError, read_row, require_text


@dataclass(frozen=True)
class Session:
    session_id: str
    venue_id: str
    formation_id: str
    members: tuple[str, ...]


def register_session(db, session_id, venue_id, formation_id, members):
    require_text(session_id, 'session_id')
    roster = validate_members(members)
    try:
        load_venue(db, venue_id)
    except KeyError as error:
        raise ConflictError('session venue is unregistered') from error
    if db.execute('SELECT 1 FROM sessions WHERE session_id = ?', (session_id,)).fetchone():
        raise ConflictError('session already registered')
    try:
        existing_roster = load_formation_members(db, formation_id)
    except KeyError:
        existing_roster = register_formation(db, formation_id, roster).members
    if roster != existing_roster:
        raise ConflictError('formation membership and order are fixed')
    db.execute(
        'INSERT INTO sessions(session_id, venue_id, formation_id) VALUES (?, ?, ?)',
        (session_id, venue_id, formation_id),
    )
    return Session(session_id, venue_id, formation_id, roster)


def load_session(db, session_id):
    row = read_row(
        db, 'SELECT session_id, venue_id, formation_id FROM sessions WHERE session_id = ?',
        (require_text(session_id, 'session_id'),), 'session not found',
    )
    return Session(**row, members=load_formation_members(db, row['formation_id']))
