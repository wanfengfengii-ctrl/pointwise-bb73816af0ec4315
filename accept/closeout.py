import json
from dataclasses import asdict, dataclass

from storage import transaction
from wire import Problem


@dataclass(frozen=True)
class AcceptedProof:
    acceptance_id: int
    proof_id: int
    front: dict
    back: dict
    observed: dict
    receipt: dict
    frozen: dict


def close_acceptance(db, matched, frozen):
    payload = {
        'front': asdict(matched.front),
        'back': asdict(matched.impression),
        'observed': asdict(matched.observed),
        'receipt': json.loads(json.dumps(asdict(matched.receipt))),
        'frozen': frozen,
    }
    with transaction(db, write=True):
        used = db.execute('SELECT 1 FROM accepted_proofs WHERE front_id = ? OR sequence = ?',
                          (matched.front.front_id, matched.impression.sequence)).fetchone()
        if used is not None:
            raise Problem('already_accepted', 409)
        saved = db.execute(
            'INSERT INTO accepted_proofs (proof_id, front_id, sequence, payload) VALUES (?, ?, ?, ?)',
            (matched.proof_id, matched.front.front_id, matched.impression.sequence, json.dumps(payload)),
        )
        return AcceptedProof(saved.lastrowid, matched.proof_id, **payload)


def read_accepted_proof(db, acceptance_id):
    row = db.execute('SELECT proof_id, payload FROM accepted_proofs WHERE acceptance_id = ?', (acceptance_id,)).fetchone()
    if row is None:
        raise Problem('acceptance_not_found', 404)
    return AcceptedProof(acceptance_id, row['proof_id'], **json.loads(row['payload']))
