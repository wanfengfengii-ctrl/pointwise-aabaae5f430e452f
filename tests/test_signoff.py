import sqlite3
from contextlib import closing

from tests import HttpCase


class SignoffTests(HttpCase):
    def test_fixed_signed_snapshot_and_receipt_after_reopen(self):
        lead = self.lead(self.base_issue())
        step = self.post('/corrections', **self.step_request(lead))
        first = self.post('/signoffs', session_id='day', request_id='before')
        review = first['sheet']['review']
        self.assertEqual(review['positions']['lin'], [2, 0])
        self.assertEqual(review['corrections'], [step['correction']])
        self.post('/actions', session_id='day', kind='translate', value=[0, 1])
        tangent = self.lead(self.get('/issues', issue_id=lead['issue_id']), 'tang')
        second_step = self.post('/corrections', **self.step_request(tangent, 'new', (1, 0)))
        self.service.restart()
        live = self.positions()
        self.assertEqual(live['positions'], {'lin': [2, 1], 'tang': [1, 2]})
        self.assertEqual(live['corrections'], [step['correction'], second_step['correction']])
        archived = self.get('/signoffs', sheet_no=first['sheet']['sheet_no'])
        self.assertEqual(archived, first)
        self.assertEqual(self.post('/signoffs', session_id='day', request_id='before'), archived)
        self.post('/signoffs', status=409, session_id='other', request_id='before')
        self.get('/signoffs', status=404, sheet_no='RS-999')
        self.observe(
            'V7', {'first_step': step['correction'], 'subsequent_translation': [0, 1]},
            [2, 1], live['positions']['lin'], [2, 0], archived['sheet']['review']['positions']['lin'],
            ['choreography/current.py', 'rehearsal/review.py', 'rehearsal/signoff.py', 'rehearsal/archive.py'],
            '签出时 (1,0) 加现场一步为 (2,0)，之后台面平移仅体现在当前点。',
        )

    def test_review_uses_pinned_calibration_and_refuses_unusable_actual_point(self):
        base = self.base_issue()
        original = self.post('/signoffs', session_id='day', request_id='valid')
        self.post('/marks', venue_id='bridge-south', marks={'filled-hole': [2, 2]})
        updated = self.post('/calibrations', venue_id='bridge-south', origin_mark='origin', axis=0)
        self.assertIn([2, 2], updated['grid']['points'])
        lead = self.lead(base)
        step = self.post('/corrections', **self.step_request(lead, 'to-hole', (1, 2)))
        self.assertEqual(self.positions()['positions']['lin'], [2, 2])
        self.assertEqual(self.get('/corrections', request_id='to-hole'), step)
        failure = self.post('/signoffs', status=422, session_id='day', request_id='retryable')
        self.assertIn('lin at (2, 2)', failure['message'])
        self.get('/signoffs', status=404, sheet_no='RS-2')
        self.post('/corrections', **self.step_request(lead, 'back', (0, -1)))
        later = self.post('/signoffs', session_id='day', request_id='retryable')
        self.assertEqual(later['sheet']['review']['calibration_id'], base['calibration_id'])
        self.assertEqual(later['sheet']['review']['positions']['lin'], [2, 1])
        self.assertEqual(self.get('/signoffs', sheet_no=original['sheet']['sheet_no']), original)

    def test_signoff_write_failure_rolls_back_run_sheet_index_and_receipt(self):
        self.base_issue()
        original = self.post('/signoffs', session_id='day', request_id='original')
        expected_no = f"RS-{original['sheet']['run_id'] + 1}"
        with closing(sqlite3.connect(self.service.db)) as db, db:
            db.execute('''
                CREATE TRIGGER fail_signoff_close BEFORE UPDATE OF state ON rehearsal_runs
                WHEN NEW.state = 'signed'
                BEGIN
                    SELECT RAISE(ABORT, 'test local write failure');
                END
            ''')
        failure = self.post('/signoffs', status=500, session_id='day', request_id='failed')
        self.service.restart()
        missing = self.get('/signoffs', status=404, sheet_no=expected_no)
        self.assertEqual(self.get('/signoffs', sheet_no=original['sheet']['sheet_no']), original)
        self.assertEqual(self.post('/signoffs', session_id='day', request_id='original'), original)
        with closing(sqlite3.connect(self.service.db)) as db, db:
            for table in ('rehearsal_runs', 'signed_sheets', 'sheet_archive', 'signoff_receipts'):
                with self.subTest(table=table):
                    self.assertEqual(db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0], 1)
            requests = db.execute('SELECT request_id FROM signoff_receipts ORDER BY request_id').fetchall()
            self.assertEqual(requests, [('original',)])
            db.execute('DROP TRIGGER fail_signoff_close')
        self.observe(
            'V8', {'failed_request_id': 'failed', 'attempted_sheet_no': expected_no, 'failure': 'run close write'},
            'storage_error', failure['error'], 'not_found', missing['error'],
            ['rehearsal/runs.py', 'rehearsal/signoff.py', 'rehearsal/archive.py', 'rehearsal/http.py'],
            'SQLite 在收口写入拒绝本次事务，之前已提交的单可查，本次号在重开后不可查。',
        )
        retry = self.post('/signoffs', session_id='day', request_id='failed')
        self.assertEqual(retry['sheet']['sheet_no'], expected_no)
        self.assertEqual(self.get('/signoffs', sheet_no=expected_no), retry)
