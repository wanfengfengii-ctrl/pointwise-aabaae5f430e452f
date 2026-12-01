from cast.formations import load_formation_members
from cast.performers import load_performer, register_performer
from cast.sessions import load_session, register_session
from cast.venues import load_venue, register_venue
from floor.calibration import load_current_calibration, publish_calibration
from floor.marks import load_marks, save_marks


VENUE = 'bridge-south'
SAMPLE_MEMBERS = {'lin': '林青', 'tang': '唐禾'}


def _sample_marks():
    marks = {'origin': (0, 0), 'edge': (4, 4)}
    for x in range(-3, 4):
        for y in range(-3, 4):
            if (x, y) not in {(0, 0), (2, 2)}:
                marks[f'grid-{x}-{y}'] = (x, y)
    return marks


def _ensure_session(db, session_id):
    try:
        return load_session(db, session_id)
    except KeyError:
        formation_id = f'{session_id}-formation'
    try:
        roster = load_formation_members(db, formation_id)
    except KeyError:
        roster = tuple(SAMPLE_MEMBERS)
    return register_session(db, session_id, VENUE, formation_id, roster)


def initialize_demo(db):
    try:
        venue = load_venue(db, VENUE)
    except KeyError:
        venue = register_venue(db, VENUE, '桥南社区活动中心')
    for performer_id, name in SAMPLE_MEMBERS.items():
        try:
            load_performer(db, performer_id)
        except KeyError:
            register_performer(db, performer_id, name)
    sessions = [_ensure_session(db, session_id) for session_id in ('day', 'other')]
    existing_marks = load_marks(db, VENUE)
    missing_marks = {name: point for name, point in _sample_marks().items() if name not in existing_marks}
    if missing_marks:
        save_marks(db, VENUE, missing_marks)
    try:
        calibration = load_current_calibration(db, VENUE)
    except KeyError:
        calibration = publish_calibration(db, VENUE, 'origin', 0)
    return {'venue': venue, 'sessions': sessions, 'calibration_id': calibration.calibration_id}
