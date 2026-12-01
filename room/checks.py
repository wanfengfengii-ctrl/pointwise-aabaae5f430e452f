"""Room-side floor checks: real steps, read windows, submission and closing."""
import json
from dataclasses import dataclass

from floor.coordinates import is_integer_pair
from room.views import read_lead_view
from storage import ConflictError, Pending, dump_json, read_row, require_text

POLICY = 'wait'

OPEN = 'open'
SUBMITTED = 'submitted'
CANCELLED = 'cancelled'

RECORD_FIELDS = (
    'check_id', 'session_id', 'lead_id', 'issue_id', 'room_id', 'performer_id', 'request_id', 'kind', 'seq',
)


@dataclass(frozen=True)
class FloorCheck:
    check_id: str
    session_id: str
    lead_id: int
    issue_id: int
    room_id: str
    performer_id: str


@dataclass(frozen=True)
class RoomRead:
    read_id: str
    state: str
    point: tuple[int, int] | None
    step_seq: int | None


def register_check(db, check_id, session_id, lead_id):
    require_text(check_id, 'check_id')
    require_text(session_id, 'session_id')
    view = read_lead_view(db, lead_id)
    if view.session_id != session_id:
        raise ConflictError('lead view belongs to a different session')
    row = db.execute('SELECT * FROM floor_checks WHERE check_id = ?', (check_id,)).fetchone()
    if row is not None:
        if (row['session_id'], row['lead_id']) != (session_id, view.lead_id):
            raise ConflictError('check_id is already bound to another lead')
        return {'check_id': check_id, 'policy': POLICY}
    if db.execute('SELECT 1 FROM floor_checks WHERE session_id = ?', (session_id,)).fetchone():
        raise ConflictError('session already has a floor check')
    db.execute(
        'INSERT INTO floor_checks(check_id, session_id, lead_id, issue_id, room_id, performer_id) '
        'VALUES (?, ?, ?, ?, ?, ?)',
        (check_id, session_id, view.lead_id, view.issue_id, view.room_id, view.performer_id),
    )
    return {'check_id': check_id, 'policy': POLICY}


def load_check(db, check_id):
    row = read_row(
        db, 'SELECT * FROM floor_checks WHERE check_id = ?',
        (require_text(check_id, 'check_id'),), 'floor check not found',
    )
    return FloorCheck(**row)


def read_room_reads(db, check_id):
    rows = db.execute(
        'SELECT read_id, state, point, step_seq FROM check_reads WHERE check_id = ? ORDER BY rowid', (check_id,),
    )
    return {
        row['read_id']: RoomRead(
            row['read_id'], row['state'], None if row['point'] is None else tuple(json.loads(row['point'])),
            row['step_seq'],
        )
        for row in rows
    }


def load_steps(db, check_id):
    rows = db.execute(
        'SELECT seq, request_id, delta FROM check_steps WHERE check_id = ? ORDER BY seq', (check_id,),
    )
    return tuple((row['seq'], row['request_id'], tuple(json.loads(row['delta']))) for row in rows)


def load_close(db, check_id):
    row = db.execute('SELECT request_id, last_seq FROM check_closes WHERE check_id = ?', (check_id,)).fetchone()
    return None if row is None else (row['request_id'], row['last_seq'])


def _record(check, request_id, kind, seq, **extra):
    record = {
        'check_id': check.check_id, 'session_id': check.session_id, 'lead_id': check.lead_id,
        'issue_id': check.issue_id, 'room_id': check.room_id, 'performer_id': check.performer_id,
        'request_id': request_id, 'kind': kind, 'seq': seq,
    }
    record.update(extra)
    return record


def _replay(db, check, request_id, request):
    """Return (False, None) when unused, else (True, recorded reply) for this exact request."""
    row = db.execute(
        'SELECT original_request, record FROM check_receipts WHERE check_id = ? AND request_id = ?',
        (check.check_id, request_id),
    ).fetchone()
    if row is None:
        return False, None
    if row['original_request'] != dump_json(request):
        raise ConflictError('request_id was already used for a different room action')
    return True, None if row['record'] is None else json.loads(row['record'])


