from dataclasses import dataclass

from floor.coordinates import Point, to_stage_point


@dataclass(frozen=True)
class FloorGrid:
    points: frozenset[Point]

    def contains(self, point):
        return tuple(point) in self.points


def build_grid(marks, origin, axis):
    offsets = ((mark.point[0] - origin[0], mark.point[1] - origin[1]) for mark in marks)
    return FloorGrid(frozenset(to_stage_point(offset, origin, axis) for offset in offsets))
