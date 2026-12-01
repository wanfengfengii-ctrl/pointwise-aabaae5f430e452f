from dataclasses import dataclass

from storage import dump_json


@dataclass(frozen=True)
class CorrectionReceipt:
    request_id: str
    correction_id: int


def find_correction_receipt(db, request_id):
    row = db.execute(
        'SELECT request_id, correction_id FROM correction_receipts WHERE request_id = ?', (request_id,),
    ).fetchone()
    if row is None:
        return None
    return CorrectionReceipt(**row)


def matches_original_request(db, request_id, request):
    row = db.execute(
        'SELECT original_request FROM correction_receipts WHERE request_id = ?', (request_id,),
    ).fetchone()
    return row is not None and row['original_request'] == dump_json(request)


def save_correction_receipt(db, receipt, request):
    db.execute(
        'INSERT INTO correction_receipts(request_id, original_request, correction_id) VALUES (?, ?, ?)',
        (receipt.request_id, dump_json(request), receipt.correction_id),
    )