def _save(db, check, request_id, request, record):
    db.execute(
        'INSERT INTO check_receipts(check_id, request_id, original_request, record) VALUES (?, ?, ?, ?)',
        (check.check_id, request_id, dump_json(request), None if record is None else json.dumps(record)),
    )
    return record


def handle_room_request(db, check_id, request_id, kind, **fields):
    require_text(check_id, 'check_id')
    require_text(request_id, 'request_id')
    require_text(kind, 'kind')
    check = load_check(db, check_id)
    request = {'check_id': check_id, 'request_id': request_id, 'kind': kind, **fields}
    if kind == 'step':
        record = _step(db, check, request_id, request, fields.get('delta'))
    elif kind == 'open_read':
        record = _open_read(db, check, request_id, request)
    elif kind == 'submit_read':
        record = _submit_read(db, check, request_id, request, fields.get('read_id'), fields.get('point'))
    elif kind == 'cancel_read':
        record = _cancel_read(db, check, request_id, request, fields.get('read_id'))
    elif kind == 'close':
        record = _close(db, check, request_id, request)
    else:
        raise ValueError('kind must be step, open_read, submit_read, cancel_read or close')
    return {'request_id': request_id, 'record': record}


def _step(db, check, request_id, request, delta):
    if not is_integer_pair(delta):
        raise ValueError('delta needs two integers')
    found, replay = _replay(db, check, request_id, request)
    if found:
        return replay
    if load_close(db, check.check_id) is not None:
        raise ConflictError('the floor check is already closed')
    if any(read.state == OPEN for read in read_room_reads(db, check.check_id).values()):
        raise Pending({'request_id': request_id, 'record': None, 'policy': POLICY})
    seq = db.execute(
        'SELECT COALESCE(MAX(seq), 0) AS seq FROM check_steps WHERE check_id = ?', (check.check_id,),
    ).fetchone()['seq'] + 1
    db.execute(
        'INSERT INTO check_steps(check_id, seq, request_id, delta) VALUES (?, ?, ?, ?)',
        (check.check_id, seq, request_id, dump_json(tuple(delta))),
    )
    return _save(db, check, request_id, request, _record(check, request_id, 'step', seq, delta=list(delta)))


def _open_read(db, check, request_id, request):
    found, replay = _replay(db, check, request_id, request)
    if found:
        return replay
    if load_close(db, check.check_id) is not None:
        raise ConflictError('the floor check is already closed')
    reads = read_room_reads(db, check.check_id)
    if any(read.state == OPEN for read in reads.values()):
        raise ConflictError('a read is already open for this floor check')
    if any(read.state == SUBMITTED for read in reads.values()):
        raise ConflictError('this floor check already absorbed one reading')
    opened_at = db.execute(
        'SELECT COALESCE(MAX(seq), 0) AS seq FROM check_steps WHERE check_id = ?', (check.check_id,),
    ).fetchone()['seq']
    db.execute(
        'INSERT INTO check_reads(check_id, read_id, state, step_seq) VALUES (?, ?, ?, ?)',
        (check.check_id, request_id, OPEN, opened_at),
    )
    return _save(db, check, request_id, request, None)


def _submit_read(db, check, request_id, request, read_id, point):
    if not is_integer_pair(point):
        raise ValueError('point needs two stage integers')
    found, replay = _replay(db, check, request_id, request)
    if found:
        return replay
    require_text(read_id, 'read_id')
    reads = read_room_reads(db, check.check_id)
    opened = reads.get(read_id)
    if opened is None or opened.state == CANCELLED:
        raise ConflictError('read_id does not name an active read')
    if opened.state == SUBMITTED:
        raise ConflictError('this read was already submitted')
    if load_close(db, check.check_id) is not None:
        raise ConflictError('the floor check is already closed')
    absorbed = db.execute(
        'SELECT COALESCE(MAX(seq), 0) AS seq FROM check_steps WHERE check_id = ?', (check.check_id,),
    ).fetchone()['seq']
    if absorbed != opened.step_seq:
        raise ConflictError('a step happened between opening and submitting the read')
    db.execute(
        'UPDATE check_reads SET state = ?, point = ?, step_seq = ?, submit_request_id = ? '
        'WHERE check_id = ? AND read_id = ?',
        (SUBMITTED, dump_json(tuple(point)), absorbed, request_id, check.check_id, read_id),
    )
    return _save(
        db, check, request_id, request,
        _record(check, request_id, 'reading', absorbed, point=list(point)),
    )


