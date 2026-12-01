import unittest

from rehearsal.http import request_json
from tests import HttpCase, LocalService


class DeskCase(unittest.TestCase):
    """Both ends already own the same frozen lead in their own local database."""

    def setUp(self):
        self.room = self.new_service()
        self.desk = self.new_service()
        sample = self.peer(self.room, 'POST', '/sample')
        issue = self.peer(
            self.room, 'POST', '/issues', session_id='day', calibration_id=sample['calibration_id'],
            positions={'lin': [1, 0], 'tang': [0, 1]},
        )
        self.lead = self.peer(
            self.room, 'POST', '/leads', session_id='day', room_id='east', issue_id=issue['issue_id'],
            performer_id='lin',
        )
        desk_sample = self.peer(self.desk, 'POST', '/sample')
        desk_issue = self.peer(
            self.desk, 'POST', '/issues', session_id='day', calibration_id=desk_sample['calibration_id'],
            positions={'lin': [1, 0], 'tang': [0, 1]},
        )
        desk_lead = self.peer(
            self.desk, 'POST', '/leads', session_id='day', room_id='east',
            issue_id=desk_issue['issue_id'], performer_id='lin',
        )
        self.assertEqual(desk_lead, self.lead)
        self.records = {}
        self.registration = {'check_id': 'check-1', 'session_id': 'day', 'lead_id': self.lead['lead_id']}
        self.peer(self.room, 'POST', '/floor-checks', **self.registration)
        self.peer(self.desk, 'POST', '/floor-checks', **self.registration)

    def new_service(self):
        service = LocalService()
        self.addCleanup(service.close)
        service.start()
        return service

    def peer(self, service, method, path, status=200, **fields):
        options = {'body': fields} if method == 'POST' else {'query': fields}
        actual, result = request_json(service.base, method, path, **options)
        self.assertEqual(actual, status, (path, fields, result))
        return result

    def room_call(self, request_id, kind, status=200, **fields):
        actual, result = request_json(
            self.room.base, 'POST', '/floor-checks/room',
            body={'check_id': 'check-1', 'request_id': request_id, 'kind': kind, **fields},
        )
        self.assertEqual(actual, status, result)
        if status not in (200, 202):
            return result
        self.assertEqual(result['request_id'], request_id)
        if status == 200 and result['record'] is not None:
            self.records[request_id] = result['record']
        return result['record']

    def desk_call(self, method, path, status=200, check_id='check-1', **fields):
        if path.startswith('/floor-checks'):
            fields['check_id'] = check_id
        options = {'body': fields} if method == 'POST' else {'query': fields}
        actual, result = request_json(self.desk.base, method, path, **options)
        self.assertEqual(actual, status, (path, fields, result))
        return result

    def delivered(self):
        return dict(self.records)

    def run_scene(self):
        """A, open the read, submit [1,1], B right one step, close."""
        self.room_call('A', 'step', delta=[1, 0])
        self.room_call('look', 'open_read')
        reading = self.room_call('reading', 'submit_read', read_id='look', point=[1, 1])
        self.room_call('B', 'step', delta=[1, 0])
        closing = self.room_call('end', 'close')
        self.assertEqual(reading['seq'], 1)
        self.assertEqual(closing['seq'], 2)
        return reading, closing


