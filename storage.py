import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, is_dataclass


class ConflictError(Exception):
    """The request conflicts with an existing business fact."""


class Pending(Exception):
    """The request is valid but its work is not ready yet."""

    def __init__(self, payload):
        super().__init__('pending work')
        self.payload = payload


SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS venues (
    venue_id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS performers (
    performer_id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS formations (
    formation_id TEXT PRIMARY KEY NOT NULL
);
CREATE TABLE IF NOT EXISTS formation_members (
    formation_id TEXT NOT NULL REFERENCES formations(formation_id),
    ordinal INTEGER NOT NULL,
    performer_id TEXT NOT NULL REFERENCES performers(performer_id),
    PRIMARY KEY (formation_id, performer_id),
    UNIQUE (formation_id, ordinal)
);
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY NOT NULL,
    venue_id TEXT NOT NULL REFERENCES venues(venue_id),
    formation_id TEXT NOT NULL REFERENCES formations(formation_id)
);
CREATE TABLE IF NOT EXISTS floor_marks (
    venue_id TEXT NOT NULL REFERENCES venues(venue_id),
    name TEXT NOT NULL,
    point TEXT NOT NULL,
    PRIMARY KEY (venue_id, name)
);
CREATE TABLE IF NOT EXISTS calibrations (
    calibration_id INTEGER PRIMARY KEY,
    venue_id TEXT NOT NULL REFERENCES venues(venue_id),
    origin_mark TEXT NOT NULL,
    origin TEXT NOT NULL,
    axis INTEGER NOT NULL CHECK (axis BETWEEN 0 AND 3),
    stage_points TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS calibrations_by_venue
    ON calibrations(venue_id, calibration_id);
CREATE TABLE IF NOT EXISTS issues (
    issue_id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(session_id),
    revision INTEGER NOT NULL,
    calibration_id INTEGER NOT NULL REFERENCES calibrations(calibration_id),
    axis INTEGER NOT NULL CHECK (axis BETWEEN 0 AND 3),
    positions TEXT NOT NULL,
    is_base INTEGER NOT NULL CHECK (is_base IN (0, 1))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_base_issue ON issues(session_id) WHERE is_base = 1;
CREATE TABLE IF NOT EXISTS choreography_changes (
    action_id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(session_id),
    revision INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('turn', 'translate', 'withdraw')),
    value TEXT,
    target_id INTEGER UNIQUE REFERENCES choreography_changes(action_id),
    UNIQUE (session_id, revision),
    CHECK ((kind = 'withdraw' AND target_id IS NOT NULL AND value IS NULL)
        OR (kind != 'withdraw' AND target_id IS NULL AND value IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS room_assignments (
    lead_id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(session_id),
    room_id TEXT NOT NULL,
    issue_id INTEGER NOT NULL REFERENCES issues(issue_id),
    performer_id TEXT NOT NULL REFERENCES performers(performer_id)
);
CREATE TABLE IF NOT EXISTS accepted_corrections (
    correction_id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(session_id),
    lead_id INTEGER NOT NULL REFERENCES room_assignments(lead_id),
    performer_id TEXT NOT NULL REFERENCES performers(performer_id),
    delta TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS corrections_by_session ON accepted_corrections(session_id, correction_id);
CREATE TABLE IF NOT EXISTS correction_receipts (
    request_id TEXT PRIMARY KEY NOT NULL,
    original_request TEXT NOT NULL,
    correction_id INTEGER NOT NULL UNIQUE REFERENCES accepted_corrections(correction_id)
);
CREATE TABLE IF NOT EXISTS rehearsal_runs (
    run_id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(session_id),
    state TEXT NOT NULL CHECK (state IN ('reviewing', 'signed'))
);
CREATE TABLE IF NOT EXISTS signed_sheets (
    run_id INTEGER PRIMARY KEY REFERENCES rehearsal_runs(run_id),
    review TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sheet_archive (
    sheet_no TEXT PRIMARY KEY NOT NULL,
    run_id INTEGER NOT NULL UNIQUE REFERENCES signed_sheets(run_id)
);
CREATE TABLE IF NOT EXISTS signoff_receipts (
    request_id TEXT PRIMARY KEY NOT NULL,
    run_id INTEGER NOT NULL UNIQUE REFERENCES signed_sheets(run_id)
);
CREATE TABLE IF NOT EXISTS floor_checks (
    check_id TEXT PRIMARY KEY NOT NULL,
    session_id TEXT NOT NULL REFERENCES sessions(session_id),
    lead_id INTEGER NOT NULL UNIQUE REFERENCES room_assignments(lead_id),
    issue_id INTEGER NOT NULL REFERENCES issues(issue_id),
    room_id TEXT NOT NULL,
    performer_id TEXT NOT NULL REFERENCES performers(performer_id)
);
CREATE TABLE IF NOT EXISTS check_receipts (
    check_id TEXT NOT NULL REFERENCES floor_checks(check_id),
    request_id TEXT NOT NULL,
    original_request TEXT NOT NULL,
    record TEXT,
    PRIMARY KEY (check_id, request_id)
);
CREATE TABLE IF NOT EXISTS check_reads (
    check_id TEXT NOT NULL REFERENCES floor_checks(check_id),
    read_id TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('open', 'submitted', 'cancelled')),
    point TEXT,
    step_seq INTEGER,
    submit_request_id TEXT,
    PRIMARY KEY (check_id, read_id)
);
CREATE TABLE IF NOT EXISTS check_steps (
    check_id TEXT NOT NULL REFERENCES floor_checks(check_id),
    seq INTEGER NOT NULL,
    request_id TEXT NOT NULL,
    delta TEXT NOT NULL,
    PRIMARY KEY (check_id, seq)
);
CREATE TABLE IF NOT EXISTS check_closes (
    check_id TEXT PRIMARY KEY NOT NULL REFERENCES floor_checks(check_id),
    request_id TEXT NOT NULL,
    last_seq INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS check_imports (
    check_id TEXT NOT NULL REFERENCES floor_checks(check_id),
    kind TEXT NOT NULL,
    request_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    record TEXT NOT NULL,
    PRIMARY KEY (check_id, request_id)
);
CREATE TABLE IF NOT EXISTS check_verified (
    check_id TEXT NOT NULL REFERENCES floor_checks(check_id),
    kind TEXT NOT NULL CHECK (kind IN ('reading', 'close')),
    request_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    point TEXT,
    PRIMARY KEY (check_id, kind)
);
CREATE TABLE IF NOT EXISTS check_sheets (
    check_id TEXT PRIMARY KEY NOT NULL REFERENCES floor_checks(check_id),
    request_id TEXT NOT NULL UNIQUE,
    sheet_no TEXT NOT NULL UNIQUE,
    run_id INTEGER NOT NULL UNIQUE REFERENCES signed_sheets(run_id),
    sheet TEXT NOT NULL
);
COMMIT;
"""


def connect(path):
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_database(path):
    with closing(connect(path)) as db:
        db.executescript(SCHEMA)


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} must be a nonempty string')
    value.encode('utf-8')
    return value


def require_id(value, field):
    if type(value) is not int or not 1 <= value <= 2**63 - 1:
        raise ValueError(f'{field} must be a positive record number')
    return value


def read_row(db, statement, parameters, description):
    row = db.execute(statement, parameters).fetchone()
    if row is None:
        raise KeyError(description)
    return row


def _json_value(value):
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, frozenset):
        return sorted(value)
    raise TypeError(f'cannot encode {type(value).__name__}')


def dump_json(value):
    return json.dumps(value, default=_json_value, sort_keys=True, separators=(',', ':'), allow_nan=False)
