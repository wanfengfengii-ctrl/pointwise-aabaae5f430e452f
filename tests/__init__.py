"""HTTP test fixtures that own their server process and temporary database."""

import json
import queue
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from rehearsal.http import request_json


ROOT = Path(__file__).resolve().parent.parent
BASE_POINTS = {'lin': [1, 0], 'tang': [0, 1]}


class LocalService:
    def __init__(self):
        self.directory = TemporaryDirectory()
        self.db = Path(self.directory.name) / 'rehearsal.sqlite'
        self.process = None
        self.base = None

    def start(self):
        if self.process is not None:
            raise RuntimeError('test service is already running')
        self.process = subprocess.Popen(
            [sys.executable, '-B', '-m', 'rehearsal.http', 'serve', '--db', str(self.db), '--port', '0'],
            cwd=ROOT, stdout=subprocess.PIPE, text=True, encoding='utf-8',
        )
        ready = queue.Queue(maxsize=1)
        reader = threading.Thread(target=lambda stream: ready.put(stream.readline()), args=(self.process.stdout,), daemon=True)
        reader.start()
        try:
            line = ready.get(timeout=10).strip()
        except queue.Empty as error:
            self.stop()
            raise RuntimeError('service readiness timed out') from error
        if not line.startswith('LISTENING http://127.0.0.1:'):
            self.stop()
            raise RuntimeError(f'no loopback readiness line: {line!r}')
        self.base = line.split(' ', 1)[1]

    def stop(self):
        if self.process is None:
            return
        process = self.process
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        process.stdout.close()
        self.process = None
        self.base = None

    def restart(self):
        self.stop()
        self.start()

    def close(self):
        self.stop()
        self.directory.cleanup()


class HttpCase(unittest.TestCase):
    def setUp(self):
        self.service = self.new_service()

    def new_service(self):
        service = LocalService()
        self.addCleanup(service.close)
        service.start()
        return service

    def post(self, path, status=200, **values):
        actual, result = request_json(self.service.base, 'POST', path, body=values)
        self.assertEqual(actual, status, (path, values, result))
        return result

    def get(self, path, status=200, **values):
        actual, result = request_json(self.service.base, 'GET', path, query=values)
        self.assertEqual(actual, status, (path, values, result))
        return result

    def sample(self):
        return self.post('/sample')['calibration_id']

    def base_issue(self, session_id='day', calibration_id=None):
        if calibration_id is None:
            calibration_id = self.sample()
        return self.post('/issues', session_id=session_id, calibration_id=calibration_id, positions=BASE_POINTS)

    def lead(self, issue, performer_id='lin', room_id='east'):
        return self.post(
            '/leads', session_id=issue['session_id'], room_id=room_id,
            issue_id=issue['issue_id'], performer_id=performer_id,
        )

    def step_request(self, lead, request_id='step', delta=(1, 0)):
        return {
            'session_id': lead['session_id'], 'lead_id': lead['lead_id'],
            'performer_id': lead['performer_id'], 'delta': list(delta), 'request_id': request_id,
        }

    def turn(self, session_id='day', value=1):
        return self.post('/actions', session_id=session_id, kind='turn', value=value)

    def withdraw(self, turn):
        return self.post('/withdrawals', session_id=turn['session_id'], action_id=turn['action_id'])

    def positions(self, session_id='day'):
        return self.get('/positions', session_id=session_id)

    def observe(self, case_id, input_value, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
        self.assertEqual(actual, expected)
        self.assertEqual(downstream_actual, downstream_expected)
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': case_id, 'input': input_value, 'expected': expected, 'actual': actual,
            'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
            'code_paths': code_paths, 'oracle': oracle,
        }, ensure_ascii=True, sort_keys=True, separators=(',', ':')))
