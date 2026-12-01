from tests import BASE_POINTS, HttpCase


class WithdrawalTests(HttpCase):
    def turned_lead(self):
        self.base_issue()
        turn = self.turn()
        practice = self.post('/issues/republish', session_id='day')
        view = self.lead(practice)
        self.assertEqual((view['position'], view['axis']), ([0, 1], 1))
        return turn, view

    def test_withdrawal_preserves_independent_translation_and_signed_handover(self):
        turn, view = self.turned_lead()
        step = self.step_request(view)
        correction = self.post('/corrections', **step)
        signed = self.post('/signoffs', session_id='day', request_id='before')
        self.assertEqual(signed['sheet']['review']['positions']['lin'], [0, 2])
        shift = self.post('/actions', session_id='day', kind='translate', value=[2, 0])
        withdrawal = self.withdraw(turn)
        current = self.positions()
        self.assertEqual(current['revision'], shift['revision'] + 1)
        self.assertEqual(current['revision'], withdrawal['revision'])
        self.assertEqual(current['axis'], 0)
        self.assertEqual(current['positions']['tang'], [2, 1])
        self.assertEqual(current['corrections'], [correction['correction']])
        reissue = self.post('/issues/republish', session_id='day')
        self.assertEqual(reissue['positions']['lin'], [3, 0])
        self.assertEqual(self.positions(), current)
        after = self.post('/signoffs', session_id='day', request_id='after')
        archived = self.get('/signoffs', sheet_no=signed['sheet']['sheet_no'])
        self.assertEqual(archived, signed)
        self.observe(
            'V5', {'turn': turn, 'step': step, 'translation': shift, 'withdrawal': withdrawal},
            [3, 1], current['positions']['lin'], [3, 1], after['sheet']['review']['positions']['lin'],
            ['choreography/changes.py', 'choreography/effects.py', 'choreography/current.py', 'rehearsal/review.py'],
            '撤回后以 (1,0) 为基准，保留舞台平移 (2,0) 和从转后谱解释的舞台步移 (0,1)。',
        )

    def test_arrival_orders_and_request_replay_after_restart(self):
        turn, lead = self.turned_lead()
        request = self.step_request(lead)
        original = self.post('/corrections', **request)
        before = self.post('/signoffs', session_id='day', request_id='old-sheet')
        self.withdraw(turn)
        self.service.restart()
        self.assertEqual(self.post('/corrections', **request), original)
        self.assertEqual(self.get('/signoffs', sheet_no=before['sheet']['sheet_no']), before)
        self.assertEqual(before['sheet']['review']['positions']['lin'], [0, 2])
        early = self.positions()
        self.service.stop()

        self.service = self.new_service()
        turn, lead = self.turned_lead()
        late_request = self.step_request(lead)
        self.assertEqual(late_request, request)
        self.withdraw(turn)
        fresh_issue = self.post('/issues/republish', session_id='day')
        fresh_lead = self.lead(fresh_issue)
        late_receipt = self.post('/corrections', **late_request)
        self.service.restart()
        late = self.positions()
        self.assertEqual(early, late)
        self.assertEqual(self.post('/corrections', **late_request), late_receipt)
        self.assertEqual(self.get('/corrections', request_id='step'), late_receipt)
        self.post('/corrections', status=409, **{**late_request, 'delta': [2, 0]})
        self.post('/corrections', status=409, **{**late_request, 'lead_id': fresh_lead['lead_id']})
        self.assertEqual(self.positions(), late)
        signed = self.post('/signoffs', session_id='day', request_id='late-sheet')
        self.assertEqual(signed['sheet']['review']['corrections'], [late_receipt['correction']])
        self.observe(
            'V6', {'same_request': request, 'arrival_orders': ['step_then_withdraw', 'withdraw_then_step']},
            [[1, 1], [1, 1]], [early['positions']['lin'], late['positions']['lin']],
            [1, 1], signed['sheet']['review']['positions']['lin'],
            ['room/corrections.py', 'room/receipts.py', 'room/views.py', 'choreography/current.py', 'rehearsal/review.py'],
            '两库各保留一笔旧谱右移，该右移相对舞台为 (0,1)，撤回后正式点均为 (1,0)。',
        )

    def test_identical_local_steps_on_two_frozen_axes_have_different_effects(self):
        for use_old, expected in ((True, [1, 1]), (False, [2, 0])):
            with self.subTest(use_old=use_old):
                if not use_old:
                    self.service.stop()
                    self.service = self.new_service()
                turn, old = self.turned_lead()
                self.withdraw(turn)
                new = self.lead(self.post('/issues/republish', session_id='day'))
                self.assertEqual(new['axis'], 0)
                self.assertEqual(self.get('/leads', lead_id=old['lead_id'])['axis'], 1)
                lead = old if use_old else new
                accepted = self.post('/corrections', **self.step_request(lead))
                self.assertEqual(accepted['correction']['lead_id'], lead['lead_id'])
                current = self.positions()
                self.assertEqual(current['positions']['lin'], expected)
                self.assertEqual(current['corrections'], [accepted['correction']])

    def test_withdraw_target_and_noncommuting_actions(self):
        calibration = self.sample()
        self.base_issue('day', calibration)
        self.base_issue('other', calibration)
        foreign_turn = self.turn('other')
        shift = self.post('/actions', session_id='day', kind='translate', value=[1, 0])
        turn = self.turn()
        start = self.positions()
        self.assertEqual(start['positions'], {'lin': [0, 2], 'tang': [-1, 1]})
        for target in (999, foreign_turn['action_id'], shift['action_id']):
            self.post('/withdrawals', status=404, session_id='day', action_id=target)
        self.post('/actions', status=422, session_id='day', kind='turn', value=2)
        self.assertEqual(self.positions(), start)
        self.withdraw(turn)
        after = self.positions()
        self.assertEqual(after['positions'], {'lin': [2, 0], 'tang': [1, 1]})
        self.post('/withdrawals', status=409, session_id='day', action_id=turn['action_id'])
        self.assertEqual(self.positions(), after)
        self.assertNotEqual(self.positions('other')['positions'], BASE_POINTS)
