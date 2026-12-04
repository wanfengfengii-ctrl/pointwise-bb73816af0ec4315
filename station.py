import argparse
import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from back.http import serve_press
from proof.http import serve_proof
from wire import running


@contextmanager
def open_station(directory, proof_port=0, press_port=0, *, before_commit=None):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with running(serve_proof(directory / 'proof.sqlite3', proof_port)) as proof:
        press_server = serve_press(directory / 'press.sqlite3', directory / 'acceptance.sqlite3',
                                   proof, press_port, before_commit=before_commit)
        with running(press_server) as press:
            yield proof, press


def read_sample():
    with Path(__file__).with_name('sample.json').open(encoding='utf-8') as stream:
        return json.load(stream)


def run_demo(proof, press):
    sample = read_sample()
    draft = sample['draft']
    preview = proof.require('POST', '/previews', draft)
    frozen = proof.require('POST', '/freezes', {'revision_id': preview['revision_id']})
    proof_id = frozen['proof_id']
    pairs = [[sheet['origin'], sheet['back']] for sheet in frozen['sheets']]
    assert pairs == [['A', 'X'], ['B', 'Y']], pairs
    fronts = [
        press.require('POST', '/front-impressions', {
            'proof_id': proof_id, 'batch': sample['batch'], 'position': index, 'mark': mark,
        }) for index, mark in enumerate(sample['marks'])
    ]
    load_body = {'proof_id': proof_id, 'batch': sample['batch'], 'turn': draft['turn'],
                 'front_ids': [front['front_id'] for front in fronts]}
    press.require('POST', '/loads', dict(load_body, mode='whole-stack'))
    load = press.require('POST', '/loads', dict(load_body, mode='reload'))
    request = {'proof_id': proof_id, 'request': 'morning-1'}
    waiting = press.require('POST', '/back-prints', request)
    assert press.require('GET', '/receipts/morning-1') == waiting
    before = press.require('GET', '/back-impressions')['impressions']
    press.require('POST', '/observations', {'load_id': load['load_id'], 'position': 0,
                                            'mark': {'code': sample['marks'][1]}})
    printed = press.require('POST', '/back-prints', request)
    assert press.require('POST', '/back-prints', request) == printed
    accepted = press.require('POST', '/acceptances', {
        'proof_id': proof_id, 'front_id': fronts[1]['front_id'], 'request': request['request'],
        'front': 'F', 'back': 'Y', 'mark': sample['marks'][1],
    })
    history = press.require('GET', f"/acceptances/{accepted['acceptance_id']}")
    assert history == accepted
    ledger = press.require('GET', '/back-impressions')['impressions']
    expected = {'initial': 'pending', 'before': [], 'back': 'Y', 'origins': ['B'], 'ledger': [[1, 'Y']]}
    actual = {'initial': waiting['status'], 'before': before, 'back': printed['back'],
              'origins': printed['possible_origins'], 'ledger': [[item['sequence'], item['back']] for item in ledger]}
    downstream_expected = {'origin': 'B', 'back': 'Y', 'sequence': 1}
    downstream_actual = {'origin': history['front']['origin'], 'back': history['back']['back'],
                         'sequence': history['receipt']['sequence']}
    assert actual == expected, actual
    assert downstream_actual == downstream_expected, downstream_actual
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': 'v6', 'input': {'draft': draft, 'reload_fronts': ['A', 'B'], 'top_mark': sample['marks'][1]},
        'expected': expected, 'actual': actual, 'downstream_expected': downstream_expected,
        'downstream_actual': downstream_actual,
        'code_paths': ['proof/layout.py', 'tray/loading.py', 'tray/observations.py', 'back/progress.py', 'accept/intake.py'],
        'oracle': '手算短边交换两列得到 A→X、B→Y。无辨记时两背版分歧，靛色辨记只对应 B。',
    }, ensure_ascii=False, sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description='社区版画节双面校样服务')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('demo')
    serve = commands.add_parser('serve')
    serve.add_argument('directory', type=Path)
    serve.add_argument('--proof-port', type=int, default=8071)
    serve.add_argument('--press-port', type=int, default=8072)
    options = parser.parse_args()
    if options.command == 'demo':
        with TemporaryDirectory(prefix='proof-demo-') as directory, open_station(directory) as services:
            run_demo(*services)
        return
    try:
        with open_station(options.directory, options.proof_port, options.press_port) as (proof, press):
            print(json.dumps({'proof': proof.base, 'press': press.base}), flush=True)
            Event().wait()
    except KeyboardInterrupt:
        return


if __name__ == '__main__':
    main()
