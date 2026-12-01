from dataclasses import dataclass

from cast.sessions import load_session
from storage import ConflictError


@dataclass(frozen=True)
class RehearsalRun:
    run_id: int
    session_id: str
    state: str


def begin_review_run(db, session_id):
    load_session(db, session_id)
    state = 'reviewing'
    cursor = db.execute('INSERT INTO rehearsal_runs(session_id, state) VALUES (?, ?)', (session_id, state))
    return RehearsalRun(cursor.lastrowid, session_id, state)


def close_review_run(db, run):
    cursor = db.execute(
        "UPDATE rehearsal_runs SET state = 'signed' WHERE run_id = ? AND session_id = ? AND state = 'reviewing' "
        'AND EXISTS (SELECT 1 FROM signed_sheets WHERE run_id = rehearsal_runs.run_id)',
        (run.run_id, run.session_id),
    )
    if cursor.rowcount != 1:
        raise ConflictError('review run has no sheet to sign or is already closed')
    return RehearsalRun(run.run_id, run.session_id, 'signed')
