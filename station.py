import argparse
import json
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from back.http import serve_press
from press_device import serve_device
from proof.http import serve_proof
from recovery.backup import replace_press_database
from recovery.ledger import RecoveryLedger
from wire import running


@contextmanager
def open_station(directory, proof_port=0, press_port=0, *, before_commit=None, device_url=None):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with running(serve_proof(directory / 'proof.sqlite3', proof_port)) as proof:
        press_server = serve_press(directory / 'press.sqlite3', directory / 'acceptance.sqlite3',
                                   proof, press_port, before_commit=before_commit, device_url=device_url)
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


def _publish_recovery_batch(proof, press, sample, batch_name):
    draft = sample['draft']
    preview = proof.require('POST', '/previews', draft)
    frozen = proof.require('POST', '/freezes', {'revision_id': preview['revision_id']})
    proof_id = frozen['proof_id']
    fronts = [
        press.require('POST', '/front-impressions', {
            'proof_id': proof_id, 'batch': batch_name, 'position': index, 'mark': mark,
        }) for index, mark in enumerate(sample['marks'])
    ]
    load = press.require('POST', '/loads', {
        'proof_id': proof_id, 'batch': batch_name, 'mode': 'whole-stack',
        'turn': draft['turn'], 'front_ids': [item['front_id'] for item in fronts],
    })
    enabled = press.require('POST', '/recovery-batches', {
        'proof_id': proof_id, 'batch': batch_name, 'load_id': load['load_id'],
    })
    assert enabled['status'] == 'enabled'
    return proof_id, fronts, load


