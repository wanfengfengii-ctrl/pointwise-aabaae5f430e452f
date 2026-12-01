from dataclasses import dataclass

from storage import ConflictError, read_row, require_text


@dataclass(frozen=True)
class Venue:
    venue_id: str
    name: str


def register_venue(db, venue_id, name):
    venue = Venue(require_text(venue_id, 'venue_id'), require_text(name, 'name'))
    result = db.execute(
        'INSERT INTO venues(venue_id, name) VALUES (?, ?) ON CONFLICT(venue_id) DO NOTHING',
        (venue.venue_id, venue.name),
    )
    if result.rowcount != 1:
        raise ConflictError('venue already registered')
    return venue


def load_venue(db, venue_id):
    row = read_row(
        db, 'SELECT venue_id, name FROM venues WHERE venue_id = ?',
        (require_text(venue_id, 'venue_id'),), 'venue not found',
    )
    return Venue(**row)
