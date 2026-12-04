import json
import unittest
from contextlib import ExitStack
from tempfile import TemporaryDirectory
from threading import Event

from station import open_station, read_sample


class PressStep:
    def __init__(self, request):
        self.request = request
        self.ready = Event()
        self.release = Event()
        self.decision = None

    def __call__(self, registered, decision):
        if registered.request == self.request and not self.ready.is_set():
            self.decision = decision
            self.ready.set()
            if not self.release.wait(10):
                raise RuntimeError('press step was not released')


class StationCase(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix='proof-regression-')
        self.addCleanup(directory.cleanup)
        self.directory = directory.name
        self.services = ExitStack()
        self.addCleanup(self.services.close)
        self.sample = read_sample()
        self.restart()

    def restart(self, before_commit=None):
        self.services.close()
        self.proof, self.press = self.services.enter_context(open_station(self.directory, before_commit=before_commit))

    def post(self, client, path, body, expected_status=201):
        status, value = client.call('POST', path, body)
        self.assertEqual(status, expected_status, value)
        return value

    def get(self, client, path, expected_status=200):
        status, value = client.call('GET', path)
        self.assertEqual(status, expected_status, value)
        return value

    def draft(self, back_a='X', back_b='Y'):
        draft = read_sample()['draft']
        draft['backs'][1]['ref'] = back_a
        draft['backs'][0]['ref'] = back_b
        return draft

    def publish(self, back_a='X', back_b='Y'):
        preview = self.post(self.proof, '/previews', self.draft(back_a, back_b))
        return self.post(self.proof, '/freezes', {'revision_id': preview['revision_id']})

    def front(self, proof_id, position, *, batch=None, mark=None, expected_status=201):
        return self.post(self.press, '/front-impressions', {
            'proof_id': proof_id, 'batch': batch or self.sample['batch'], 'position': position,
            'mark': mark or self.sample['marks'][position],
        }, expected_status)

    def start_batch(self, back_a='X', back_b='Y'):
        proof_id = self.publish(back_a, back_b)['proof_id']
        fronts = [self.front(proof_id, position)['front_id'] for position in range(2)]
        return proof_id, fronts

    def load(self, proof_id, front_ids, mode='whole-stack', expected_status=201):
        body = {'proof_id': proof_id, 'batch': self.sample['batch'], 'mode': mode, 'turn': 'short'}
        if front_ids is not None:
            body['front_ids'] = front_ids
        return self.post(self.press, '/loads', body, expected_status)

    def observe(self, load_id, mark, expected_status=200, position=0):
        return self.post(self.press, '/observations', {
            'load_id': load_id, 'position': position, 'mark': mark,
        }, expected_status)

    def back(self, proof_id, request, expected_status=200):
        return self.post(self.press, '/back-prints', {'proof_id': proof_id, 'request': request}, expected_status)

    def ledger(self):
        return self.get(self.press, '/back-impressions')['impressions']

    def submit(self, proof_id, front_id, request, back, mark, expected_status=201):
        return self.post(self.press, '/acceptances', {
            'proof_id': proof_id, 'front_id': front_id, 'request': request, 'front': 'F', 'back': back, 'mark': mark,
        }, expected_status)


def scenario(case_id, given, expected, actual, downstream_expected, downstream_actual, paths, oracle):
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': case_id, 'input': given, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': paths, 'oracle': oracle,
    }, ensure_ascii=False, sort_keys=True))
