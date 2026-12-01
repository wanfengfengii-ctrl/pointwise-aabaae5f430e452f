import json
from dataclasses import dataclass

from floor.coordinates import Point, is_integer_pair
from room.receipts import CorrectionReceipt, find_correction_receipt, matches_original_request, save_correction_receipt
from room.views import read_lead_view
from storage import ConflictError, dump_json, read_row, require_id, require_text


@dataclass(frozen=True)
class AcceptedCorrection:
    correction_id: int
    request_id: str
    session_id: str
    lead_id: int
    performer_id: str
    delta: Point


_CORRECTIONS = (
    'SELECT c.correction_id, r.request_id, c.session_id, c.lead_id, c.performer_id, c.delta '
    'FROM accepted_corrections c JOIN correction_receipts r ON r.correction_id = c.correction_id '
)


def _unpack(row):
    return AcceptedCorrection(
        row['correction_id'], row['request_id'], row['session_id'], row['lead_id'], row['performer_id'],
        tuple(json.loads(row['delta'])),
    )


def read_correction_result(db, request_id):
    row = read_row(
        db, _CORRECTIONS + 'WHERE r.request_id = ?',
        (require_text(request_id, 'request_id'),), 'correction receipt not found',
    )
    correction = _unpack(row)
    return {'correction': correction, 'receipt': CorrectionReceipt(request_id, correction.correction_id)}


def accept_correction(db, session_id, lead_id, performer_id, delta, request_id):
    require_text(request_id, 'request_id')
    require_text(session_id, 'session_id')
    require_text(performer_id, 'performer_id')
    require_id(lead_id, 'lead_id')
    if not is_integer_pair(delta):
        raise ValueError('delta needs two integers')
    request = {'session_id': session_id, 'lead_id': lead_id, 'performer_id': performer_id, 'delta': tuple(delta)}
    if find_correction_receipt(db, request_id) is not None:
        if not matches_original_request(db, request_id, request):
            raise ConflictError('request_id was already used for a different correction')
        return read_correction_result(db, request_id)
    view = read_lead_view(db, lead_id)
    if view.session_id != session_id or view.performer_id != performer_id:
        raise ConflictError('lead view belongs to a different session or performer')
    floor_check = db.execute(
        'SELECT performer_id FROM floor_checks WHERE session_id = ?', (session_id,),
    ).fetchone()
    if floor_check is not None and floor_check['performer_id'] == performer_id:
        raise ConflictError('this performer is handled by a floor check at its own entry')
    cursor = db.execute(
        'INSERT INTO accepted_corrections(session_id, lead_id, performer_id, delta) VALUES (?, ?, ?, ?)',
        (session_id, view.lead_id, performer_id, dump_json(delta)),
    )
    save_correction_receipt(db, CorrectionReceipt(request_id, cursor.lastrowid), request)
    return read_correction_result(db, request_id)


def load_accepted_corrections(db, session_id):
    rows = db.execute(
        _CORRECTIONS + 'WHERE c.session_id = ? ORDER BY c.correction_id',
        (require_text(session_id, 'session_id'),),
    )
    return tuple(_unpack(row) for row in rows)
