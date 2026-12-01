import argparse
import json
import logging
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from cast.fixtures import initialize_demo
from cast.performers import load_performer, register_performer
from cast.sessions import load_session, register_session
from cast.venues import load_venue, register_venue
from choreography.changes import record_action, withdraw_turn
from choreography.current import read_current_positions, read_formal_pose
from choreography.issues import load_issue, publish_issue
from choreography.proof import proof_formation
from floor.calibration import load_calibration, load_current_calibration, publish_calibration
from floor.marks import load_marks, save_marks
from rehearsal.archive import retrieve_signoff
from rehearsal.signoff import sign_rehearsal
from room.assignment import bind_issue
from room.checks import handle_room_request, read_local_status, register_check
from room.corrections import accept_correction, read_correction_result
from room.desk import import_record, sign_floor_check
from room.views import read_lead_view
from storage import ConflictError, Pending, connect, dump_json, initialize_database


class BadRequest(Exception):
    pass


def issue_base(db, session_id, calibration_id, positions):
    proof = proof_formation(db, session_id, calibration_id, positions)
    return publish_issue(db, proof)


def reissue(db, session_id):
    pose = read_formal_pose(db, session_id)
    proof = proof_formation(db, session_id, pose.calibration_id, pose.positions)
    return publish_issue(db, proof, revision=pose.revision, axis=pose.axis, is_base=False)


def issue_lead(db, session_id, room_id, issue_id, performer_id):
    assignment = bind_issue(db, session_id, room_id, issue_id, performer_id)
    return read_lead_view(db, assignment.lead_id)


GET_ROUTES = {
    '/venues': (load_venue, 'venue_id', str),
    '/performers': (load_performer, 'performer_id', str),
    '/sessions': (load_session, 'session_id', str),
    '/marks': (load_marks, 'venue_id', str),
    '/calibrations': (load_calibration, 'calibration_id', int),
    '/calibrations/current': (load_current_calibration, 'venue_id', str),
    '/issues': (load_issue, 'issue_id', int),
    '/leads': (read_lead_view, 'lead_id', int),
    '/corrections': (read_correction_result, 'request_id', str),
    '/positions': (read_current_positions, 'session_id', str),
    '/signoffs': (retrieve_signoff, 'sheet_no', str),
}

ROOM_KIND_FIELDS = {
    'step': ('delta',),
    'open_read': (),
    'submit_read': ('read_id', 'point'),
    'cancel_read': ('read_id',),
    'close': (),
}


def floor_room(db, check_id, request_id, kind, **fields):
    return handle_room_request(db, check_id, request_id, kind, **fields)


POST_ROUTES = {
    '/sample': (initialize_demo, ()),
    '/venues': (register_venue, ('venue_id', 'name')),
    '/performers': (register_performer, ('performer_id', 'name')),
    '/sessions': (register_session, ('session_id', 'venue_id', 'formation_id', 'members')),
    '/marks': (save_marks, ('venue_id', 'marks')),
    '/calibrations': (publish_calibration, ('venue_id', 'origin_mark', 'axis')),
    '/proofs': (proof_formation, ('session_id', 'calibration_id', 'positions')),
    '/issues': (issue_base, ('session_id', 'calibration_id', 'positions')),
    '/issues/republish': (reissue, ('session_id',)),
    '/leads': (issue_lead, ('session_id', 'room_id', 'issue_id', 'performer_id')),
    '/corrections': (accept_correction, ('session_id', 'lead_id', 'performer_id', 'delta', 'request_id')),
    '/actions': (record_action, ('session_id', 'kind', 'value')),
    '/withdrawals': (withdraw_turn, ('session_id', 'action_id')),
    '/signoffs': (sign_rehearsal, ('session_id', 'request_id')),
    '/floor-checks': (register_check, ('check_id', 'session_id', 'lead_id')),
    '/floor-checks/room': (floor_room, ('check_id', 'request_id', 'kind')),
    '/floor-checks/import': (import_record, ('check_id', 'record')),
    '/floor-checks/sign': (sign_floor_check, ('check_id', 'request_id')),
}

GET_ROUTES['/floor-checks'] = (read_local_status, 'check_id', str)


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise BadRequest(f'duplicate JSON key {key!r}')
        result[key] = value
    return result


def _reject_constant(value):
    raise BadRequest(f'invalid JSON constant {value}')


class RehearsalRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, message, *args):
        logging.getLogger(__name__).debug(message, *args)

    def _reply(self, status, value):
        payload = dump_json(value).encode('ascii')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _body(self):
        lengths = self.headers.get_all('Content-Length', [])
        if len(lengths) != 1:
            raise BadRequest('provide one Content-Length')
        try:
            length = int(lengths[0])
            if not 0 < length <= 1024 * 1024:
                raise BadRequest('provide a JSON body of at most 1 MiB')
            payload = self.rfile.read(length)
            if len(payload) != length:
                raise BadRequest('incomplete JSON body')
            return json.loads(payload.decode('utf-8'), object_pairs_hook=_object, parse_constant=_reject_constant)
        except (ValueError, RecursionError) as error:
            raise BadRequest('invalid JSON body') from error

    def _read_call(self, target):
        route = GET_ROUTES.get(target.path)
        if route is None:
            raise KeyError('route not found')
        handler, field, convert = route
        try:
            query = parse_qs(target.query, strict_parsing=True, keep_blank_values=True, errors='strict')
        except ValueError as error:
            raise BadRequest('invalid query string') from error
        if query.keys() != {field} or len(query[field]) != 1:
            raise ValueError(f'expected one query parameter {field}')
        return handler, {field: convert(query[field][0])}

    def _write_call(self, target):
        route = POST_ROUTES.get(target.path)
        if route is None:
            raise KeyError('route not found')
        if target.query:
            raise ValueError('POST parameters belong in the JSON body')
        handler, fields = route
        body = self._body()
        if not isinstance(body, dict):
            raise ValueError('expected a JSON object')
        if target.path == '/floor-checks/room':
            kind = body.get('kind')
            if kind not in ROOM_KIND_FIELDS:
                raise ValueError('kind must be step, open_read, submit_read, cancel_read or close')
            expected = set(fields) | set(ROOM_KIND_FIELDS[kind])
        else:
            expected = set(fields)
        if body.keys() != expected:
            raise ValueError('expected JSON fields: ' + ', '.join(sorted(expected)))
        return handler, body

    def _dispatch(self, *, write):
        try:
            target = urlsplit(self.path)
            handler, arguments = self._write_call(target) if write else self._read_call(target)
            with closing(connect(self.server.database)) as db, db:
                db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                result = handler(db, **arguments)
                dump_json(result)
        except BadRequest as error:
            self._reply(400, {'error': 'bad_request', 'message': str(error)})
        except KeyError as error:
            self._reply(404, {'error': 'not_found', 'message': str(error.args[0])})
        except Pending as pending:
            self._reply(202, pending.payload)
        except ConflictError as error:
            self._reply(409, {'error': 'conflict', 'message': str(error)})
        except ValueError as error:
            self._reply(422, {'error': 'invalid', 'message': str(error)})
        except sqlite3.Error:
            self._reply(500, {'error': 'storage_error', 'message': 'database operation failed'})
        else:
            self._reply(200, result)

    def do_GET(self):
        self._dispatch(write=False)

    def do_POST(self):
        self._dispatch(write=True)


class _RehearsalServer(ThreadingHTTPServer):
    def __init__(self, database, port):
        self.database = database
        super().__init__(('127.0.0.1', port), RehearsalRequestHandler)


def make_server(database, port=0):
    initialize_database(database)
    return _RehearsalServer(database, port)


def request_json(base, method, path, *, body=None, query=None):
    target = base + path
    if query is not None:
        target += '?' + urlencode(query)
    encoded = None if body is None else dump_json(body).encode('ascii')
    request = Request(target, data=encoded, headers={'Content-Type': 'application/json'}, method=method)
    opener = build_opener(ProxyHandler({}))
    try:
        response = opener.open(request, timeout=5)
    except HTTPError as error:
        response = error
    with response:
        return response.status, json.load(response)


def _run_demo(base):
    def call(method, path, values):
        args = {'body': values} if method == 'POST' else {'query': values}
        status, result = request_json(base, method, path, **args)
        if status != 200:
            raise RuntimeError(f'{method} {path} returned {status}: {result}')
        return result

    sample = call('POST', '/sample', {})
    session = {'session_id': 'day'}
    initial = {'lin': [1, 0], 'tang': [0, 1]}
    call('POST', '/issues', {**session, 'calibration_id': sample['calibration_id'], 'positions': initial})
    turn = call('POST', '/actions', {**session, 'kind': 'turn', 'value': 1})
    issue = call('POST', '/issues/republish', session)
    lead = call('POST', '/leads', {**session, 'room_id': 'east', 'issue_id': issue['issue_id'], 'performer_id': 'lin'})
    step = {**session, 'lead_id': lead['lead_id'], 'performer_id': 'lin', 'delta': [1, 0], 'request_id': 'demo-step'}
    accepted = call('POST', '/corrections', step)
    signed = call('POST', '/signoffs', {**session, 'request_id': 'demo-sheet'})
    call('POST', '/withdrawals', {**session, 'action_id': turn['action_id']})
    current = call('GET', '/positions', session)
    archived = call('GET', '/signoffs', {'sheet_no': signed['sheet']['sheet_no']})
    actual = current['positions']['lin']
    old_point = archived['sheet']['review']['positions']['lin']
    if actual != [1, 1] or old_point != [0, 2] or archived != signed:
        raise RuntimeError('demo positions or signed handover differ from the rehearsal plan')
    if archived['sheet']['review']['corrections'] != [accepted['correction']]:
        raise RuntimeError('signed handover lost the accepted correction origin')
    print('POINTWISE_SCENARIO ' + dump_json({
        'case_id': 'V7', 'input': {'initial': initial, 'turn': turn, 'lead': lead, 'step': step},
        'expected': [1, 1], 'actual': actual,
        'downstream_expected': [0, 2], 'downstream_actual': old_point,
        'code_paths': ['room/corrections.py', 'choreography/current.py', 'rehearsal/signoff.py', 'rehearsal/archive.py'],
        'oracle': '旧谱右移为舞台向上一步。转向有效时从 (0,1) 到 (0,2)，撤回后从 (1,0) 到 (1,1)。',
    }))


def _demo():
    with TemporaryDirectory() as directory:
        database = Path(directory) / 'demo.sqlite'
        with make_server(database) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                _run_demo(f'http://127.0.0.1:{server.server_port}')
            finally:
                server.shutdown()
                worker.join()


def main(argv=None):
    parser = argparse.ArgumentParser(description='桥南社区舞蹈排练服务')
    commands = parser.add_subparsers(dest='mode', required=True)
    serve = commands.add_parser('serve')
    serve.add_argument('--db', type=Path, required=True)
    serve.add_argument('--port', type=int, default=8765)
    commands.add_parser('demo')
    args = parser.parse_args(argv)
    if args.mode == 'demo':
        _demo()
        return 0
    if not 0 <= args.port <= 65535:
        parser.error('--port must be between 0 and 65535')
    with make_server(args.db, args.port) as server:
        print(f'LISTENING http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
