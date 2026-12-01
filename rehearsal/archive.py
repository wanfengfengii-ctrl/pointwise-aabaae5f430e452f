from rehearsal.signoff import load_signed_result
from storage import read_row, require_text


def retrieve_signoff(db, sheet_no):
    row = read_row(
        db, 'SELECT run_id FROM sheet_archive WHERE sheet_no = ?',
        (require_text(sheet_no, 'sheet_no'),), 'signed rehearsal sheet not found',
    )
    return load_signed_result(db, row['run_id'])
