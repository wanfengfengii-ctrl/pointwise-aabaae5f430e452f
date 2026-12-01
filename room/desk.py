"""Desk-side floor checks: receive originals, verify them and sign one sheet."""
import json
from dataclasses import dataclass

from choreography.current import read_current_positions
from floor.calibration import load_calibration
from floor.clearance import require_clearance
from floor.coordinates import is_integer_pair, rotate_vector
from rehearsal.review import ReviewSheet
from rehearsal.runs import begin_review_run, close_review_run
from room.checks import RECORD_FIELDS, load_check, read_local_status
from room.views import read_lead_view
from storage import ConflictError, Pending, dump_json, require_text


@dataclass(frozen=True)
class DeskFact:
    kind: str
    request_id: str
    seq: int
    point: tuple[int, int] | None


def _validated_record(record):
    if not isinstance(record, dict):
        raise ValueError('record must be an object')
    kind = record.get('kind')
    if kind not in ('step', 'reading', 'close'):
        raise ValueError('record kind must be step, reading or close')
    required = set(RECORD_FIELDS) | ({'delta'} if kind == 'step' else {'point'} if kind == 'reading' else set())
    if set(record) != required:
        raise ValueError('record fields do not match its kind')
    for field in ('check_id', 'session_id', 'room_id', 'performer_id', 'request_id'):
        require_text(record[field], field)
    lead_id = record['lead_id']
    if type(lead_id) is not int or lead_id < 1:
        raise ValueError('lead_id must be a positive record number')
    for field in ('issue_id', 'seq'):
        if type(record[field]) is not int or record[field] < 0:
            raise ValueError(f'{field} must be a nonnegative integer')
    if kind == 'step':
        if record['seq'] < 1 or not is_integer_pair(record['delta']):
            raise ValueError('a step record needs a positive seq and an integer pair delta')
    elif kind == 'reading':
        if not is_integer_pair(record['point']):
            raise ValueError('a reading record needs an integer pair point')
    return record


def _fact_rows(db, check_id):
    return {
        row['kind']: DeskFact(
            row['kind'], row['request_id'], row['seq'],
            None if row['point'] is None else tuple(json.loads(row['point'])),
        )
        for row in db.execute(
            'SELECT kind, request_id, seq, point FROM check_verified WHERE check_id = ?', (check_id,),
        )
    }


def _imported_steps(db, check_id):
    records = [
        json.loads(row['record']) for row in db.execute(
            "SELECT record FROM check_imports WHERE check_id = ? AND kind = 'step' ORDER BY seq",
            (check_id,),
        )
    ]
    return records


def import_record(db, check_id, record):
    require_text(check_id, 'check_id')
    record = _validated_record(record)
    check = load_check(db, check_id)
    if record['check_id'] != check.check_id:
        raise ConflictError('record belongs to a different floor check')
    for field, expected in (
        ('session_id', check.session_id), ('lead_id', check.lead_id), ('issue_id', check.issue_id),
        ('room_id', check.room_id), ('performer_id', check.performer_id),
    ):
        if record[field] != expected:
            raise ConflictError('record does not match the floor check binding')
    existing = db.execute(
        'SELECT record FROM check_imports WHERE check_id = ? AND request_id = ?',
        (check.check_id, record['request_id']),
    ).fetchone()
    if existing is not None:
        if json.loads(existing['record']) != record:
            raise ConflictError('request_id already holds a different original record')
        return record
    facts = _fact_rows(db, check.check_id)
    kind = record['kind']
    reading = facts.get('reading')
    close = facts.get('close')
    if kind == 'reading':
        if reading is not None and (reading.request_id, reading.seq, reading.point) != (
            record['request_id'], record['seq'], tuple(record['point']),
        ):
            raise ConflictError('a verified reading already fixes this check')
        if close is not None and record['seq'] > close.seq:
            raise ConflictError('the reading cutoff cannot pass the closed last step')
    elif kind == 'close':
        if close is not None and (close.request_id, close.seq) != (record['request_id'], record['seq']):
            raise ConflictError('a verified close already fixes this check')
        if reading is not None and record['seq'] < reading.seq:
            raise ConflictError('the last step cannot be before the reading cutoff')
        latest_step = db.execute(
            "SELECT MAX(seq) AS seq FROM check_imports WHERE check_id = ? AND kind = 'step'",
            (check.check_id,),
        ).fetchone()['seq']
        if latest_step is not None and record['seq'] < latest_step:
            raise ConflictError('the last step cannot be before a received step')
    else:
        clash = db.execute(
            "SELECT request_id, record FROM check_imports WHERE check_id = ? AND kind = 'step' AND seq = ?",
            (check.check_id, record['seq']),
        ).fetchone()
        if clash is not None and clash['request_id'] != record['request_id']:
            raise ConflictError('another step already uses this real-step order')
        if close is not None and record['seq'] > close.seq:
            raise ConflictError('a step cannot come after the closed last step')
    if db.execute(
        'SELECT 1 FROM check_imports WHERE check_id = ? AND request_id = ?',
        (check.check_id, record['request_id']),
    ).fetchone() is not None:
        raise ConflictError('request_id already holds a different original record')
    db.execute(
        'INSERT INTO check_imports(check_id, kind, request_id, seq, record) VALUES (?, ?, ?, ?, ?)',
        (check.check_id, kind, record['request_id'], record['seq'], json.dumps(record)),
    )
    if kind == 'reading':
        if reading is None:
            db.execute(
                "INSERT INTO check_verified(check_id, kind, request_id, seq, point) VALUES (?, 'reading', ?, ?, ?)",
                (check.check_id, record['request_id'], record['seq'], dump_json(record['point'])),
            )
    elif kind == 'close':
        if close is None:
            db.execute(
                "INSERT INTO check_verified(check_id, kind, request_id, seq, point) VALUES (?, 'close', ?, ?, NULL)",
                (check.check_id, record['request_id'], record['seq']),
            )
    return record


