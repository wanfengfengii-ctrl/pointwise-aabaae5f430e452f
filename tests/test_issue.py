from tests import BASE_POINTS, HttpCase


class IssueTests(HttpCase):
    def test_frozen_issue_and_real_room_binding(self):
        calibration = self.sample()
        issue = self.base_issue(calibration_id=calibration)
        lead = self.lead(issue)
        new_cal = self.post('/calibrations', venue_id='bridge-south', origin_mark='origin', axis=1)
        later = self.lead(issue)
        self.assertNotEqual(later['lead_id'], lead['lead_id'])
        self.assertNotEqual(calibration, new_cal['calibration_id'])
        self.assertEqual(self.get('/calibrations', calibration_id=calibration)['axis'], 0)
        self.assertEqual(self.get('/leads', lead_id=lead['lead_id']), lead)
        self.assertEqual(later['calibration_id'], calibration)
        self.post('/leads', status=409, session_id='other', room_id='east', issue_id=issue['issue_id'], performer_id='lin')
        self.post('/leads', status=409, session_id='day', room_id='east', issue_id=issue['issue_id'], performer_id='absent')
        self.get('/leads', status=404, lead_id=later['lead_id'] + 1)
        self.observe(
            'V1', {'issue': issue, 'new_axis': 1}, {'position': [1, 0], 'axis': 0},
            {key: lead[key] for key in ('position', 'axis')}, [1, 0, 0], [*later['position'], later['axis']],
            ['choreography/proof.py', 'choreography/issues.py', 'room/assignment.py', 'room/views.py'],
            '轴向为 0 的发行保存林青 (1,0)，后发布标定不改变同一老发行。',
        )

    def test_initialize_preserves_teacher_edits_and_frozen_grids(self):
        original_id = self.sample()
        original_issue = self.base_issue(calibration_id=original_id)
        self.post('/marks', venue_id='bridge-south', marks={'edge': [5, 4], 'teacher': [6, 4]})
        updated = self.post('/calibrations', venue_id='bridge-south', origin_mark='origin', axis=0)
        self.service.restart()
        sample = self.post('/sample')
        self.assertEqual(sample['calibration_id'], updated['calibration_id'])
        self.assertEqual([session['members'] for session in sample['sessions']], [['lin', 'tang'], ['lin', 'tang']])
        marks = self.get('/marks', venue_id='bridge-south')
        self.assertEqual(marks['edge']['point'], [5, 4])
        self.assertEqual(marks['teacher']['point'], [6, 4])
        old_grid = self.get('/calibrations', calibration_id=original_id)['grid']['points']
        new_grid = self.get('/calibrations', calibration_id=updated['calibration_id'])['grid']['points']
        self.assertIn([4, 4], old_grid)
        self.assertNotIn([5, 4], old_grid)
        self.assertNotIn([4, 4], new_grid)
        self.assertIn([5, 4], new_grid)
        self.assertEqual(self.get('/issues', issue_id=original_issue['issue_id']), original_issue)
        self.assertEqual(self.lead(original_issue)['position'], [1, 0])

    def test_initialize_fills_missing_records_without_replacing_existing_roster(self):
        self.post('/venues', venue_id='bridge-south', name='教师所在馆')
        self.post('/performers', performer_id='lin', name='原登记')
        self.post('/sessions', session_id='day', venue_id='bridge-south', formation_id='day-formation', members=['lin'])
        self.post('/marks', venue_id='bridge-south', marks={'edge': [5, 4]})
        sample = self.post('/sample')
        self.assertEqual(sample['venue']['name'], '教师所在馆')
        self.assertEqual(sample['sessions'][0]['members'], ['lin'])
        self.assertEqual(sample['sessions'][1]['members'], ['lin', 'tang'])
        self.assertEqual(self.get('/performers', performer_id='lin')['name'], '原登记')
        marks = self.get('/marks', venue_id='bridge-south')
        self.assertEqual(marks['edge']['point'], [5, 4])
        self.assertEqual(marks['origin']['point'], [0, 0])

    def test_roster_conflicts_leave_no_partial_registration(self):
        self.post('/venues', venue_id='east', name='东馆')
        for performer in ('p1', 'p2'):
            self.post('/performers', performer_id=performer, name='小林')
        request = {'session_id': 'new', 'venue_id': 'east', 'formation_id': 'new-roster'}
        self.post('/sessions', status=409, **request, members=['p1', 'p1'])
        self.post('/sessions', status=409, **{**request, 'venue_id': 'absent'}, members=['p1'])
        self.post('/sessions', status=409, **request, members=['p1', 'missing'])
        self.get('/sessions', status=404, session_id='new')
        session = self.post('/sessions', **request, members=['p2', 'p1'])
        self.assertEqual(session['members'], ['p2', 'p1'])
        self.assertEqual(self.get('/sessions', session_id='new'), session)
        self.post('/sessions', status=409, **{**request, 'session_id': 'another'}, members=['p1', 'p2'])
        self.get('/sessions', status=404, session_id='another')

    def test_calibration_needs_complete_marks_and_freezes_nonzero_origin(self):
        self.post('/venues', venue_id='survey', name='新场地')
        self.post('/marks', venue_id='survey', marks={'origin': [10, 20]})
        request = {'venue_id': 'survey', 'origin_mark': 'origin', 'axis': 1}
        self.post('/calibrations', status=422, **request)
        self.get('/calibrations/current', status=404, venue_id='survey')
        self.post('/marks', venue_id='survey', marks={'east': [11, 20], 'north': [10, 21]})
        valid = self.post('/calibrations', **request)
        self.assertEqual(valid['origin'], [10, 20])
        self.assertEqual(valid['grid']['points'], [[9, 20], [10, 20], [10, 21]])
        self.post('/calibrations', status=422, **{**request, 'axis': True})
        self.post('/calibrations', status=422, **{**request, 'origin_mark': 'missing'})
        self.post('/marks', status=422, venue_id='survey', marks={'another': [12, 20], 'east': [None, 20]})
        self.assertNotIn('another', self.get('/marks', venue_id='survey'))
        self.assertEqual(self.get('/calibrations/current', venue_id='survey'), valid)
        self.post('/performers', performer_id='dancer', name='周宁')
        self.post('/sessions', session_id='survey-day', venue_id='survey', formation_id='survey-dance', members=['dancer'])
        issue = self.post('/issues', session_id='survey-day', calibration_id=valid['calibration_id'], positions={'dancer': [10, 21]})
        lead = self.lead(issue, performer_id='dancer')
        self.post('/corrections', **self.step_request(lead, delta=(0, 1)))
        self.turn('survey-day')
        self.assertEqual(self.positions('survey-day')['positions']['dancer'], [8, 20])

    def test_grid_hole_and_invalid_positions_cannot_issue_or_be_claimed(self):
        calibration = self.sample()
        valid = self.base_issue('other', calibration)
        request = {'session_id': 'day', 'calibration_id': calibration}
        for position in ([2, 2], [99, 0], [True, 0], [1.25, 0], None):
            with self.subTest(position=position):
                positions = {**BASE_POINTS, 'lin': position}
                result = self.post('/issues', status=422, **request, positions=positions)
                self.assertEqual(result['error'], 'invalid')
        self.post('/proofs', status=422, **request, positions={'lin': [1, 0]})
        self.post('/proofs', status=422, **request, positions={**BASE_POINTS, 'absent': [0, 0]})
        next_issue = valid['issue_id'] + 1
        missing = self.get('/issues', status=404, issue_id=next_issue)
        missing_lead = self.post('/leads', status=404, session_id='day', room_id='east', issue_id=next_issue, performer_id='lin')
        self.assertEqual(self.lead(valid)['position'], [1, 0])
        proof = self.post('/proofs', **request, positions=BASE_POINTS)
        self.assertEqual(proof['positions'], BASE_POINTS)
        self.get('/issues', status=404, issue_id=next_issue)
        self.observe(
            'V2', {'missing_grid_point': [2, 2], 'candidate_issue_id': next_issue},
            'not_found', missing['error'], 'not_found', missing_lead['error'],
            ['floor/grid.py', 'floor/clearance.py', 'choreography/proof.py', 'choreography/issues.py', 'room/assignment.py'],
            '样例踩点明确留空 (2,2)，外接范围仍覆盖该点。失败校样没有可领发行。',
        )

    def test_empty_formation_cannot_issue(self):
        calibration = self.sample()
        self.post('/sessions', session_id='empty', venue_id='bridge-south', formation_id='empty-roster', members=[])
        self.post('/issues', status=422, session_id='empty', calibration_id=calibration, positions={})
        self.get('/positions', status=404, session_id='empty')
