from dataclasses import dataclass

from cast.sessions import load_session
from choreography.issues import load_issue
from storage import ConflictError, read_row, require_id, require_text


@dataclass(frozen=True)
class RoomAssignment:
    lead_id: int
    session_id: str
    room_id: str
    issue_id: int
    performer_id: str


def bind_issue(db, session_id, room_id, issue_id, performer_id):
    require_text(room_id, 'room_id')
    require_text(performer_id, 'performer_id')
    session = load_session(db, session_id)
    issue = load_issue(db, issue_id)
    if issue.session_id != session.session_id:
        raise ConflictError('issue belongs to a different session')
    if performer_id not in session.members or performer_id not in issue.positions:
        raise ConflictError('performer is not on this issue')
    cursor = db.execute(
        'INSERT INTO room_assignments(session_id, room_id, issue_id, performer_id) VALUES (?, ?, ?, ?)',
        (session_id, room_id, issue_id, performer_id),
    )
    return RoomAssignment(cursor.lastrowid, session_id, room_id, issue_id, performer_id)


def load_assignment(db, lead_id):
    row = read_row(
        db, 'SELECT * FROM room_assignments WHERE lead_id = ?',
        (require_id(lead_id, 'lead_id'),), 'lead view not found',
    )
    return RoomAssignment(**row)
