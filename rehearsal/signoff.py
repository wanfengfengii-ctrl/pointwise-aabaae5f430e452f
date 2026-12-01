import json
from dataclasses import dataclass

from rehearsal.review import review_current_run
from rehearsal.runs import begin_review_run, close_review_run
from storage import ConflictError, dump_json, read_row, require_text


@dataclass(frozen=True)
class SignedSheet:
    sheet_no: str
    run_id: int
    review: dict


@dataclass(frozen=True)
class SignoffReceipt:
    request_id: str
    sheet_no: str


def load_signed_result(db, run_id):
    row = read_row(
        db,
        'SELECT s.run_id, s.review, a.sheet_no, r.request_id FROM signed_sheets s '
        'JOIN sheet_archive a ON a.run_id = s.run_id '
        'JOIN signoff_receipts r ON r.run_id = s.run_id '
        "JOIN rehearsal_runs u ON u.run_id = s.run_id AND u.state = 'signed' WHERE s.run_id = ?",
        (run_id,), 'signed rehearsal sheet not found',
    )
    return {
        'sheet': SignedSheet(row['sheet_no'], row['run_id'], json.loads(row['review'])),
        'receipt': SignoffReceipt(row['request_id'], row['sheet_no']),
    }


def sign_rehearsal(db, session_id, request_id):
    require_text(session_id, 'session_id')
    require_text(request_id, 'request_id')
    floor_check = db.execute(
        'SELECT check_id FROM floor_checks WHERE session_id = ?', (session_id,),
    ).fetchone()
    if floor_check is not None:
        replay = db.execute(
            'SELECT r.run_id FROM signoff_receipts r JOIN rehearsal_runs u ON u.run_id = r.run_id '
            'WHERE r.request_id = ? AND u.session_id = ?', (request_id, session_id),
        ).fetchone()
        if replay is None:
            raise ConflictError('this session is handled by a floor check at its own entry')
        return load_signed_result(db, replay['run_id'])
    original = db.execute(
        'SELECT r.run_id, u.session_id FROM signoff_receipts r '
        'JOIN rehearsal_runs u ON u.run_id = r.run_id WHERE r.request_id = ?',
        (request_id,),
    ).fetchone()
    if original is not None:
        if original['session_id'] != session_id:
            raise ConflictError('request_id was already used for a different session')
        return load_signed_result(db, original['run_id'])
    run = begin_review_run(db, session_id)
    review = review_current_run(db, run)
    sheet_no = f'RS-{run.run_id}'
    db.execute('INSERT INTO signed_sheets(run_id, review) VALUES (?, ?)', (run.run_id, dump_json(review)))
    db.execute('INSERT INTO sheet_archive(sheet_no, run_id) VALUES (?, ?)', (sheet_no, run.run_id))
    db.execute('INSERT INTO signoff_receipts(request_id, run_id) VALUES (?, ?)', (request_id, run.run_id))
    close_review_run(db, run)
    return load_signed_result(db, run.run_id)
