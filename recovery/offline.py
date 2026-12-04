import json
from dataclasses import asdict

from storage import transaction
from wire import Problem


def offline_accept(ledger, accepted_db, sample, read_frozen):
    """印台库不可读写时的首次点收；依据齐全则落为待核点收，不占实体或实压序。"""
    entry = ledger.active_batch()
    if entry is None or entry.proof_id != sample.proof_id:
        raise Problem('recovery_unavailable', 503)
    if sample.front_id not in entry.order:
        raise Problem('sample_outside_receipt', 409)
    index = entry.order.index(sample.front_id)
    if sample.mark != entry.marks[index]:
        raise Problem('sample_front_mismatch', 409)
    frozen = read_frozen(sample.proof_id)
    sheet = next((item for item in frozen['sheets'] if item['origin'] == entry.origins[index]), None)
    if sheet is None or sheet['front'] != sample.front or sheet['back'] != sample.back:
        raise Problem('sample_back_mismatch', 409)

    payload = {
        'front': {
            'front_id': sample.front_id,
            'proof_id': sample.proof_id,
            'batch': entry.batch,
            'position': index,
            'origin': entry.origins[index],
            'front': sample.front,
            'turn': frozen['turn'],
            'mark': sample.mark,
            'spoiled_reason': None,
        },
        'back': {
            'sequence': None,
            'request': sample.request,
            'proof_id': sample.proof_id,
            'back': sample.back,
            'load_id': entry.load_id,
            'evidence_version': None,
        },
        'observed': {'code': sample.mark, 'front': sample.front},
        'receipt': {
            'request': sample.request,
            'proof_id': sample.proof_id,
            'sequence': None,
            'back': sample.back,
            'possible_origins': [entry.origins[index]],
            'possible_fronts': [sample.front_id],
            'load_id': entry.load_id,
            'evidence_version': None,
        },
        'frozen': frozen,
    }
    with transaction(accepted_db, write=True):
        conflict = accepted_db.execute(
            '''SELECT 1 FROM accepted_proofs WHERE front_id = ?
               UNION ALL SELECT 1 FROM provisional_acceptances WHERE front_id = ?
               UNION ALL SELECT 1 FROM provisional_acceptances WHERE request = ? LIMIT 1''',
            (sample.front_id, sample.front_id, sample.request),
        ).fetchone()
        if conflict is not None:
            raise Problem('already_accepted', 409)
        # 待核点收使用独立的高位 ID 号段，避免与正式点收的自增 ID 冲突。
        # 转正后待核行会删除，因此连同映射表已占用的高位 ID 一起取最大值。
        current_max = accepted_db.execute(
            '''SELECT MAX(value) FROM (
                   SELECT MAX(acceptance_id) AS value FROM provisional_acceptances
                   UNION ALL SELECT MAX(provisional_id) AS value FROM provisional_id_mappings
               )'''
        ).fetchone()[0]
        floor = max(1000000001, (current_max or 1000000000) + 1)
        saved = accepted_db.execute(
            '''INSERT INTO provisional_acceptances
               (acceptance_id, proof_id, recovery_batch, front_id, request, sample, payload)
               VALUES (?, ?, ?, ?, ?, ?, ?)''',
            (floor, sample.proof_id, entry.batch, sample.front_id, sample.request,
             json.dumps(_sample_dict(sample)), json.dumps(payload)),
        )
        acceptance_id = saved.lastrowid
    payload['acceptance_id'] = acceptance_id
    payload['proof_id'] = sample.proof_id
    payload['status'] = 'provisional'
    return 202, payload


def _sample_dict(sample):
    return {
        'proof_id': sample.proof_id,
        'front_id': sample.front_id,
        'request': sample.request,
        'front': sample.front,
        'back': sample.back,
        'mark': sample.mark,
    }


def read_provisional(db, acceptance_id):
    mapping = db.execute(
        'SELECT acceptance_id FROM provisional_id_mappings WHERE provisional_id = ?',
        (acceptance_id,),
    ).fetchone()
    if mapping is not None:
        from accept.closeout import read_accepted_proof
        return asdict(read_accepted_proof(db, mapping['acceptance_id']))
    row = db.execute('SELECT proof_id, payload FROM provisional_acceptances WHERE acceptance_id = ?',
                     (acceptance_id,)).fetchone()
    if row is None:
        return None
    payload = json.loads(row['payload'])
    payload['acceptance_id'] = acceptance_id
    payload['proof_id'] = row['proof_id']
    payload['status'] = 'provisional'
    return payload


def provisional_id_exists(db, acceptance_id):
    return db.execute(
        '''SELECT 1 FROM provisional_id_mappings WHERE provisional_id = ?
           UNION ALL SELECT 1 FROM provisional_acceptances WHERE acceptance_id = ? LIMIT 1''',
        (acceptance_id, acceptance_id),
    ).fetchone() is not None


def handle_offline_history(accepted_db, acceptance_id):
    return read_provisional(accepted_db, acceptance_id)