def _sheet_for_check(db, check_id):
    row = db.execute(
        'SELECT request_id, sheet FROM check_sheets WHERE check_id = ?', (check_id,),
    ).fetchone()
    if row is None:
        return None
    sheet = json.loads(row['sheet'])
    return {'sheet': sheet['sheet'], 'receipt': sheet['receipt']}


def _review(db, check, reading, last_seq, steps, point):
    view = read_lead_view(db, check.lead_id)
    calibration = load_calibration(db, view.calibration_id)
    if not calibration.grid.contains(point):
        raise ValueError(f'the reported point is not on the fixed floor grid: {point}')
    final = point
    counted = [step for step in steps if step['seq'] > reading.seq]
    for step in counted:
        dx, dy = rotate_vector(tuple(step['delta']), view.axis)
        final = (final[0] + dx, final[1] + dy)
    current = read_current_positions(db, check.session_id)
    positions = dict(current.positions)
    positions[check.performer_id] = final
    require_clearance(calibration.grid, positions)
    review = ReviewSheet(
        current.session_id, current.revision, current.calibration_id, current.axis,
        {member: list(value) for member, value in positions.items()}, current.corrections,
    )
    payload = json.loads(dump_json(review))
    payload['floor_check'] = {
        'check_id': check.check_id,
        'reading_id': reading.request_id,
        'point': list(point),
        'cutoff_seq': reading.seq,
        'last_seq': last_seq,
        'step_ids': [step['request_id'] for step in counted],
    }
    return payload


def sign_floor_check(db, check_id, request_id):
    require_text(check_id, 'check_id')
    require_text(request_id, 'request_id')
    check = load_check(db, check_id)
    signed = _sheet_for_check(db, check.check_id)
    if signed is not None:
        if db.execute(
            'SELECT 1 FROM check_sheets WHERE check_id = ? AND request_id = ?',
            (check.check_id, request_id),
        ).fetchone():
            return signed
        raise ConflictError('this floor check already signed its one sheet')
    if db.execute('SELECT 1 FROM signoff_receipts WHERE request_id = ?', (request_id,)).fetchone():
        raise ConflictError('request_id was already used for another signoff')
    facts = _fact_rows(db, check.check_id)
    reading = facts.get('reading')
    close = facts.get('close')
    if reading is None or close is None:
        raise Pending(read_local_status(db, check.check_id))
    steps = _imported_steps(db, check.check_id)
    present = {step['seq'] for step in steps}
    missing = [seq for seq in range(reading.seq + 1, close.seq + 1) if seq not in present]
    if missing:
        raise Pending(read_local_status(db, check.check_id))
    review = _review(db, check, reading, close.seq, steps, reading.point)
    run = begin_review_run(db, check.session_id)
    sheet_no = f'RS-{run.run_id}'
    result = {
        'sheet': {'sheet_no': sheet_no, 'run_id': run.run_id, 'review': review},
        'receipt': {'request_id': request_id, 'sheet_no': sheet_no},
    }
    db.execute('INSERT INTO signed_sheets(run_id, review) VALUES (?, ?)', (run.run_id, dump_json(review)))
    db.execute('INSERT INTO sheet_archive(sheet_no, run_id) VALUES (?, ?)', (sheet_no, run.run_id))
    db.execute('INSERT INTO signoff_receipts(request_id, run_id) VALUES (?, ?)', (request_id, run.run_id))
    db.execute(
        'INSERT INTO check_sheets(check_id, request_id, sheet_no, run_id, sheet) VALUES (?, ?, ?, ?, ?)',
        (check.check_id, request_id, sheet_no, run.run_id, json.dumps(result)),
    )
    close_review_run(db, run)
    return result
