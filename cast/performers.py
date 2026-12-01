from dataclasses import dataclass

from storage import ConflictError, read_row, require_text


@dataclass(frozen=True)
class Performer:
    performer_id: str
    name: str


def register_performer(db, performer_id, name):
    performer = Performer(require_text(performer_id, 'performer_id'), require_text(name, 'name'))
    result = db.execute(
        'INSERT INTO performers(performer_id, name) VALUES (?, ?) ON CONFLICT(performer_id) DO NOTHING',
        (performer.performer_id, performer.name),
    )
    if result.rowcount != 1:
        raise ConflictError('performer already registered')
    return performer


def load_performer(db, performer_id):
    row = read_row(
        db, 'SELECT performer_id, name FROM performers WHERE performer_id = ?',
        (require_text(performer_id, 'performer_id'),), 'performer not found',
    )
    return Performer(**row)
