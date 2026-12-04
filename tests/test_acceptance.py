from tests.fixtures import StationCase


class AcceptanceTests(StationCase):
    def test_v7_fixed_history_after_edit_and_restart(self):
        proof_id, fronts = self.start_batch()
        self.load(proof_id, fronts)
        first = self.back(proof_id, 'issued')
        accepted = self.submit(proof_id, fronts[0], 'issued', 'X', self.sample['marks'][0])
        self.assertEqual(accepted['front']['origin'], 'A')
        self.assertEqual((accepted['back']['sequence'], accepted['back']['back']), (1, 'X'))
        self.assertEqual(accepted['receipt'], {key: value for key, value in first.items() if key != 'status'})
        edited = self.publish('Y', 'Z')
        self.assertNotEqual(edited['proof_id'], proof_id)
        self.assertEqual(edited['sheets'][0]['back'], 'Y')
        spare = self.front(edited['proof_id'], 0)['front_id']
        spoiled = self.post(self.press, f'/front-impressions/{spare}/spoil', {'reason': '断角'}, 200)
        second = self.back(proof_id, 'second')
        self.assertEqual((second['sequence'], second['back']), (2, 'Y'))
        history_path = f"/acceptances/{accepted['acceptance_id']}"
        for _ in range(2):
            self.restart()
            historical = self.get(self.press, history_path)
            self.assertEqual(historical, accepted)
            self.assertEqual(historical['frozen']['proof_id'], proof_id)
            self.assertEqual(historical['frozen']['sheets'][0]['back'], 'X')
            self.assertEqual(self.get(self.press, '/receipts/issued'), first)
            self.assertEqual(self.get(self.press, '/receipts/second'), second)
            self.assertEqual(self.get(self.proof, f"/proofs/{edited['proof_id']}"), edited)
            self.assertEqual(self.get(self.press, f'/front-impressions/{spare}'), spoiled)
            self.assertEqual(len(self.ledger()), 2)

    def test_v7_evidence_conflicts_and_duplicate_back(self):
        proof_id, fronts = self.start_batch('X', 'X')
        self.load(proof_id, fronts)
        self.load(proof_id, fronts, 'reload')
        receipt = self.back(proof_id, 'one')
        self.assertEqual(receipt['possible_origins'], ['A', 'B'])
        self.assertEqual(self.submit(proof_id, fronts[0], 'one', 'X', self.sample['marks'][1], 409)['error'],
                         'sample_front_mismatch')
        self.assertEqual(self.submit(proof_id, fronts[0], 'one', 'Y', self.sample['marks'][0], 409)['error'],
                         'sample_back_mismatch')
        self.get(self.press, '/acceptances/1', 404)
        accepted = self.submit(proof_id, fronts[0], 'one', 'X', self.sample['marks'][0])
        self.assertEqual(accepted['acceptance_id'], 1)
        self.assertEqual(self.submit(proof_id, fronts[1], 'one', 'X', self.sample['marks'][1], 409)['error'],
                         'already_accepted')
        self.get(self.press, '/acceptances/2', 404)

    def test_v8_no_intake_from_pending(self):
        proof_id, fronts = self.start_batch()
        self.load(proof_id, fronts)
        self.load(proof_id, fronts, 'reload')
        self.get(self.press, '/receipts/unknown', 404)
        self.assertEqual(self.back(proof_id, 'waiting')['status'], 'pending')
        self.assertEqual(self.submit(proof_id, fronts[0], 'waiting', 'X', self.sample['marks'][0], 409),
                         {'error': 'missing_impression'})
        self.assertEqual(self.get(self.press, '/acceptances/1', 404), {'error': 'acceptance_not_found'})
        self.assertEqual(self.ledger(), [])
