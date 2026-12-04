from dataclasses import dataclass

from back.receipts import BackReceipt, store_first_receipt
from tray.remainder import advance_tray_after_impression, store_remaining_evidence
from wire import Problem


@dataclass(frozen=True)
class BackImpression:
    sequence: int
    request: str
    proof_id: int
    back: str
    load_id: int
    evidence_version: int


def commit_back_impression(db, request, decision, load):
    remaining = advance_tray_after_impression(load.evidence)
    result = db.execute(
        '''INSERT INTO back_impressions (request, proof_id, back, load_id, evidence_version)
           VALUES (?, ?, ?, ?, ?)''',
        (request.request, request.proof_id, decision.back, load.load_id, load.version),
    )
    sequence = result.lastrowid
    db.executemany('INSERT INTO back_sources (sequence, front_id) VALUES (?, ?)',
                   [(sequence, front_id) for front_id in decision.front_ids])
    receipt = store_first_receipt(db, BackReceipt(
        request.request, request.proof_id, sequence, decision.back,
        decision.origins, decision.front_ids, load.load_id, load.version,
    ))
    store_remaining_evidence(db, load, remaining)
    return receipt


def read_back_impression(db, sequence):
    row = db.execute('SELECT * FROM back_impressions WHERE sequence = ?', (sequence,)).fetchone()
    if row is None:
        raise Problem('back_impression_not_found', 404)
    return BackImpression(**dict(row))


def list_back_impressions(db):
    return [BackImpression(**dict(row)) for row in db.execute('SELECT * FROM back_impressions ORDER BY sequence')]


def is_possible_back_source(db, front_id):
    return db.execute('SELECT 1 FROM back_sources WHERE front_id = ? LIMIT 1', (front_id,)).fetchone() is not None
