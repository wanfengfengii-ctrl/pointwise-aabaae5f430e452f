import json
from dataclasses import dataclass

from cast.venues import load_venue
from floor.coordinates import Point
from floor.grid import FloorGrid, build_grid
from floor.marks import load_marks
from storage import dump_json, read_row, require_id, require_text


@dataclass(frozen=True)
class Calibration:
    calibration_id: int
    venue_id: str
    origin_mark: str
    origin: Point
    axis: int
    grid: FloorGrid


def publish_calibration(db, venue_id, origin_mark, axis):
    require_text(origin_mark, 'origin_mark')
    if type(axis) is not int or not 0 <= axis <= 3:
        raise ValueError('axis must be an integer from 0 through 3')
    marks = load_marks(db, venue_id)
    if origin_mark not in marks or len({mark.point for mark in marks.values()}) < 2:
        raise ValueError('calibration requires a named origin and another distinct floor point')
    origin = marks[origin_mark].point
    grid = build_grid(marks.values(), origin, axis)
    cursor = db.execute(
        'INSERT INTO calibrations(venue_id, origin_mark, origin, axis, stage_points) VALUES (?, ?, ?, ?, ?)',
        (venue_id, origin_mark, dump_json(origin), axis, dump_json(grid.points)),
    )
    return Calibration(cursor.lastrowid, venue_id, origin_mark, origin, axis, grid)


def _unpack(row):
    grid = FloorGrid(frozenset(tuple(point) for point in json.loads(row['stage_points'])))
    return Calibration(
        row['calibration_id'], row['venue_id'], row['origin_mark'], tuple(json.loads(row['origin'])), row['axis'], grid,
    )


def load_calibration(db, calibration_id):
    row = read_row(
        db, 'SELECT * FROM calibrations WHERE calibration_id = ?',
        (require_id(calibration_id, 'calibration_id'),), 'calibration not found',
    )
    return _unpack(row)


def load_current_calibration(db, venue_id):
    load_venue(db, venue_id)
    row = read_row(
        db, 'SELECT * FROM calibrations WHERE venue_id = ? ORDER BY calibration_id DESC LIMIT 1',
        (venue_id,), 'venue has no published calibration',
    )
    return _unpack(row)