class FloorCheckTests(DeskCase):
    def test_desk_signs_suffix_after_late_prefix(self):
        self.run_scene()
        records = self.delivered()
        # The desk receives closing and the reading first, and still cannot sign yet.
        self.desk_call('POST', '/floor-checks/import', record=records['end'])
        self.desk_call('POST', '/floor-checks/import', record=records['reading'])
        status = self.desk_call('GET', '/floor-checks', check_id='check-1')
        self.assertEqual(status['last_seq'], 2)
        self.assertEqual(status['missing'], [2])
        self.assertEqual(status['sheet_no'], None)
        pending_status, pending = request_json(
            self.desk.base, 'POST', '/floor-checks/sign', body={'check_id': 'check-1', 'request_id': 'sheet'},
        )
        self.assertEqual(pending_status, 202)
        self.assertEqual(pending['missing'], [2])
        self.desk_call('POST', '/floor-checks/import', record=records['B'])
        signed = self.desk_call('POST', '/floor-checks/sign', check_id='check-1', request_id='sheet')
        review = signed['sheet']['review']
        self.assertEqual(review['positions'], {'lin': [2, 1], 'tang': [0, 1]})
        self.assertEqual(
            review['floor_check'],
            {'check_id': 'check-1', 'reading_id': 'reading', 'point': [1, 1], 'cutoff_seq': 1,
             'last_seq': 2, 'step_ids': ['B']},
        )
        self.assertEqual(self.desk_call('POST', '/floor-checks/sign', check_id='check-1', request_id='sheet'), signed)
        # A late prefix is accepted and the sheet stays exactly as signed.
        self.desk_call('POST', '/floor-checks/import', record=records['A'])
        self.assertEqual(self.desk_call('GET', '/floor-checks', check_id='check-1')['sheet_no'],
                         signed['sheet']['sheet_no'])
        archived = self.desk_call('GET', '/signoffs', sheet_no=signed['sheet']['sheet_no'])
        self.assertEqual(archived, signed)

    def test_room_is_complete_without_the_desk_and_survives_offline(self):
        self.run_scene()
        self.desk.stop()
        status = self.peer(self.room, 'GET', '/floor-checks', check_id='check-1')
        records = self.delivered()
        self.assertEqual(status['reading'], records['reading'])
        self.assertEqual(status['last_seq'], 2)
        self.assertEqual(status['missing'], [])
        self.assertEqual(status['sheet_no'], None)
        # The desk opens its own copy later and signs from what it received.
        self.desk.start()
        for record in records.values():
            self.desk_call('POST', '/floor-checks/import', record=record)
        signed = self.desk_call('POST', '/floor-checks/sign', check_id='check-1', request_id='sheet')
        self.assertEqual(signed['sheet']['review']['positions']['lin'], [2, 1])

    def test_one_segment_per_session_and_fixed_binding(self):
        again = self.peer(self.room, 'POST', '/floor-checks', **self.registration)
        self.assertEqual(again, {'check_id': 'check-1', 'policy': 'wait'})
        self.peer(self.room, 'POST', '/floor-checks', status=409,
                  check_id='other-check', session_id='day', lead_id=self.lead['lead_id'])
        self.peer(self.room, 'POST', '/floor-checks', status=409,
                  **{**self.registration, 'session_id': 'other'})

    def test_step_during_open_read_defers_or_voids_the_reading(self):
        self.room_call('A', 'step', delta=[1, 0])
        self.room_call('look', 'open_read')
        pending = self.peer(self.room, 'POST', '/floor-checks/room', status=202,
                            check_id='check-1', request_id='mid', kind='step', delta=[0, 0])
        self.assertIsNone(pending['record'])
        self.assertEqual(pending['policy'], 'wait')
        # Nothing moved, so the read is still good and the deferred step can be retried.
        reading = self.room_call('reading', 'submit_read', read_id='look', point=[1, 1])
        self.assertEqual(reading['seq'], 1)
        stepped = self.room_call('mid', 'step', delta=[0, 0])
        self.assertEqual(stepped['seq'], 2)
        # A segment absorbs one reading, and an open read keeps its window closed.
        self.room_call('look2', 'open_read', status=409)

    def test_a_cancelled_read_can_be_opened_again(self):
        self.room_call('A', 'step', delta=[1, 0])
        self.room_call('look', 'open_read')
        self.room_call('cancel', 'cancel_read', read_id='look')
        self.assertIsNone(self.room_call('cancel', 'cancel_read', read_id='look'))
        self.room_call('cancel2', 'cancel_read', status=409, read_id='look')
        self.room_call('reading', 'submit_read', status=409, read_id='look', point=[1, 1])
        self.room_call('look2', 'open_read')
        reading = self.room_call('reading', 'submit_read', read_id='look2', point=[1, 1])
        self.assertEqual(reading['seq'], 1)

    def test_close_needs_a_reading_and_freezes_the_last_step(self):
        self.room_call('A', 'step', delta=[1, 0])
        self.room_call('end', 'close', status=409)
        self.room_call('look', 'open_read')
        self.room_call('reading', 'submit_read', read_id='look', point=[1, 1])
        self.room_call('end', 'close')
        self.room_call('B', 'step', delta=[1, 0], status=409)
        self.room_call('look4', 'open_read', status=409)

    def test_room_request_replay_and_foreign_originals(self):
        first = self.room_call('A', 'step', delta=[1, 0])
        self.assertEqual(self.room_call('A', 'step', delta=[1, 0]), first)
        self.room_call('A', 'step', status=409, delta=[0, 1])
        records = self.delivered()
        self.desk_call('POST', '/floor-checks/import', record=records['A'])
        self.desk_call('POST', '/floor-checks/import', record=records['A'])
        self.desk_call('POST', '/floor-checks/import', status=409, record={**records['A'], 'seq': 2})
        foreign = {**records['A'], 'check_id': 'absent'}
        self.desk_call('POST', '/floor-checks/import', status=409, record=foreign)
        forged = {**records['A'], 'delta': [0, 1]}
        self.desk_call('POST', '/floor-checks/import', status=409, record=forged)
        tampered = {**records['A'], 'room_id': 'west'}
        self.desk_call('POST', '/floor-checks/import', status=409, record=tampered)
        self.desk_call('POST', '/floor-checks/import', status=422, record={**records['A'], 'delta': [1]})

    def test_ordinary_entries_refuse_the_selected_segment(self):
        request = {
            'session_id': 'day', 'lead_id': self.lead['lead_id'], 'performer_id': 'lin',
            'delta': [1, 0], 'request_id': 'ordinary-step',
        }
        self.peer(self.room, 'POST', '/corrections', status=409, **request)
        self.peer(self.desk, 'POST', '/signoffs', status=409, session_id='day', request_id='ordinary-sheet')
        # A different performer keeps the ordinary entry.
        other = self.peer(
            self.room, 'POST', '/leads', session_id='day', room_id='west',
            issue_id=self.lead['issue_id'], performer_id='tang',
        )
        accepted = self.peer(self.room, 'POST', '/corrections', **{
            **request, 'performer_id': 'tang', 'lead_id': other['lead_id'], 'request_id': 'tang-step',
        })
        self.assertEqual(accepted['correction']['performer_id'], 'tang')
        # Old ordinary receipts still replay.
        self.assertEqual(self.peer(self.room, 'POST', '/corrections', **{
            **request, 'performer_id': 'tang', 'lead_id': other['lead_id'], 'request_id': 'tang-step',
        }), accepted)

    def test_signed_point_continues_from_the_read_on_the_original_lead_axis(self):
        turn = self.peer(self.room, 'POST', '/actions', session_id='day', kind='turn', value=1)
        republished = self.peer(self.room, 'POST', '/issues/republish', session_id='day')
        turned = self.peer(self.room, 'POST', '/leads', session_id='day', room_id='east',
                           issue_id=republished['issue_id'], performer_id='lin')
        self.assertEqual(turned['axis'], 1)
        # The check stays on its original frozen lead, which is the unturned one.
        self.assertEqual(self.peer(self.room, 'GET', '/leads', lead_id=self.lead['lead_id'])['axis'], 0)
        self.room_call('A', 'step', delta=[1, 0])
        self.room_call('look', 'open_read')
        self.room_call('reading', 'submit_read', read_id='look', point=[1, 1])
        self.room_call('B', 'step', delta=[1, 0])
        self.room_call('end', 'close')
        for record in self.delivered().values():
            self.desk_call('POST', '/floor-checks/import', record=record)
        signed = self.desk_call('POST', '/floor-checks/sign', check_id='check-1', request_id='sheet')
        self.assertEqual(signed['sheet']['review']['positions']['lin'], [2, 1])
        self.peer(self.room, 'POST', '/withdrawals', session_id='day', action_id=turn['action_id'])

    def test_signing_fails_on_an_unusable_reported_point_and_leaves_no_sheet(self):
        self.room_call('look', 'open_read')
        self.room_call('reading', 'submit_read', read_id='look', point=[1, 1])
        self.room_call('end', 'close')
        records = self.delivered()
        records['reading'] = {**records['reading'], 'point': [2, 2]}
        for record in records.values():
            self.desk_call('POST', '/floor-checks/import', record=record)
        self.desk_call('POST', '/floor-checks/sign', status=422, check_id='check-1', request_id='sheet')
        status = self.desk_call('GET', '/floor-checks', check_id='check-1')
        self.assertIsNone(status['sheet_no'])
        self.desk_call('POST', '/floor-checks/sign', status=404, check_id='absent', request_id='sheet')
