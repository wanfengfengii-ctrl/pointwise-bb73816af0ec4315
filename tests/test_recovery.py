import os
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from press_device import serve_device
from recovery.backup import replace_press_database
from recovery.ledger import RecoveryLedger
from station import open_station, read_sample
from wire import running


class RecoveryCase(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory(prefix='proof-recovery-')
        self.addCleanup(self.directory.cleanup)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.sample = read_sample()['recovery']
        self.device_dir = TemporaryDirectory(prefix='proof-device-')
        self.addCleanup(self.device_dir.cleanup)
        self.device = self.stack.enter_context(
            running(serve_device(Path(self.device_dir.name) / 'device.sqlite3')))
        self.proof, self.press = self.stack.enter_context(
            open_station(self.directory.name, device_url=self.device.base))
        self.workshop = Path(self.directory.name)
        self.ledger = RecoveryLedger(self.workshop / 'recovery-ledger.json')

    def post(self, client, path, body, expected_status=None):
        status, value = client.call('POST', path, body)
        if expected_status is not None:
            self.assertEqual(status, expected_status, value)
        return status, value

    def get(self, client, path, expected_status=None):
        status, value = client.call('GET', path)
        if expected_status is not None:
            self.assertEqual(status, expected_status, value)
        return status, value

    def make_batch(self):
        draft = self.sample['draft']
        preview = self.post(self.proof, '/previews', draft, 201)[1]
        frozen = self.post(self.proof, '/freezes', {'revision_id': preview['revision_id']}, 201)[1]
        proof_id = frozen['proof_id']
        fronts = [self.post(self.press, '/front-impressions', {
            'proof_id': proof_id, 'batch': self.sample['batch'], 'position': index, 'mark': mark,
        }, 201)[1]['front_id'] for index, mark in enumerate(self.sample['marks'])]
        load = self.post(self.press, '/loads', {
            'proof_id': proof_id, 'batch': self.sample['batch'], 'mode': 'whole-stack',
            'turn': draft['turn'], 'front_ids': fronts,
        }, 201)[1]
        return proof_id, fronts, load

    def enable(self, proof_id, load):
        return self.post(self.press, '/recovery-batches', {
            'proof_id': proof_id, 'batch': self.sample['batch'], 'load_id': load['load_id'],
        }, 201)[1]

    def back_print(self, proof_id, request, expected_status):
        return self.post(self.press, '/back-prints',
                         {'proof_id': proof_id, 'request': request}, expected_status)

    def make_unreadable(self):
        db = self.workshop / 'press.sqlite3'
        os.chmod(db, 0)

    def restore_readable(self):
        db = self.workshop / 'press.sqlite3'
        if db.exists():
            os.chmod(db, 0o600)
        hidden = self.workshop / 'press.hidden.sqlite3'
        if hidden.exists():
            os.rename(hidden, db)

    def apply_backup(self):
        entry = self.ledger.require(self.sample['batch'])
        replace_press_database(self.workshop / 'press.sqlite3', entry.backup_path,
                               self.ledger, self.sample['batch'])

    def accept_body(self, proof_id, front_id, request, origin, back, mark):
        return {'proof_id': proof_id, 'front_id': front_id, 'request': request,
                'front': 'F', 'back': back, 'mark': mark}

    def test_enable_requires_single_order_distinct_marks_and_no_press(self):
        proof_id, fronts, load = self.make_batch()
        # 制造两种相容顺序，盘序未唯一确定。
        self.post(self.press, '/loads', {
            'proof_id': proof_id, 'batch': self.sample['batch'], 'mode': 'reload',
            'turn': 'short',
        }, 201)
        status, value = self.post(self.press, '/recovery-batches', {
            'proof_id': proof_id, 'batch': self.sample['batch'], 'load_id': load['load_id'],
        }, 409)
        self.assertEqual(value['error'], 'recovery_load_not_current')
        current = self.get(self.press, '/tray')[1]
        status, value = self.post(self.press, '/recovery-batches', {
            'proof_id': proof_id, 'batch': self.sample['batch'], 'load_id': current['load_id'],
        }, 409)
        self.assertEqual(value['error'], 'recovery_tray_order_uncertain')

        # 重名辨记不能启用。
        proof2, fronts2, _ = self.make_batch()
        dup_mark = self.post(self.press, '/front-impressions', {
            'proof_id': proof2, 'batch': self.sample['batch'], 'position': 1,
            'mark': self.sample['marks'][0],
        }, 201)[1]['front_id']
        dup_load = self.post(self.press, '/loads', {
            'proof_id': proof2, 'batch': self.sample['batch'], 'mode': 'whole-stack',
            'turn': 'short', 'front_ids': [fronts2[0], dup_mark],
        }, 201)[1]
        self.assertEqual(self.post(self.press, '/recovery-batches', {
            'proof_id': proof2, 'batch': self.sample['batch'], 'load_id': dup_load['load_id'],
        }, 409)[1]['error'], 'recovery_duplicate_mark')

        # 已有背压的盘不能启用（盘序仍唯一时先命中背压检查）。
        proof3, fronts3, load3 = self.make_batch()
        self.back_print(proof3, 'pre', 200)
        self.assertEqual(self.post(self.press, '/recovery-batches', {
            'proof_id': proof3, 'batch': self.sample['batch'], 'load_id': load3['load_id'],
        }, 409)[1]['error'], 'recovery_already_pressed')

    def test_enable_rejects_wrong_batch_and_is_idempotent_locked(self):
        proof_id, fronts, load = self.make_batch()
        # 批次/校样与当前盘不符。
        self.assertEqual(self.post(self.press, '/recovery-batches', {
            'proof_id': proof_id, 'batch': 'other-batch', 'load_id': load['load_id'],
        }, 409)[1]['error'], 'recovery_batch_mismatch')
        self.enable(proof_id, load)
        # 重复启用冲突。
        self.assertEqual(self.post(self.press, '/recovery-batches', {
            'proof_id': proof_id, 'batch': self.sample['batch'], 'load_id': load['load_id'],
        }, 409)[1]['error'], 'recovery_batch_active')
        # 试印期间观察写盘也被拒（中途不换盘、不改盘况）。
        self.assertEqual(self.post(self.press, '/observations', {
            'load_id': load['load_id'], 'position': 0,
            'mark': {'code': self.sample['marks'][0]},
        }, 409)[1]['error'], 'recovery_tray_locked')

    def test_offline_acceptance_rejects_conflicting_evidence(self):
        proof_id, fronts, load = self.make_batch()
        self.enable(proof_id, load)
        self.back_print(proof_id, self.sample['requests'][0], 200)
        self.make_unreadable()
        try:
            # 辨记与盘位不符 -> 409。
            self.assertEqual(self.post(self.press, '/acceptances', self.accept_body(
                proof_id, fronts[0], self.sample['requests'][0], 'A', 'X',
                self.sample['marks'][1]), 409)[1]['error'], 'sample_front_mismatch')
            # 背版与冻结纸单不符 -> 409。
            self.assertEqual(self.post(self.press, '/acceptances', self.accept_body(
                proof_id, fronts[0], self.sample['requests'][0], 'A', 'Z',
                self.sample['marks'][0]), 409)[1]['error'], 'sample_back_mismatch')
        finally:
            self.restore_readable()

    def test_after_fault_recovery_with_offline_acceptance(self):
        proof_id, fronts, load = self.make_batch()
        enabled = self.enable(proof_id, load)
        self.assertEqual(enabled, {'status': 'enabled', 'proof_id': proof_id,
                                   'batch': self.sample['batch'], 'load_id': load['load_id']})
        self.assertTrue(Path(self.ledger.require(self.sample['batch']).backup_path).exists())
        r1, r2, r3 = self.sample['requests']

        # 试印期间换盘被拒。
        self.assertEqual(self.post(self.press, '/loads', {
            'proof_id': proof_id, 'batch': self.sample['batch'], 'mode': 'reload', 'turn': 'short',
        }, 409)[1]['error'], 'recovery_tray_locked')

        first = self.back_print(proof_id, r1, 200)[1]
        self.assertEqual((first['sequence'], first['back'], first['possible_origins']), (1, 'X', ['A']))
        # 同号同参复领同一次实压。
        self.assertEqual(self.back_print(proof_id, r1, 200)[1], first)

        # R2 压出 B 后断答（after：设备已落压、无 HTTP 回包）。
        self.device.require('POST', '/fault', {'phase': 'after'})
        status, pending = self.back_print(proof_id, r2, 202)
        self.assertEqual(pending['status'], 'pending')
        receipt_status, receipt = self.get(self.press, f'/receipts/{r2}', 202)
        self.assertEqual(receipt['status'], 'pending')
        self.assertEqual(receipt['request'], r2)
        # 接回未完成不办新首压。
        self.assertEqual(self.back_print(proof_id, 'new-one', 202)[1]['reason'], 'recovery_blocked')

        # 备份期印台库不可读写，凭 B 的齐全实见首次点收。
        self.make_unreadable()
        try:
            accepted = self.post(self.press, '/acceptances', self.accept_body(
                proof_id, fronts[1], r2, 'B', 'Y', self.sample['marks'][1]), 202)[1]
            self.assertEqual(accepted['status'], 'provisional')
            # 重复点收 B 冲突。
            self.assertEqual(self.post(self.press, '/acceptances', self.accept_body(
                proof_id, fronts[1], r2, 'B', 'Y', self.sample['marks'][1]), 409)[1]['error'],
                'already_accepted')
            # 出处矛盾冲突。
            self.assertEqual(self.post(self.press, '/acceptances', self.accept_body(
                proof_id, fronts[1], r2, 'B', 'Z', self.sample['marks'][1]), 409)[1]['error'],
                'sample_back_mismatch')
            # 印台库不可读时普通查台报 503。
            self.assertEqual(self.get(self.press, '/tray', 503)[1]['error'],
                             'station_storage_unavailable')
        finally:
            self.restore_readable()

        # 用启用前备份替换印台库（只允许一次）。
        self.apply_backup()
        with self.assertRaises(RuntimeError):
            self.apply_backup()

        # 备份回滚了受理登记，但查号凭台账仍返回 202，不落压、不 404。
        receipt_status, receipt = self.get(self.press, f'/receipts/{r2}', 202)
        self.assertEqual(receipt['status'], 'pending')

        # 接回：A、B 两次实压被核实，C 仍是盘顶。
        status, view = self.post(self.press, f'/recovery-batches/{self.sample["batch"]}/recover', {}, 200)
        self.assertEqual(view['status'], 'recovered')
        self.assertEqual(view['confirmed_sequences'], [1, 2])
        self.assertEqual(view['remaining_front_ids'], [fronts[2]])

        # 重复申请接回幂等，不再消费纸。
        again_status, again = self.post(self.press,
                                        f'/recovery-batches/{self.sample["batch"]}/recover', {}, 200)
        self.assertEqual(again, view)

        # R1、R2 首执分别指向 A、B。
        r1_view = self.get(self.press, f'/receipts/{r1}', 200)[1]
        r2_view = self.get(self.press, f'/receipts/{r2}', 200)[1]
        self.assertEqual((r1_view['sequence'], r1_view['back'], r1_view['possible_origins']),
                         (1, 'X', ['A']))
        self.assertEqual((r2_view['sequence'], r2_view['back'], r2_view['possible_origins']),
                         (2, 'Y', ['B']))
        # 待核点收已转正，原件可查。
        history = self.get(self.press, f"/acceptances/{accepted['acceptance_id']}", 200)[1]
        self.assertEqual(history['back']['sequence'], 2)
        self.assertEqual(history['front']['origin'], 'B')

        # 接回后续印 C：试印批已结束，C 走普通印台背压（设备不再落压）。
        third = self.back_print(proof_id, r3, 200)[1]
        self.assertEqual((third['sequence'], third['back'], third['possible_origins']),
                         (3, 'Z', ['C']))
        presses = self.device.require('GET', '/presses')['presses']
        self.assertEqual([(row['device_sequence'], row['back']) for row in presses],
                         [(1, 'X'), (2, 'Y')])
        self.assertEqual([(row['sequence'], row['back'])
                          for row in self.get(self.press, '/back-impressions')[1]['impressions']],
                         [(1, 'X'), (2, 'Y'), (3, 'Z')])
        # 已成原号改参冲突。
        other = self.make_batch()[0]
        self.assertEqual(self.post(self.press, '/back-prints',
                                   {'proof_id': other, 'request': r1}, 409)[1]['error'],
                         'request_parameters_changed')

    def test_before_fault_recovery_keeps_b_on_tray(self):
        proof_id, fronts, load = self.make_batch()
        self.enable(proof_id, load)
        r1, r2, r3 = self.sample['requests']
        self.back_print(proof_id, r1, 200)

        # R2 真正落压前断答（before：设备无记录）。
        self.device.require('POST', '/fault', {'phase': 'before'})
        pending = self.back_print(proof_id, r2, 202)[1]
        self.assertEqual(pending['reason'], 'device_reply_lost')
        self.assertEqual(len(self.device.require('GET', '/presses')['presses']), 1)

        self.apply_backup()
        # 恢复期间点收 B：依据不足，待核且不占实体。
        status, provisional = self.post(self.press, '/acceptances', self.accept_body(
            proof_id, fronts[1], r2, 'B', 'Y', self.sample['marks'][1]), 202)
        self.assertEqual(provisional['status'], 'provisional')

        # 接回时只有 A 的实压成立，B 仍是盘顶 -> 202。
        status, view = self.post(self.press, f'/recovery-batches/{self.sample["batch"]}/recover', {}, 202)
        self.assertEqual(view['status'], 'pending')
        self.assertEqual(view['confirmed_sequences'], [1])
        self.assertEqual(view['remaining_front_ids'], [fronts[1], fronts[2]])

        # 接回不动压机；R2 原参续印后 B 才出现一次实压。
        self.assertEqual(len(self.device.require('GET', '/presses')['presses']), 1)
        printed = self.back_print(proof_id, r2, 200)[1]
        self.assertEqual((printed['sequence'], printed['back'], printed['possible_origins']),
                         (2, 'Y', ['B']))
        self.assertEqual(len(self.device.require('GET', '/presses')['presses']), 2)
        # 待核点收在 B 实压成立并再次接回后转正。
        status, view = self.post(self.press, f'/recovery-batches/{self.sample["batch"]}/recover', {}, 200)
        self.assertEqual(view['confirmed_sequences'], [1, 2])
        history = self.get(self.press, f"/acceptances/{provisional['acceptance_id']}", 200)[1]
        self.assertEqual(history['back']['sequence'], 2)
        self.assertEqual(history['front']['origin'], 'B')

        # 二次接回后试印批结束；R3 走普通印台背压，设备仍只有 R1、R2 两次落压。
        self.back_print(proof_id, r3, 200)
        self.assertEqual(len(self.device.require('GET', '/presses')['presses']), 2)

    def test_unknown_batch_and_normal_batches_unaffected(self):
        status, value = self.post(self.press, '/recovery-batches/nope/recover', {}, 404)
        self.assertEqual(value['error'], 'recovery_batch_not_found')
        proof_id, fronts, load = self.make_batch()
        # 未启用试印的普通批照常走印台背压（无设备也能印）。
        receipt = self.back_print(proof_id, 'ordinary', 200)[1]
        self.assertEqual(receipt['status'], 'printed')
        self.assertEqual(receipt['possible_origins'], ['A'])


if __name__ == '__main__':
    unittest.main()
