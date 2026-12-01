from dataclasses import dataclass

from choreography.changes import load_active_actions, load_effective_revision
from choreography.effects import apply_choreography
from choreography.issues import load_base_issue
from floor.calibration import load_calibration
from floor.coordinates import Point, rotate_vector
from room.corrections import AcceptedCorrection, load_accepted_corrections
from room.views import read_lead_view


@dataclass(frozen=True)
class CurrentPositions:
    session_id: str
    revision: int
    calibration_id: int
    axis: int
    positions: dict[str, Point]
    corrections: tuple[AcceptedCorrection, ...]


def read_formal_pose(db, session_id):
    base = load_base_issue(db, session_id)
    calibration = load_calibration(db, base.calibration_id)
    actions = load_active_actions(db, session_id)
    revision = load_effective_revision(db, session_id)
    return apply_choreography(base, actions, calibration.origin, revision)


def read_current_positions(db, session_id):
    pose = read_formal_pose(db, session_id)
    positions = dict(pose.positions)
    corrections = load_accepted_corrections(db, session_id)
    for correction in corrections:
        view = read_lead_view(db, correction.lead_id)
        dx, dy = rotate_vector(correction.delta, view.axis)
        x, y = positions[correction.performer_id]
        positions[correction.performer_id] = (x + dx, y + dy)
    return CurrentPositions(session_id, pose.revision, pose.calibration_id, pose.axis, positions, corrections)