def _cancel_read(db, check, request_id, request, read_id):
    found, replay = _replay(db, check, request_id, request)
    if found:
        return replay
    require_text(read_id, 'read_id')
    opened = read_room_reads(db, check.check_id).get(read_id)
    if opened is None or opened.state != OPEN:
        raise ConflictError('read_id does not name an open read')
    db.execute(
        'UPDATE check_reads SET state = ? WHERE check_id = ? AND read_id = ?',
        (CANCELLED, check.check_id, read_id),
    )
    return _save(db, check, request_id, request, None)


def _close(db, check, request_id, request):
    found, replay = _replay(db, check, request_id, request)
    if found:
        return replay
    if load_close(db, check.check_id) is not None:
        raise ConflictError('the floor check is already closed')
    if not any(read.state == SUBMITTED for read in read_room_reads(db, check.check_id).values()):
        raise ConflictError('a submitted reading is required before closing')
    last_seq = db.execute(
        'SELECT COALESCE(MAX(seq), 0) AS seq FROM check_steps WHERE check_id = ?', (check.check_id,),
    ).fetchone()['seq']
    db.execute(
        'INSERT INTO check_closes(check_id, request_id, last_seq) VALUES (?, ?, ?)',
        (check.check_id, request_id, last_seq),
    )
    return _save(db, check, request_id, request, _record(check, request_id, 'close', last_seq))


# --- room-side reading of the check ---------------------------------------

def read_local_status(db, check_id):
    """What this end knows: room facts only on the room, received originals only on the desk."""
    check = load_check(db, check_id)
    reading_out = None
    cutoff = None
    verified = db.execute(
        "SELECT record FROM check_imports WHERE check_id = ? AND kind = 'reading'", (check.check_id,),
    ).fetchone()
    submitted = db.execute(
        "SELECT read_id, point, step_seq, submit_request_id FROM check_reads "
        "WHERE check_id = ? AND state = 'submitted' ORDER BY rowid",
        (check.check_id,),
    ).fetchone()
    if verified is not None:
        reading_out = json.loads(verified['record'])
        cutoff = reading_out['seq']
    elif submitted is not None:
        cutoff = submitted['step_seq']
        reading_out = _record(
            check, submitted['submit_request_id'], 'reading', submitted['step_seq'],
            point=list(json.loads(submitted['point'])),
        )
    desk_close = db.execute(
        "SELECT seq FROM check_verified WHERE check_id = ? AND kind = 'close'", (check.check_id,),
    ).fetchone()
    room_close = load_close(db, check.check_id)
    last_seq = desk_close['seq'] if desk_close is not None else (None if room_close is None else room_close[1])
    missing = None
    if cutoff is not None and last_seq is not None:
        present = {row['seq'] for row in db.execute(
            "SELECT seq FROM check_imports WHERE check_id = ? AND kind = 'step' "
            'UNION SELECT seq FROM check_steps WHERE check_id = ?',
            (check.check_id, check.check_id),
        )}
        missing = [seq for seq in range(cutoff + 1, last_seq + 1) if seq not in present]
    sheet = db.execute('SELECT sheet_no FROM check_sheets WHERE check_id = ?', (check.check_id,)).fetchone()
    return {
        'check_id': check.check_id, 'policy': POLICY, 'reading': reading_out,
        'cutoff_seq': cutoff, 'last_seq': last_seq, 'missing': missing,
        'sheet_no': None if sheet is None else sheet['sheet_no'],
    }
