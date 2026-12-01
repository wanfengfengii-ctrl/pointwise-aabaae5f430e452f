from dataclasses import dataclass

from cast.sessions import load_session
from floor.calibration import load_calibration
from floor.clearance import require_clearance
from floor.coordinates import Point, is_integer_pair
from storage import ConflictError


@dataclass(frozen=True)
class ProofResult:
    session_id: str
    calibration_id: int
    positions: dict[str, Point]
    axis: int


def proof_formation(db, session_id, calibration_id, positions):
    session = load_session(db, session_id)
    calibration = load_calibration(db, calibration_id)
    if calibration.venue_id != session.venue_id:
        raise ConflictError('calibration belongs to a different venue')
    if not session.members:
        raise ValueError('an empty formation cannot be issued')
    if not isinstance(positions, dict) or positions.keys() != set(session.members):
        raise ValueError('positions must name all and only the registered session members')
    verified = {}
    for performer_id in session.members:
        point = positions[performer_id]
        if not is_integer_pair(point):
            raise ValueError(f'position for {performer_id} needs two integers')
        verified[performer_id] = tuple(point)
    require_clearance(calibration.grid, verified)
    return ProofResult(session_id, calibration_id, verified, calibration.axis)
