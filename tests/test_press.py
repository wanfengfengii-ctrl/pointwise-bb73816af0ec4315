from concurrent.futures import ThreadPoolExecutor

from tests.fixtures import PressStep, StationCase, scenario


class PressTests(StationCase):
    def test_v3_actual_order(self):
        proof_id, fronts = self.start_batch()
        bad = self.front(proof_id, 2, mark='outside', expected_status=400)
        self.assertEqual(bad['error'], 'position_outside_proof')
        self.get(self.press, '/front-impressions/3', 404)
        load = self.load(proof_id, list(reversed(fronts)))
        self.assertEqual(load['evidence']['orders'], [fronts])
        first = self.back(proof_id, 'first')
        self.assertEqual((first['sequence'], first['back'], first['possible_origins']), (1, 'X', ['A']))
        self.assertEqual(self.get(self.press, '/tray')['evidence']['orders'], [[fronts[1]]])
        second = self.back(proof_id, 'second')
        self.assertEqual((second['sequence'], second['back'], second['possible_origins']), (2, 'Y', ['B']))
        self.assertEqual(self.get(self.press, '/tray')['evidence']['orders'], [[]])
        self.assertEqual([(row['sequence'], row['back']) for row in self.ledger()], [(1, 'X'), (2, 'Y')])

    def test_v3_replay_after_restart(self):
        proof_id, fronts = self.start_batch()
        self.load(proof_id, fronts)
        self.back(proof_id, 'first')
        second = self.back(proof_id, 'second')
        other_id = self.publish('Y', 'X')['proof_id']
        before = self.ledger()
        self.restart()
        self.assertEqual(self.get(self.press, '/receipts/second'), second)
        self.assertEqual(self.back(proof_id, 'second'), second)
        self.assertEqual(self.back(other_id, 'second', 409), {'error': 'request_parameters_changed'})
        self.assertEqual(self.back(proof_id, 'empty')['reason'], 'no_top')
        self.assertEqual(self.ledger(), before)
        self.assertEqual(self.get(self.press, '/tray')['evidence']['orders'], [[]])

    def test_v4_load_unchanged(self):
        proof_id, fronts = self.start_batch()
        loaded = self.load(proof_id, fronts)
        observed = self.observe(loaded['load_id'], {'code': self.sample['marks'][0]})
        waste = self.front(proof_id, 1, mark='waste')['front_id']
        reason = {'reason': '墨色污损'}
        spoiled = self.post(self.press, f'/front-impressions/{waste}/spoil', reason, 200)
        self.assertEqual(spoiled['spoiled_reason'], reason['reason'])
        self.assertEqual(self.load(proof_id, [fronts[0], waste], expected_status=409), {'error': 'spoiled_load'})
        other_batch = self.front(proof_id, 1, batch='evening')['front_id']
        self.assertEqual(self.load(proof_id, [fronts[0], other_batch], expected_status=409), {'error': 'mixed_load'})
        self.assertEqual(self.post(self.press, f'/front-impressions/{fronts[0]}/spoil', reason, 409),
                         {'error': 'front_on_tray'})
        self.assertEqual(self.get(self.press, '/tray'), observed)
        self.assertEqual(self.get(self.press, f'/front-impressions/{waste}'), spoiled)
        self.assertEqual(self.back(proof_id, 'retained')['back'], 'X')

    def test_v5_keep_origins_and_consume_one(self):
        proof_id, fronts = self.start_batch('X', 'X')
        self.load(proof_id, fronts)
        load = self.load(proof_id, fronts, 'reload')
        both = self.observe(load['load_id'], {'front': 'F'})
        self.assertEqual(both['evidence']['orders'], [fronts, list(reversed(fronts))])
        result = self.back(proof_id, 'both')
        expected = {'back': 'X', 'origins': ['A', 'B'], 'sequence': 1}
        actual = {'back': result['back'], 'origins': result['possible_origins'], 'sequence': result['sequence']}
        self.assertEqual(actual, expected)
        self.assertEqual(result['possible_fronts'], fronts)
        self.assertEqual(len(self.ledger()), 1)
        self.assertEqual(self.get(self.press, '/receipts/both'), result)
        remaining_orders = self.get(self.press, '/tray')['evidence']['orders']
        expected_orders = [[fronts[1]], [fronts[0]]]
        self.assertEqual(remaining_orders, expected_orders)
        scenario('v5', {'needs': {'A': 'X', 'B': 'X'}, 'orders': both['evidence']['orders']},
                 expected, actual, expected_orders, remaining_orders,
                 ['tray/evidence.py', 'proof/release.py', 'back/admission.py', 'tray/remainder.py'],
                 '手列 AB、BA 两序，均印 X，分别去顶余 B、A。')
        second = self.back(proof_id, 'next')
        self.assertEqual((second['sequence'], second['back'], second['possible_origins']), (2, 'X', ['A', 'B']))
        self.assertEqual(self.get(self.press, '/tray')['evidence']['orders'], [[]])

    def test_v6_resumes_with_current_observation(self):
        proof_id, fronts = self.start_batch()
        initial = self.load(proof_id, fronts)
        self.observe(initial['load_id'], {'code': self.sample['marks'][0]})
        current = self.load(proof_id, None, 'reload')
        self.assertEqual(self.observe(initial['load_id'], {'code': self.sample['marks'][0]}, 409),
                         {'error': 'old_load_observation'})
        self.assertEqual(self.observe(current['load_id'], {'code': 'unknown'}, 409), {'error': 'conflicting_observation'})
        self.assertEqual(self.get(self.press, '/tray'), current)
        waiting = self.back(proof_id, 'clarify')
        self.assertEqual(waiting, {'request': 'clarify', 'proof_id': proof_id, 'reason': 'ambiguous_back', 'status': 'pending'})
        self.assertEqual(self.get(self.press, '/receipts/clarify'), waiting)
        self.assertEqual(self.ledger(), [])
        self.assertEqual(self.get(self.press, '/tray'), current)
        other_id = self.publish('Y', 'Z')['proof_id']
        self.assertEqual(self.back(other_id, 'clarify', 409)['error'], 'request_parameters_changed')
        identified = self.observe(current['load_id'], {'code': self.sample['marks'][1]})
        self.assertEqual(identified['evidence']['orders'], [list(reversed(fronts))])
        self.assertEqual(self.observe(current['load_id'], {'code': self.sample['marks'][0]}, 409)['error'],
                         'conflicting_observation')
        self.assertEqual(self.get(self.press, '/tray'), identified)
        ready = self.back(proof_id, 'clarify')
        self.assertEqual((ready['sequence'], ready['back'], ready['possible_origins']), (1, 'Y', ['B']))
        self.assertEqual(self.get(self.press, '/tray')['evidence']['orders'], [[fronts[0]]])

    def test_v6_late_request(self):
        step = PressStep('late')
        self.restart(step)
        proof_id, fronts = self.start_batch()
        original = self.load(proof_id, fronts)
        with ThreadPoolExecutor(max_workers=1) as worker:
            future = worker.submit(self.back, proof_id, 'late')
            try:
                self.assertTrue(step.ready.wait(5), 'request did not reach the press step')
                self.assertEqual((step.decision.back, step.decision.origins), ('X', ('A',)))
                self.assertEqual(self.get(self.press, '/receipts/late')['status'], 'pending')
                self.assertEqual(self.ledger(), [])
                reloaded = self.load(proof_id, fronts, 'reload')
                self.assertNotEqual(reloaded['load_id'], original['load_id'])
                self.observe(reloaded['load_id'], {'code': self.sample['marks'][1]})
            finally:
                step.release.set()
            released = future.result(timeout=5)
        self.assertEqual((released['status'], released['reason']), ('pending', 'tray_changed'))
        self.assertEqual(self.ledger(), [])
        self.assertEqual(self.get(self.press, '/receipts/late'), released)
        ready = self.back(proof_id, 'late')
        self.assertEqual((ready['sequence'], ready['back'], ready['possible_origins']), (1, 'Y', ['B']))
        self.assertEqual(ready['load_id'], reloaded['load_id'])
        self.assertEqual([(row['sequence'], row['back']) for row in self.ledger()], [(1, 'Y')])
        matched = self.submit(proof_id, fronts[1], 'late', 'Y', self.sample['marks'][1])
        self.assertEqual(matched['receipt']['sequence'], ready['sequence'])
        self.restart()
        self.assertEqual(self.back(proof_id, 'late'), ready)
        self.assertEqual(self.get(self.press, f"/acceptances/{matched['acceptance_id']}"), matched)
        self.assertEqual(len(self.ledger()), 1)

    def test_inflight_same_number_only_prints_once(self):
        step = PressStep('same')
        self.restart(step)
        proof_id, fronts = self.start_batch()
        self.load(proof_id, fronts)
        with ThreadPoolExecutor(max_workers=1) as worker:
            future = worker.submit(self.back, proof_id, 'same')
            try:
                self.assertTrue(step.ready.wait(5))
                receipt = self.back(proof_id, 'same')
            finally:
                step.release.set()
            self.assertEqual(future.result(timeout=5), receipt)
        self.assertEqual(len(self.ledger()), 1)
        self.assertEqual(self.get(self.press, '/tray')['evidence']['orders'], [[fronts[1]]])
