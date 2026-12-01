from dataclasses import dataclass

from choreography.current import read_current_positions
from floor.calibration import load_calibration
from floor.clearance import require_clearance
from floor.coordinates import Point
from room.corrections import AcceptedCorrection


@dataclass(frozen=True)
class ReviewSheet:
    session_id: str
    revision: int
    calibration_id: int
    axis: int
    positions: dict[str, Point]
    corrections: tuple[AcceptedCorrection, ...]


def review_current_run(db, run):
    current = read_current_positions(db, run.session_id)
    calibration = load_calibration(db, current.calibration_id)
    require_clearance(calibration.grid, current.positions)
    return ReviewSheet(
        current.session_id, current.revision, current.calibration_id, current.axis,
        current.positions, current.corrections,
    )
