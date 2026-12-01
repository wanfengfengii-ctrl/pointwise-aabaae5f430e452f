from dataclasses import dataclass

from floor.coordinates import Point, combine_turns, rotate_about_origin


@dataclass(frozen=True)
class ChoreographyPose:
    session_id: str
    revision: int
    calibration_id: int
    axis: int
    positions: dict[str, Point]


def apply_choreography(base, actions, origin, revision):
    positions = dict(base.positions)
    axis = base.axis
    for action in actions:
        if action.kind == 'turn':
            positions = {
                performer_id: rotate_about_origin(point, origin, action.value)
                for performer_id, point in positions.items()
            }
            axis = combine_turns(axis, action.value)
        elif action.kind == 'translate':
            dx, dy = action.value
            positions = {performer_id: (x + dx, y + dy) for performer_id, (x, y) in positions.items()}
        else:
            raise ValueError('pose requires only active choreography actions')
    return ChoreographyPose(base.session_id, revision, base.calibration_id, axis, positions)
