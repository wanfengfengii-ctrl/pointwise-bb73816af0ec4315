import sqlite3
from dataclasses import asdict

from accept.history import get_acceptance_history
from accept.intake import SampleSubmission, accept_sample
from recovery.offline import offline_accept
from wire import Problem, fields, integer, text, token


def _parse_sample(body):
    fields(body, ('proof_id', 'front_id', 'request', 'front', 'back', 'mark'))
    return SampleSubmission(
        integer(body['proof_id'], 'proof_id', 1), integer(body['front_id'], 'front_id', 1),
        token(body['request'], 'request'), text(body['front'], 'front'),
        text(body['back'], 'back'), text(body['mark'], 'mark'),
    )


def handle_accept(press_db, accepted_db, proof_client, body, ledger=None):
    sample = _parse_sample(body)

    def read_frozen(proof_id):
        return proof_client.require('GET', f'/proofs/{proof_id}')

    try:
        return 201, asdict(accept_sample(press_db, accepted_db, sample, read_frozen))
    except Problem as exc:
        # 试印受理中原号在印台库内尚无实压（甚至尚未登记）：依据齐全也只能先作待核点收。
        if ledger is not None and exc.code in ('missing_impression', 'back_request_not_found') \
                and ledger.active_batch() is not None:
            return offline_accept(ledger, accepted_db, sample, read_frozen)
        raise
    except sqlite3.OperationalError as exc:
        if ledger is None or getattr(exc, 'sqlite_errorname', '') not in (
                'SQLITE_CANTOPEN', 'SQLITE_NOTADB', 'SQLITE_IOERR', 'SQLITE_DISKERROR'):
            raise
        return offline_accept(ledger, accepted_db, sample, read_frozen)


def handle_history(accepted_db, acceptance_id):
    # 待核点收可能与正式件共享过 ID 号段，先查映射再查正式件。
    from recovery.offline import provisional_id_exists
    if provisional_id_exists(accepted_db, acceptance_id):
        from recovery.offline import read_provisional
        return 200, read_provisional(accepted_db, acceptance_id)
    return 200, asdict(get_acceptance_history(accepted_db, acceptance_id))
