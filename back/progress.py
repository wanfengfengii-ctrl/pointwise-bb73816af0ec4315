from back.admission import decide_back_print
from back.impression import commit_back_impression
from back.receipts import BackReceipt, read_receipt
from back.requests import read_back_request, record_pending, register_back_request, require_same_request
from front.impression import read_front_impression
from storage import transaction
from tray.evidence import compatible_top_impressions
from tray.loading import read_current_load
from wire import Problem


def existing_receipt(db, request, proof_id):
    existing = read_back_request(db, request)
    if existing is None:
        return None
    require_same_request(existing, proof_id)
    result = read_receipt(db, request)
    return result if isinstance(result, BackReceipt) else None


def stamp(load):
    return None if load is None else load.stamp()


def continue_back_print(db, request, proof_id, issue_requirements, before_commit=None):
    with transaction(db):
        issued_receipt = existing_receipt(db, request, proof_id)
        if issued_receipt is not None:
            return issued_receipt
        evidence_load = read_current_load(db)
        front_ids = ()
        if evidence_load is not None and evidence_load.proof_id == proof_id:
            front_ids = compatible_top_impressions(evidence_load.evidence)
        tops = tuple(read_front_impression(db, front_id) for front_id in front_ids)

    origins = list(dict.fromkeys(paper.origin for paper in tops))
    issued = issue_requirements(proof_id, origins)
    if issued['proof_id'] != proof_id:
        raise Problem('requirements_proof_mismatch', 502)
    decision = decide_back_print(issued['requirements'], tops)

    with transaction(db, write=True):
        registered = register_back_request(db, request, proof_id)
        issued_receipt = existing_receipt(db, request, proof_id)
        if issued_receipt is not None:
            return issued_receipt

    if before_commit is not None:
        before_commit(registered, decision)

    with transaction(db, write=True):
        issued_receipt = existing_receipt(db, request, proof_id)
        if issued_receipt is not None:
            return issued_receipt
        live_load = read_current_load(db)
        if stamp(live_load) != stamp(evidence_load):
            return record_pending(db, registered, 'tray_changed')
        if decision.back is None:
            return record_pending(db, registered, decision.reason)
        return commit_back_impression(db, registered, decision, live_load)
