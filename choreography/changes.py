import json
from dataclasses import dataclass

from choreography.issues import load_base_issue
from floor.coordinates import Point, is_integer_pair
from storage import ConflictError, dump_json, read_row, require_id, require_text


@dataclass(frozen=True)
class ChoreographyAction:
    action_id: int
    session_id: str
    revision: int
    kind: str
    value: int | Point | None
    target_id: int | None


def load_effective_revision(db, session_id):
    row = db.execute(
        'SELECT COALESCE(MAX(revision), 0) AS revision FROM choreography_changes WHERE session_id = ?',
        (require_text(session_id, 'session_id'),),
    ).fetchone()
    return row['revision']


def _append(db, session_id, kind, value, target_id=None):
    revision = load_effective_revision(db, session_id) + 1
    payload = None if value is None else dump_json(value)
    cursor = db.execute(
        'INSERT INTO choreography_changes(session_id, revision, kind, value, target_id) VALUES (?, ?, ?, ?, ?)',
        (session_id, revision, kind, payload, target_id),
    )
    return ChoreographyAction(cursor.lastrowid, session_id, revision, kind, value, target_id)


def record_action(db, session_id, kind, value):
    load_base_issue(db, session_id)
    if kind == 'turn':
        if type(value) is not int or value not in (-1, 1):
            raise ValueError('a turn is one quarter-turn in either direction')
    elif kind == 'translate':
        if not is_integer_pair(value):
            raise ValueError('translation needs two integer stage components')
        value = tuple(value)
    else:
        raise ValueError('action kind must be turn or translate')
    return _append(db, session_id, kind, value)


def withdraw_turn(db, session_id, action_id):
    load_base_issue(db, session_id)
    read_row(
        db, "SELECT action_id FROM choreography_changes WHERE session_id = ? AND action_id = ? AND kind = 'turn'",
        (session_id, require_id(action_id, 'action_id')), 'turn not found in this session',
    )
    if db.execute('SELECT 1 FROM choreography_changes WHERE target_id = ?', (action_id,)).fetchone():
        raise ConflictError('turn already withdrawn')
    return _append(db, session_id, 'withdraw', None, action_id)


def load_active_actions(db, session_id):
    rows = db.execute(
        "SELECT a.* FROM choreography_changes a WHERE a.session_id = ? AND a.kind != 'withdraw' "
        'AND NOT EXISTS (SELECT 1 FROM choreography_changes w WHERE w.target_id = a.action_id) '
        'ORDER BY a.revision',
        (require_text(session_id, 'session_id'),),
    )
    actions = []
    for row in rows:
        value = json.loads(row['value'])
        if row['kind'] == 'translate':
            value = tuple(value)
        actions.append(ChoreographyAction(row['action_id'], session_id, row['revision'], row['kind'], value, None))
    return tuple(actions)
