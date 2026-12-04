import json

from back.impression import commit_back_impression
from back.receipts import BackReceipt, read_receipt
from storage import connect, transaction
from tray.loading import read_current_load
from wire import Problem


def recover_batch(press_path, ledger, device, proof_client, acceptance_path, batch):
    entry = ledger.require(batch)

    presses = device.list_presses()
    order = list(entry.order)
    marks = list(entry.marks)

    # 按盘顶顺序逐张核对设备落压；已成立过的本地实压直接占用盘位。
    plan = []                       # (request, device_row, front_id, origin, back, mark)
    used_requests = set()
    for index, front_id in enumerate(order):
        origin = entry.origins[index]
        back = _expected_back(proof_client, entry, origin)
        mark = marks[index]
        # 盘位优先：该盘顶位置对应的设备落压由辨记和背版唯一锁定。
        matching = [row for row in presses
                    if row['token'].startswith(f'recovery:{entry.proof_id}:{batch}:')
                    and row['mark'] == mark and row['back'] == back]
        if not matching:
            break
        if len(matching) != 1:
            raise Problem('recovery_ambiguous_device_record', 409)
        row = matching[0]
        request = row['token'].rsplit(':', 1)[1]
        if request in used_requests:
            raise Problem('recovery_device_record_conflict', 409)
        # 本地若仍保留该盘位实压，其原号必须与设备记录一致；备份回滚后无记录则跳过。
        saved_request = _local_request_for_front(press_path, entry, front_id)
        if saved_request is not None and saved_request != request:
            raise Problem('recovery_local_record_conflict', 409)
        plan.append((request, row, front_id, origin, back, mark))
        used_requests.add(request)

    confirmed_requests = {item[0] for item in plan}
    with connect(press_path) as db:
        from back.requests import read_back_request, register_back_request
        # 备份可能回滚掉受理登记：把台账中的受理原号补建回印台库，保证查号不 404。
        with transaction(db, write=True):
            for request in entry.intended:
                if read_back_request(db, request) is None:
                    register_back_request(db, request, entry.proof_id)

        for offset, (request, row, front_id, origin, back, mark) in enumerate(plan):
            saved = read_receipt(db, request) if read_back_request(db, request) is not None else None
            if isinstance(saved, BackReceipt):
                if saved.sequence != entry.base_sequence + offset + 1 or saved.back != back \
                        or front_id not in saved.possible_fronts:
                    raise Problem('recovery_local_record_conflict', 409)
                continue
            current = read_current_load(db)
            if current is None or current.load_id != entry.load_id:
                raise Problem('recovery_load_missing', 409)
            decision = _Decision(back, (origin,), (front_id,))
            with transaction(db, write=True):
                registered = register_back_request(db, request, entry.proof_id)
                commit_back_impression(db, registered, decision, current)
            ledger.note_confirmed(batch, {
                'request': request,
                'device_sequence': row['device_sequence'],
                'front_id': front_id,
                'mark': mark,
                'back': back,
                'origin': origin,
            })

        for item in _read_provisional(acceptance_path, batch):
            if item['request'] in confirmed_requests:
                _finalize_provisional(acceptance_path, item, entry, plan)
    refreshed = ledger.require(batch)
    # 受理过但尚未核实成实压的原号仍待核：设备落压前断答时返回 202。
    outstanding = tuple(request for request in refreshed.intended
                        if request not in confirmed_requests)
    # 试印盘序在启用时已唯一确定：已核实张数之外的盘顶余纸可直接给出。
    remaining = list(order[len(plan):])
    if outstanding:
        # 已核实原号移出受理名单，待续印原号保留，使接回后可从实际未压盘顶原参续印。
        ledger.retain_outstanding(batch, outstanding)
        status = 202
    else:
        status = 200
        ledger.mark_recovered(batch)
        refreshed = ledger.require(batch)
    return status, _view(refreshed, remaining)


def _local_request_for_front(press_path, entry, front_id):
    with connect(press_path) as db:
        row = db.execute(
            '''SELECT br.request FROM back_sources bs
               JOIN back_impressions bi ON bi.sequence = bs.sequence
               JOIN back_requests br ON br.request = bi.request
               WHERE bs.front_id = ? AND bi.load_id = ?''',
            (front_id, entry.load_id),
        ).fetchone()
        return None if row is None else row['request']


def _expected_back(proof_client, entry, origin):
    issued = proof_client.require('POST', f"/proofs/{entry.proof_id}/back-requirements",
                                  {'origins': [origin]})
    return issued['requirements'][origin]


class _Decision:
    def __init__(self, back, origins, front_ids):
        self.back = back
        self.origins = origins
        self.front_ids = front_ids


def _view(entry, remaining_front_ids):
    # 实压序沿用印台编号口径，按盘序从本批基底连续递增；设备流水仅用于对账。
    return {
        'status': 'recovered' if entry.recovered else 'pending',
        'proof_id': entry.proof_id,
        'batch': entry.batch,
        'load_id': entry.load_id,
        'confirmed_sequences': [entry.base_sequence + index + 1
                                for index in range(len(entry.confirmed))],
        'remaining_front_ids': remaining_front_ids,
    }


def _read_provisional(acceptance_path, batch):
    with connect(acceptance_path) as db:
        rows = db.execute(
            'SELECT * FROM provisional_acceptances WHERE recovery_batch = ? ORDER BY acceptance_id',
            (batch,),
        ).fetchall()
        return [dict(row) for row in rows]


def _finalize_provisional(acceptance_path, item, entry, plan):
    match = next(record for record in plan if record[0] == item['request'])
    request, row, front_id, origin, back, mark = match
    sequence = entry.base_sequence + plan.index(match) + 1
    with connect(acceptance_path) as accepted_db:
        payload = json.loads(item['payload'])
        payload['back']['sequence'] = sequence
        payload['back']['request'] = request
        payload['back']['back'] = back
        payload['back']['load_id'] = entry.load_id
        payload['receipt']['sequence'] = sequence
        payload['receipt']['request'] = request
        payload['receipt']['back'] = back
        payload['receipt']['possible_origins'] = [origin]
        payload['receipt']['possible_fronts'] = [front_id]
        payload['receipt']['load_id'] = entry.load_id
        with transaction(accepted_db, write=True):
            duplicated = accepted_db.execute(
                'SELECT 1 FROM accepted_proofs WHERE front_id = ? OR sequence = ?',
                (front_id, sequence),
            ).fetchone()
            if duplicated is not None:
                raise Problem('already_accepted', 409)
            saved = accepted_db.execute(
                'INSERT INTO accepted_proofs (proof_id, front_id, sequence, payload) VALUES (?, ?, ?, ?)',
                (entry.proof_id, front_id, sequence, json.dumps(payload)),
            )
            accepted_db.execute(
                '''INSERT OR IGNORE INTO provisional_id_mappings (provisional_id, acceptance_id)
                   VALUES (?, ?)''',
                (item['acceptance_id'], saved.lastrowid),
            )
            accepted_db.execute('DELETE FROM provisional_acceptances WHERE acceptance_id = ?',
                                (item['acceptance_id'],))
