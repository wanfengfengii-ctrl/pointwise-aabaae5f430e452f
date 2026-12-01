import json
from dataclasses import dataclass

from choreography.proof import ProofResult
from floor.coordinates import Point
from storage import ConflictError, dump_json, read_row, require_id, require_text


@dataclass(frozen=True)
class PublishedIssue:
    issue_id: int
    session_id: str
    revision: int
    calibration_id: int
    axis: int
    positions: dict[str, Point]
    is_base: bool


def publish_issue(db, proof: ProofResult, *, revision=0, axis=None, is_base=True):
    base = db.execute(
        'SELECT calibration_id FROM issues WHERE session_id = ? AND is_base = 1', (proof.session_id,),
    ).fetchone()
    if is_base and base is not None:
        raise ConflictError('session already has a base issue')
    if not is_base and (base is None or base['calibration_id'] != proof.calibration_id):
        raise ConflictError('reissue requires the base issue calibration')
    frozen_axis = proof.axis if axis is None else axis
    cursor = db.execute(
        'INSERT INTO issues(session_id, revision, calibration_id, axis, positions, is_base) '
        'VALUES (?, ?, ?, ?, ?, ?)',
        (proof.session_id, revision, proof.calibration_id, frozen_axis, dump_json(proof.positions), int(is_base)),
    )
    return load_issue(db, cursor.lastrowid)


def _unpack(row):
    points = {member: tuple(point) for member, point in json.loads(row['positions']).items()}
    return PublishedIssue(
        row['issue_id'], row['session_id'], row['revision'], row['calibration_id'], row['axis'], points,
        bool(row['is_base']),
    )


def load_issue(db, issue_id):
    row = read_row(
        db, 'SELECT * FROM issues WHERE issue_id = ?', (require_id(issue_id, 'issue_id'),), 'issue not found',
    )
    return _unpack(row)


def load_base_issue(db, session_id):
    row = read_row(
        db, 'SELECT * FROM issues WHERE session_id = ? AND is_base = 1',
        (require_text(session_id, 'session_id'),), 'session has no base issue',
    )
    return _unpack(row)
