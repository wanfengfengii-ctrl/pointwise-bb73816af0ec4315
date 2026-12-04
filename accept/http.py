from dataclasses import asdict

from accept.history import get_acceptance_history
from accept.intake import SampleSubmission, accept_sample
from wire import fields, integer, text, token


def handle_accept(press_db, accepted_db, proof_client, body):
    fields(body, ('proof_id', 'front_id', 'request', 'front', 'back', 'mark'))
    sample = SampleSubmission(
        integer(body['proof_id'], 'proof_id', 1), integer(body['front_id'], 'front_id', 1),
        token(body['request'], 'request'), text(body['front'], 'front'),
        text(body['back'], 'back'), text(body['mark'], 'mark'),
    )

    def read_frozen(proof_id):
        return proof_client.require('GET', f'/proofs/{proof_id}')

    return 201, asdict(accept_sample(press_db, accepted_db, sample, read_frozen))


def handle_history(accepted_db, acceptance_id):
    return 200, asdict(get_acceptance_history(accepted_db, acceptance_id))
