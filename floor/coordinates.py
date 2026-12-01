Point = tuple[int, int]


def is_integer_pair(value):
    return (
        isinstance(value, (tuple, list)) and len(value) == 2
        and all(type(component) is int for component in value)
    )


def rotate_vector(vector, turns):
    x, y = vector
    orientations = ((x, y), (-y, x), (-x, -y), (y, -x))
    return orientations[turns % 4]


def rotate_about_origin(point, origin, turns):
    offset = (point[0] - origin[0], point[1] - origin[1])
    return to_stage_point(offset, origin, turns)


def to_stage_point(local, origin, axis):
    x, y = rotate_vector(local, axis)
    return origin[0] + x, origin[1] + y


def combine_turns(axis, turns):
    return (axis + turns) % 4
