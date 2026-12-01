import json
from dataclasses import dataclass

from cast.venues import load_venue
from floor.coordinates import Point, is_integer_pair
from storage import dump_json, require_text


@dataclass(frozen=True)
class FloorMark:
    name: str
    point: Point


def save_marks(db, venue_id, marks):
    load_venue(db, venue_id)
    if not isinstance(marks, dict) or not marks:
        raise ValueError('marks must be a nonempty object of named points')
    records = []
    for name, point in marks.items():
        require_text(name, 'mark name')
        if not is_integer_pair(point):
            raise ValueError(f'mark {name} needs two integers')
        records.append(FloorMark(name, tuple(point)))
    db.executemany(
        'INSERT INTO floor_marks(venue_id, name, point) VALUES (?, ?, ?) '
        'ON CONFLICT(venue_id, name) DO UPDATE SET point = excluded.point',
        ((venue_id, mark.name, dump_json(mark.point)) for mark in records),
    )
    return load_marks(db, venue_id)


def load_marks(db, venue_id):
    load_venue(db, venue_id)
    rows = db.execute('SELECT name, point FROM floor_marks WHERE venue_id = ? ORDER BY name', (venue_id,))
    return {row['name']: FloorMark(row['name'], tuple(json.loads(row['point']))) for row in rows}
