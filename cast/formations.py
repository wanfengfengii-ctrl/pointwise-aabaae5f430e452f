from dataclasses import dataclass

from cast.performers import load_performer
from storage import ConflictError, read_row, require_text


@dataclass(frozen=True)
class Formation:
    formation_id: str
    members: tuple[str, ...]


def validate_members(members):
    if not isinstance(members, (list, tuple)):
        raise ValueError('members must be an array of performer numbers')
    roster = tuple(require_text(member, 'member') for member in members)
    if len(set(roster)) != len(roster):
        raise ConflictError('formation contains a repeated performer')
    return roster


def register_formation(db, formation_id, members):
    require_text(formation_id, 'formation_id')
    roster = validate_members(members)
    for member in roster:
        try:
            load_performer(db, member)
        except KeyError as error:
            raise ConflictError(f'unregistered performer {member}') from error
    result = db.execute(
        'INSERT INTO formations(formation_id) VALUES (?) ON CONFLICT(formation_id) DO NOTHING',
        (formation_id,),
    )
    if result.rowcount != 1:
        raise ConflictError('formation already registered')
    db.executemany(
        'INSERT INTO formation_members(formation_id, ordinal, performer_id) VALUES (?, ?, ?)',
        ((formation_id, ordinal, member) for ordinal, member in enumerate(roster)),
    )
    return Formation(formation_id, roster)


def load_formation_members(db, formation_id):
    read_row(
        db, 'SELECT formation_id FROM formations WHERE formation_id = ?',
        (require_text(formation_id, 'formation_id'),), 'formation not found',
    )
    rows = db.execute(
        'SELECT performer_id FROM formation_members WHERE formation_id = ? ORDER BY ordinal',
        (formation_id,),
    )
    return tuple(row['performer_id'] for row in rows)
