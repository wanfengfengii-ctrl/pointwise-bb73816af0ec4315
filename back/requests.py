from dataclasses import dataclass, replace

from wire import Problem


@dataclass(frozen=True)
class BackRequest:
    request: str
    proof_id: int
    reason: str


def read_back_request(db, request):
    row = db.execute('SELECT request, proof_id, reason FROM back_requests WHERE request = ?', (request,)).fetchone()
    return None if row is None else BackRequest(**dict(row))


def require_same_request(existing, proof_id):
    if existing.proof_id != proof_id:
        raise Problem('request_parameters_changed', 409)


def register_back_request(db, request, proof_id):
    existing = read_back_request(db, request)
    if existing is not None:
        require_same_request(existing, proof_id)
        return existing
    reason = 'awaiting_press'
    db.execute('INSERT INTO back_requests (request, proof_id, reason) VALUES (?, ?, ?)', (request, proof_id, reason))
    return BackRequest(request, proof_id, reason)


def record_pending(db, request, reason):
    db.execute('UPDATE back_requests SET reason = ? WHERE request = ?', (reason, request.request))
    return replace(request, reason=reason)
