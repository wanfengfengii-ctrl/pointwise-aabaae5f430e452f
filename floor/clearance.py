from dataclasses import dataclass

from floor.coordinates import Point


@dataclass(frozen=True)
class ClearanceViolation:
    performer_id: str
    position: Point


def find_clearance_violations(grid, positions):
    return tuple(
        ClearanceViolation(performer_id, point)
        for performer_id, point in sorted(positions.items())
        if not grid.contains(point)
    )


def require_clearance(grid, positions):
    violations = find_clearance_violations(grid, positions)
    if violations:
        details = ', '.join(f'{item.performer_id} at {item.position}' for item in violations)
        raise ValueError(f'points outside the allowed floor grid: {details}')
