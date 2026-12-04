import json
from dataclasses import asdict, dataclass

from proof.pairing import SheetPair, decode_pairs
from proof.revisions import read_previewed_revision
from storage import transaction
from wire import Problem


@dataclass(frozen=True)
class FrozenProof:
    proof_id: int
    revision_id: int
    manuscript: str
    paper: str
    turn: str
    sheets: tuple[SheetPair, ...]


def freeze_proof(db, revision_id):
    with transaction(db, write=True):
        issued = db.execute('SELECT proof_id FROM frozen_proofs WHERE revision_id = ?', (revision_id,)).fetchone()
        if issued is not None:
            return read_frozen_proof(db, issued['proof_id'])
        revision = read_previewed_revision(db, revision_id)
        result = db.execute(
            '''INSERT INTO frozen_proofs (revision_id, manuscript, paper, turn, sheets)
               VALUES (?, ?, ?, ?, ?)''',
            (revision_id, revision.manuscript, revision.paper, revision.turn,
             json.dumps([asdict(sheet) for sheet in revision.sheets])),
        )
        return FrozenProof(result.lastrowid, revision_id, revision.manuscript, revision.paper, revision.turn, revision.sheets)


def read_frozen_proof(db, proof_id):
    row = db.execute('SELECT * FROM frozen_proofs WHERE proof_id = ?', (proof_id,)).fetchone()
    if row is None:
        raise Problem('proof_not_found', 404)
    return FrozenProof(
        row['proof_id'], row['revision_id'], row['manuscript'], row['paper'], row['turn'],
        decode_pairs(json.loads(row['sheets'])),
    )


def issued_back_requirements(db, proof_id, origins):
    proof = read_frozen_proof(db, proof_id)
    requested = set(origins)
    if len(requested) != len(origins):
        raise Problem('duplicate_origin')
    requirements = {sheet.origin: sheet.back for sheet in proof.sheets if sheet.origin in requested}
    if requirements.keys() != requested:
        raise Problem('origin_outside_proof', 409)
    return {'proof_id': proof.proof_id, 'requirements': requirements}


def front_plan(proof):
    return {
        'proof_id': proof.proof_id,
        'turn': proof.turn,
        'sheets': [{'origin': sheet.origin, 'front': sheet.front} for sheet in proof.sheets],
    }
