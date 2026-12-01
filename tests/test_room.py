from tests import BASE_POINTS, HttpCase


class RoomTests(HttpCase):
    def test_plain_step_and_zero_step_are_both_formal(self):
        lead = self.lead(self.base_issue())
        action = self.step_request(lead)
        first = self.post('/corrections', **action)
        after_step = self.positions()
        zero = self.post('/corrections', **self.step_request(lead, 'zero', (0, 0)))
        after_zero = self.positions()
        self.assertEqual(after_zero['corrections'], [first['correction'], zero['correction']])
        self.assertEqual(zero['correction']['lead_id'], lead['lead_id'])
        self.assertEqual(self.get('/corrections', request_id='zero'), zero)
        self.observe(
            'V3', {'request': action, 'next_delta': [0, 0]}, [2, 0], after_step['positions']['lin'],
            [2, 0], after_zero['positions']['lin'],
            ['room/corrections.py', 'room/receipts.py', 'choreography/current.py'],
            '未转领谱的局部右移沿舞台 x 轴，零步不改变落点。',
        )

    def test_bad_step_parameters_create_no_correction_or_receipt(self):
        lead = self.lead(self.base_issue())
        for index, delta in enumerate(([0, True], [0, 1.0], None, [0], [0, 0, 0], ['0', 1])):
            with self.subTest(delta=delta):
                request = self.step_request(lead, f'invalid-{index}')
                self.post('/corrections', status=422, **{**request, 'delta': delta})
                self.get('/corrections', status=404, request_id=request['request_id'])
        self.assertEqual(self.positions()['positions'], BASE_POINTS)
        self.assertEqual(self.positions()['corrections'], [])

    def test_cross_session_and_cross_performer_leads_are_rejected(self):
        calibration = self.sample()
        same_session = self.base_issue('day', calibration)
        foreign = self.lead(self.base_issue('other', calibration))
        other_performer = self.lead(same_session, 'tang')
        wrong = {**self.step_request(foreign, 'wrong-session'), 'session_id': 'day'}
        refused = self.post('/corrections', status=409, **wrong)
        self.post('/corrections', status=409, **{**self.step_request(other_performer, 'wrong-dancer'), 'performer_id': 'lin'})
        for request_id in ('wrong-session', 'wrong-dancer'):
            self.get('/corrections', status=404, request_id=request_id)
        state = self.positions()
        self.assertEqual(state['corrections'], [])
        self.assertEqual(self.positions('other')['positions'], BASE_POINTS)
        self.assertEqual(self.positions('other')['corrections'], [])
        self.observe(
            'V4', wrong, 'conflict', refused['error'], BASE_POINTS, state['positions'],
            ['room/views.py', 'room/corrections.py', 'room/receipts.py', 'choreography/current.py'],
            '对照班同一舞者有真实领谱，领谱所属班场不同，日班的两个点均保持发行点。',
        )
        accepted = self.post('/corrections', **self.step_request(self.lead(same_session), 'valid'))
        self.assertEqual(self.positions()['corrections'], [accepted['correction']])
