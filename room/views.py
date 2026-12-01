from dataclasses import dataclass

from choreography.issues import load_issue
from floor.coordinates import Point
from room.assignment import load_assignment


@dataclass(frozen=True)
class LeadView:
    lead_id: int
    session_id: str
    room_id: str
    issue_id: int
    performer_id: str
    revision: int
    calibration_id: int
    position: Point
    axis: int


def read_lead_view(db, lead_id):
    assignment = load_assignment(db, lead_id)
    issue = load_issue(db, assignment.issue_id)
    return LeadView(
        assignment.lead_id, assignment.session_id, assignment.room_id, assignment.issue_id,
        assignment.performer_id, issue.revision, issue.calibration_id,
        issue.positions[assignment.performer_id], issue.axis,
    )
