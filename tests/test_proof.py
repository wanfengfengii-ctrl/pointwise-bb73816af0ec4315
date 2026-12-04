from tests.fixtures import StationCase, scenario


class ProofTests(StationCase):
    def test_v1_short_edge_slots_and_freeze_isolation(self):
        given = self.draft()
        preview = self.post(self.proof, '/previews', given)
        frozen = self.post(self.proof, '/freezes', {'revision_id': preview['revision_id']})
        proof_id = frozen['proof_id']
        edited = self.post(self.proof, '/previews', self.draft('Y', 'Z'))
        self.assertNotEqual(edited['revision_id'], preview['revision_id'])
        actual = [[sheet['origin'], sheet['front_slot']['col'], sheet['back_slot']['col'], sheet['back']]
                  for sheet in preview['sheets']]
        expected = [['A', 0, 1, 'X'], ['B', 1, 0, 'Y']]
        self.assertEqual(actual, expected)
        self.assertEqual([sheet['back'] for sheet in edited['sheets']], ['Y', 'Z'])
        self.assertEqual(self.get(self.proof, f'/proofs/{proof_id}'), frozen)
        self.assertEqual(self.post(self.proof, '/freezes', {'revision_id': preview['revision_id']}), frozen)
        issued = self.post(self.proof, f'/proofs/{proof_id}/back-requirements', {'origins': ['B', 'A']}, 200)
        self.assertEqual(issued['requirements'], {'A': 'X', 'B': 'Y'})
        scenario('v1', given, expected, actual, {'A': 'X', 'B': 'Y'}, issued['requirements'],
                 ['proof/layout.py', 'proof/pairing.py', 'proof/release.py'], '两列手算换位，改稿不改旧冻结件。')

    def test_v2_unsupported_turn_cannot_be_frozen(self):
        bad = self.draft()
        bad['paper'] = 'portrait'
        status = self.post(self.proof, '/previews', bad, 400)
        self.assertEqual(status, {'error': 'unsupported_turn'})
        self.assertEqual(self.post(self.proof, '/freezes', {'revision_id': 1}, 404), {'error': 'revision_not_found'})
        good = self.post(self.proof, '/previews', self.draft())
        self.assertEqual(good['revision_id'], 1)

    def test_layout_rejects_missing_extra_overlapping_and_out_of_bounds_slots(self):
        for error in ('back_slots_mismatch', 'overlapping_slots', 'slot_out_of_bounds', 'extra'):
            with self.subTest(error=error):
                draft = self.draft()
                expected = error
                if error == 'back_slots_mismatch':
                    draft['backs'].pop()
                elif error == 'overlapping_slots':
                    draft['pages'][1]['slot'] = draft['pages'][0]['slot'].copy()
                elif error == 'slot_out_of_bounds':
                    draft['pages'][1]['slot']['row'] = 2
                else:
                    draft['backs'].append({'slot': {'row': 1, 'col': 0}, 'ref': 'extra'})
                    expected = 'back_slots_mismatch'
                self.assertEqual(self.post(self.proof, '/previews', draft, 400)['error'], expected)
        self.post(self.proof, '/freezes', {'revision_id': 1}, 404)

    def test_long_edge_uses_row_and_page_order(self):
        draft = self.draft()
        draft['turn'] = 'long'
        for plate in draft['backs']:
            plate['slot']['row'] = 1
        draft['pages'].reverse()
        preview = self.post(self.proof, '/previews', draft)
        self.assertEqual([(row['origin'], row['back_slot'], row['back']) for row in preview['sheets']],
                         [('B', {'row': 1, 'col': 1}, 'X'), ('A', {'row': 1, 'col': 0}, 'Y')])
