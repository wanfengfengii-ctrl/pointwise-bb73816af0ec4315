from back.admission import decide_back_print
from back.impression import commit_back_impression
from back.receipts import BackReceipt, read_receipt, receipt_view
from back.requests import read_back_request, register_back_request
from front.impression import read_front_impression
from storage import transaction
from tray.evidence import compatible_top_impressions
from tray.loading import read_current_load
from wire import Problem

from recovery.ledger import device_token


def _active_entry(ledger, proof_id):
    entry = ledger.active_batch()
    if entry is None or entry.proof_id != proof_id:
        return None
    return entry


def _top_impressions(db, entry):
    current = read_current_load(db)
    if current is None or current.load_id != entry.load_id:
        raise Problem('recovery_tray_locked', 409)
    top_ids = compatible_top_impressions(current.evidence)
    if not top_ids:
        raise Problem('empty_tray', 409)
    return current, tuple(read_front_impression(db, front_id) for front_id in top_ids)


def _local_receipt(db, request):
    if read_back_request(db, request) is None:
        return None
    saved = read_receipt(db, request)
    return saved if isinstance(saved, BackReceipt) else None


def _pending_body(proof_id, request, reason):
    return {'request': request, 'proof_id': proof_id, 'reason': reason, 'status': 'pending'}


def trial_back_print(db, ledger, device, issue_requirements, proof_id, request):
    entry = _active_entry(ledger, proof_id)
    if entry is None:
        return None

    # 已成立首执（含接回重建的）一律同号同参复领，不再次落压。
    saved = _local_receipt(db, request)
    if saved is not None:
        return 200, receipt_view(saved)

    confirmed_requests = {item['request'] for item in entry.confirmed}
    unresolved = tuple(name for name in entry.intended if name not in confirmed_requests)
    if unresolved and not entry.restored:
        # 备份已替换但接回尚未执行：不首次背压。
        if request in entry.intended:
            return 202, _pending_body(proof_id, request, 'recovery_pending')
        return 202, _pending_body(proof_id, request, 'recovery_blocked')
    if unresolved and entry.restored and request not in entry.intended:
        # 接回已执行但仍有待续印原号：陌生新首压继续拦下。
        return 202, _pending_body(proof_id, request, 'recovery_blocked')

    with transaction(db, write=True):
        current, tops = _top_impressions(db, entry)
        register_back_request(db, request, proof_id)

    origins = list(dict.fromkeys(paper.origin for paper in tops))
    issued = issue_requirements(proof_id, origins)
    decision = decide_back_print(issued['requirements'], tops)
    if decision.back is None:
        ledger.note_intended(entry.batch, request)
        return 202, _pending_body(proof_id, request, decision.reason)
    top = sorted(tops, key=lambda paper: (paper.position, paper.front_id))[0]

    ledger.note_intended(entry.batch, request)
    if device is None:
        raise Problem('press_device_unconfigured', 503)
    token = device_token(proof_id, entry.batch, request)
    status, device_result = device.press(token, top.mark, decision.back)
    if status is None:
        # 断答：是否真正落压只能由设备核实，本地不记实压。
        return 202, _pending_body(proof_id, request, 'device_reply_lost')
    if status == 409:
        raise Problem('request_parameters_changed', 409)
    if status not in (200, 201):
        raise Problem('device_rejected', 502)
    if (device_result['mark'], device_result['back']) != (top.mark, decision.back):
        raise Problem('device_result_mismatch', 502)

    with transaction(db, write=True):
        existing = _local_receipt(db, request)
        if existing is not None:
            return 200, receipt_view(existing)
        live_load = read_current_load(db)
        if live_load is None or live_load.load_id != entry.load_id:
            raise Problem('recovery_tray_locked', 409)
        registered = register_back_request(db, request, proof_id)
        receipt = commit_back_impression(db, registered, decision, live_load)
    ledger.note_confirmed(entry.batch, {
        'request': request,
        'device_sequence': device_result['device_sequence'],
        'front_id': top.front_id,
        'mark': top.mark,
        'back': decision.back,
        'origin': top.origin,
    })
    ledger.resolve_intended(entry.batch, request)
    return 200, receipt_view(receipt)
