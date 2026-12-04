import sqlite3
from dataclasses import asdict
from functools import partial

from accept.http import handle_accept, handle_history
from back.impression import is_possible_back_source, list_back_impressions
from back.progress import continue_back_print
from back.receipts import read_receipt, receipt_view
from front.feed import prepare_front_feed
from front.impression import read_front_impression, record_front_impression
from front.marks import parse_front_mark
from front.spoilage import mark_spoiled
from storage import ACCEPTANCE_SCHEMA, PRESS_SCHEMA, connect, initialize, transaction
from tray.loading import load_tray, read_current_load
from tray.observations import TrayObservation, record_observation
from tray.turnover import TurnoverFacts
from wire import JsonHandler, Problem, array, fields, integer, loopback_server, path_id, text, token

from recovery.device import PressDevice
from recovery.enable import enable_recovery_batch, guard_tray_change
from recovery.ledger import RecoveryLedger
from recovery.reconcile import recover_batch
from recovery.trial import trial_back_print


_OPEN_FAILURES = ('SQLITE_CANTOPEN', 'SQLITE_NOTADB', 'SQLITE_IOERR', 'SQLITE_DISKERROR')


class PressRequestHandler(JsonHandler):
    def route(self, method, parts, body):
        try:
            with connect(self.server.database_path) as db:
                if method == 'GET':
                    return self.read_station(db, parts)
                if parts == ('front-impressions',):
                    return self.print_front(db, body)
                if len(parts) == 3 and parts[0] == 'front-impressions' and parts[2] == 'spoil':
                    return self.spoil(db, path_id(parts[1]), body)
                if parts == ('loads',):
                    return self.load(db, body)
                if parts == ('observations',):
                    return self.observe(db, body)
                if parts == ('back-prints',):
                    return self.print_back(db, body)
                if parts == ('recovery-batches',):
                    return self.enable_recovery(db, body)
                if len(parts) == 3 and parts[0] == 'recovery-batches' and parts[2] == 'recover':
                    return self.recover(token(parts[1], 'batch'))
                if parts == ('acceptances',):
                    with connect(self.server.acceptance_path) as accepted_db:
                        return handle_accept(db, accepted_db, self.server.proof_client, body,
                                             ledger=self.server.recovery_ledger)
        except sqlite3.OperationalError as exc:
            if getattr(exc, 'sqlite_errorname', '') in _OPEN_FAILURES:
                return self.degraded_route(method, parts, body)
            raise
        except sqlite3.DatabaseError as exc:
            if getattr(exc, 'sqlite_errorname', '') in _OPEN_FAILURES:
                return self.degraded_route(method, parts, body)
            raise
        raise Problem('route_not_found', 404)

    def degraded_route(self, method, parts, body):
        # 印台库不可读写：仅点收可凭齐全实样走离线受理，其余业务报 503。
        if method == 'POST' and parts == ('acceptances',):
            with connect(self.server.acceptance_path) as accepted_db:
                from accept.http import _parse_sample
                sample = _parse_sample(body)

                def read_frozen(proof_id):
                    return self.server.proof_client.require('GET', f'/proofs/{proof_id}')

                from recovery.offline import offline_accept
                return offline_accept(self.server.recovery_ledger, accepted_db, sample, read_frozen)
        if method == 'GET' and len(parts) == 2 and parts[0] == 'acceptances':
            with connect(self.server.acceptance_path) as accepted_db:
                return handle_history(accepted_db, path_id(parts[1]))
        raise Problem('station_storage_unavailable', 503)

    def read_station(self, db, parts):
        if parts == ('tray',):
            load = read_current_load(db)
            if load is None:
                raise Problem('tray_not_found', 404)
            return 200, asdict(load)
        if parts == ('back-impressions',):
            return 200, {'impressions': [asdict(impression) for impression in list_back_impressions(db)]}
        if len(parts) == 2:
            resource, key = parts
            if resource == 'front-impressions':
                return 200, asdict(read_front_impression(db, path_id(key)))
            if resource == 'receipts':
                request = token(key, 'request')
                entry = self.server.recovery_ledger.active_batch()
                try:
                    result = receipt_view(read_receipt(db, request))
                except Problem as exc:
                    # 试印受理中原号可能因备份回滚而在本地无登记：查号仍给 202，不落压。
                    if exc.code == 'back_request_not_found' and entry is not None \
                            and request in entry.intended:
                        return 202, {'request': request, 'proof_id': entry.proof_id,
                                    'reason': 'recovery_pending', 'status': 'pending'}
                    raise
                if result['status'] == 'printed':
                    return 200, result
                if entry is not None and request in entry.intended:
                    # 试印受理或设备结果待核：查号不落压，返回 202。
                    return 202, result
                return 200, result
            if resource == 'acceptances':
                with connect(self.server.acceptance_path) as accepted_db:
                    return handle_history(accepted_db, path_id(key))
        raise Problem('route_not_found', 404)

    def print_front(self, db, body):
        fields(body, ('proof_id', 'batch', 'position', 'mark'))
        proof_id = integer(body['proof_id'], 'proof_id', 1)
        plan = self.server.proof_client.require('GET', f'/proofs/{proof_id}/front-plan')
        feed = prepare_front_feed(plan, body['position'], body['batch'], body['mark'])
        with transaction(db, write=True):
            return 201, asdict(record_front_impression(db, feed))

    def spoil(self, db, front_id, body):
        fields(body, ('reason',))
        with transaction(db, write=True):
            current = read_current_load(db)
            if current is not None and current.evidence.contains(front_id):
                raise Problem('front_on_tray', 409)
            if is_possible_back_source(db, front_id):
                raise Problem('possibly_already_printed', 409)
            return 200, asdict(mark_spoiled(db, front_id, body['reason']))

    def load(self, db, body):
        fields(body, ('proof_id', 'batch', 'mode', 'turn'), ('front_ids',))
        proof_id = integer(body['proof_id'], 'proof_id', 1)
        batch = token(body['batch'], 'batch')
        facts = TurnoverFacts(text(body['mode'], 'mode'), text(body['turn'], 'turn'))
        front_ids = None
        if 'front_ids' in body:
            front_ids = [integer(value, 'front_id', 1) for value in array(body['front_ids'], 'front_ids')]
        guard_tray_change(db, self.server.recovery_ledger, facts.mode)
        with transaction(db, write=True):
            result = load_tray(db, proof_id, batch, facts, front_ids, partial(is_possible_back_source, db))
        return 201, asdict(result)

    def observe(self, db, body):
        fields(body, ('load_id', 'position', 'mark'))
        observation = TrayObservation(integer(body['load_id'], 'load_id', 1),
                                      integer(body['position'], 'position'), parse_front_mark(body['mark']))
        guard_tray_change(db, self.server.recovery_ledger, None)
        with transaction(db, write=True):
            return 200, asdict(record_observation(db, observation))

    def issue_requirements(self, proof_id, origins):
        return self.server.proof_client.require('POST', f'/proofs/{proof_id}/back-requirements',
                                                {'origins': origins})

    def print_back(self, db, body):
        fields(body, ('proof_id', 'request'))
        proof_id = integer(body['proof_id'], 'proof_id', 1)
        request = token(body['request'], 'request')
        trial = trial_back_print(db, self.server.recovery_ledger, self.server.press_device,
                                 self.issue_requirements, proof_id, request)
        if trial is not None:
            return trial
        result = continue_back_print(db, request, proof_id, self.issue_requirements, self.server.before_commit)
        return 200, receipt_view(result)

    def enable_recovery(self, db, body):
        fields(body, ('proof_id', 'batch', 'load_id'))
        proof_id = integer(body['proof_id'], 'proof_id', 1)
        batch = token(body['batch'], 'batch')
        load_id = integer(body['load_id'], 'load_id', 1)
        with transaction(db):
            entry = enable_recovery_batch(
                db, self.server.recovery_ledger, proof_id, batch, load_id,
                self.server.database_path, self.server.backup_directory,
            )
        from recovery.enable import recovery_view
        return 201, recovery_view(entry)

    def recover(self, batch):
        status, view = recover_batch(
            self.server.database_path, self.server.recovery_ledger, self.server.press_device,
            self.server.proof_client, self.server.acceptance_path, batch,
        )
        return status, view


def serve_press(database_path, acceptance_path, proof_client, port=0, *, before_commit=None,
                device_url=None, backup_directory=None, ledger_path=None):
    from pathlib import Path
    initialize(database_path, PRESS_SCHEMA)
    initialize(acceptance_path, ACCEPTANCE_SCHEMA)
    database_path = Path(database_path)
    backup_directory = Path(backup_directory) if backup_directory else database_path.parent / 'recovery-backups'
    ledger_path = Path(ledger_path) if ledger_path else database_path.parent / 'recovery-ledger.json'
    press_device = PressDevice(device_url) if device_url else None
    return loopback_server(
        PressRequestHandler, port, database_path=database_path,
        acceptance_path=acceptance_path, proof_client=proof_client, before_commit=before_commit,
        recovery_ledger=RecoveryLedger(ledger_path), press_device=press_device,
        backup_directory=backup_directory,
    )