def _recovery_scenario(workshop, proof, press, device, sample, phase):
    """phase='after'：压出 B 后断答；phase='before'：B 真正落压前断答。"""
    batch_name = f"{sample['batch']}-{phase}"
    scenario_sample = dict(sample, batch=batch_name,
                           requests=[f'{name}-{phase}' for name in sample['requests']])
    proof_id, fronts, load = _publish_recovery_batch(proof, press, scenario_sample, batch_name)
    ledger = RecoveryLedger(Path(workshop) / 'recovery-ledger.json')
    r1, r2, r3 = scenario_sample['requests']
    first = press.require('POST', '/back-prints', {'proof_id': proof_id, 'request': r1})
    base = first['sequence'] - 1
    assert (first['back'], first['possible_origins']) == ('X', ['A'])

    device.require('POST', '/fault', {'phase': phase})
    status, lost = press.call('POST', '/back-prints', {'proof_id': proof_id, 'request': r2})
    assert status == 202 and lost['status'] == 'pending', (status, lost)

    entry = ledger.require(batch_name)
    # 备份期印台库不可读写，凭 B 的齐全实见首次点收。
    db_path = Path(workshop) / 'press.sqlite3'
    os.chmod(db_path, 0)
    try:
        accept_status, provisional = press.call('POST', '/acceptances', {
            'proof_id': proof_id, 'front_id': fronts[1]['front_id'], 'request': r2,
            'front': 'F', 'back': 'Y', 'mark': scenario_sample['marks'][1],
        })
        assert accept_status == 202 and provisional['status'] == 'provisional'
        duplicate_status, duplicate = press.call('POST', '/acceptances', {
            'proof_id': proof_id, 'front_id': fronts[1]['front_id'], 'request': r2,
            'front': 'F', 'back': 'Y', 'mark': scenario_sample['marks'][1],
        })
        assert duplicate_status == 409 and duplicate['error'] == 'already_accepted'
    finally:
        os.chmod(db_path, 0o600)

    replace_press_database(db_path, entry.backup_path, ledger, batch_name)
    recover_status, view = press.call('POST', f'/recovery-batches/{batch_name}/recover', {})
    device_presses = device.require('GET', '/presses')['presses']
    device_before = len(device_presses)

    if phase == 'after':
        assert recover_status == 200 and view['status'] == 'recovered', view
        assert view['confirmed_sequences'] == [base + 1, base + 2]
        assert view['remaining_front_ids'] == [fronts[2]['front_id']]
    else:
        assert recover_status == 202 and view['status'] == 'pending', view
        assert view['confirmed_sequences'] == [base + 1]
        assert view['remaining_front_ids'] == [fronts[1]['front_id'], fronts[2]['front_id']]
        # 接回不动压机；R2 原参续印后 B 才出现一次实压。
        assert len(device.require('GET', '/presses')['presses']) == device_before
        second = press.require('POST', '/back-prints', {'proof_id': proof_id, 'request': r2})
        assert (second['sequence'], second['back']) == (base + 2, 'Y')
        assert len(device.require('GET', '/presses')['presses']) == device_before + 1
        recover_status, view = press.call('POST', f'/recovery-batches/{batch_name}/recover', {})
        assert recover_status == 200 and view['confirmed_sequences'] == [base + 1, base + 2]

    history = press.require('GET', f"/acceptances/{provisional['acceptance_id']}")
    assert history['front']['origin'] == 'B' and history['back']['back'] == 'Y'
    assert history['back']['sequence'] == view['confirmed_sequences'][-1]
    # 试印批结束，C 走普通印台背压；设备落压次数与断答时点一致。
    third = press.require('POST', '/back-prints', {'proof_id': proof_id, 'request': r3})
    assert (third['sequence'], third['back']) == (base + 3, 'Z')
    final_presses = device.require('GET', '/presses')['presses']
    device_backs = [row['back'] for row in final_presses]
    expected_backs = ['X', 'Y']
    assert device_backs[-2:] == expected_backs and len(final_presses) % 2 == 0
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': f'recovery-{phase}',
        'input': {'phase': phase, 'requests': sample['requests'], 'marks': sample['marks']},
        'expected': {'recover_status': recover_status, 'device_backs_tail': expected_backs,
                     'station_sequences': [base + 1, base + 2, base + 3]},
        'actual': {'recover_status': recover_status, 'view': view,
                   'device_presses': [(row['device_sequence'], row['back']) for row in final_presses],
                   'station_ledger': [[row['sequence'], row['back']]
                                     for row in press.require('GET', '/back-impressions')['impressions']]},
        'code_paths': ['recovery/enable.py', 'recovery/trial.py', 'recovery/reconcile.py',
                       'recovery/offline.py', 'recovery/backup.py'],
        'oracle': '设备独立留存实际落压；after 断答 B 已实压可接回，before 断答 B 仍在盘顶须原参续印。',
    }, ensure_ascii=False, sort_keys=True))


def run_recovery_demo(workshop, proof, press, device):
    sample = read_sample()['recovery']
    _recovery_scenario(workshop, proof, press, device, sample, 'after')
    _recovery_scenario(workshop, proof, press, device, sample, 'before')


def main():
    parser = argparse.ArgumentParser(description='社区版画节双面校样服务')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('demo')
    serve = commands.add_parser('serve')
    serve.add_argument('directory', type=Path)
    serve.add_argument('--proof-port', type=int, default=8071)
    serve.add_argument('--press-port', type=int, default=8072)
    serve.add_argument('--device-url', default=None,
                       help='独立背压机地址，例如 http://127.0.0.1:8073')
    options = parser.parse_args()
    if options.command == 'demo':
        with TemporaryDirectory(prefix='proof-demo-') as directory, \
                TemporaryDirectory(prefix='proof-demo-device-') as device_directory:
            with running(serve_device(Path(device_directory) / 'device.sqlite3')) as device, \
                    open_station(directory, device_url=device.base) as services:
                run_demo(*services)
                run_recovery_demo(directory, *services, device)
        return
    try:
        with open_station(options.directory, options.proof_port, options.press_port,
                          device_url=options.device_url) as (proof, press):
            print(json.dumps({'proof': proof.base, 'press': press.base}), flush=True)
            Event().wait()
    except KeyboardInterrupt:
        return


if __name__ == '__main__':
    main()
