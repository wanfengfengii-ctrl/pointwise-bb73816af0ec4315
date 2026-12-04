import json
from dataclasses import asdict, dataclass

from back.requests import read_back_request
from wire import Problem


@dataclass(frozen=True)
class BackReceipt:
    request: str
    proof_id: int
    sequence: int
    back: str
    possible_origins: tuple[str, ...]
    possible_fronts: tuple[int, ...]
    load_id: int
    evidence_version: int


def store_first_receipt(db, receipt):
    db.execute('INSERT INTO back_receipts (request, sequence, payload) VALUES (?, ?, ?)',
               (receipt.request, receipt.sequence, json.dumps(asdict(receipt))))
    return receipt


def read_receipt(db, request):
    saved = db.execute('SELECT payload FROM back_receipts WHERE request = ?', (request,)).fetchone()
    if saved is not None:
        payload = json.loads(saved['payload'])
        payload['possible_origins'] = tuple(payload['possible_origins'])
        payload['possible_fronts'] = tuple(payload['possible_fronts'])
        return BackReceipt(**payload)
    pending = read_back_request(db, request)
    if pending is None:
        raise Problem('back_request_not_found', 404)
    return pending


def receipt_view(receipt):
    payload = asdict(receipt)
    payload['status'] = 'printed' if isinstance(receipt, BackReceipt) else 'pending'
    return payload
