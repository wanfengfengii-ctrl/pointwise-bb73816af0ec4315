from front.impression import read_front_impression
from tray.loading import read_current_load
from wire import Problem

from recovery.backup import snapshot_press_database


def enable_recovery_batch(db, ledger, proof_id, batch, load_id, database_path, backup_directory):
    current = read_current_load(db)
    if current is None or current.load_id != load_id:
        raise Problem('recovery_load_not_current', 409)
    if current.proof_id != proof_id or current.batch != batch:
        raise Problem('recovery_batch_mismatch', 409)
    # 盘序须已唯一确定：只剩一种相容顺序且盘中仍有纸。
    orders = current.evidence.orders
    if len(orders) != 1 or not orders[0]:
        raise Problem('recovery_tray_order_uncertain', 409)
    order = tuple(orders[0])
    impressions = [read_front_impression(db, front_id) for front_id in order]
    marks = tuple(item.mark for item in impressions)
    if len(set(marks)) != len(marks):
        raise Problem('recovery_duplicate_mark', 409)
    # 该批尚没有任何背面实压：检查当前装盘（含已移出盘顶的纸张）是否留下实压记录。
    pressed = db.execute(
        '''SELECT 1 FROM back_impressions WHERE load_id = ? LIMIT 1''',
        (current.load_id,),
    ).fetchone()
    if pressed is not None:
        raise Problem('recovery_already_pressed', 409)
    if ledger.active_batch() is not None:
        raise Problem('recovery_batch_active', 409)
    base_sequence = db.execute('SELECT COALESCE(MAX(sequence), 0) AS value FROM back_impressions').fetchone()['value']
    origins = tuple(item.origin for item in impressions)
    backup_path = snapshot_press_database(database_path, backup_directory, batch)
    return ledger.create(batch, proof_id, load_id, order, marks, origins, base_sequence, backup_path)


def recovery_view(entry):
    return {
        'status': 'enabled',
        'proof_id': entry.proof_id,
        'batch': entry.batch,
        'load_id': entry.load_id,
    }


def guard_tray_change(db, ledger, mode):
    """试印逐张背压，中途不换盘。"""
    active = ledger.active_batch()
    if active is None:
        return
    current = read_current_load(db)
    if current is None:
        return
    if mode is not None:
        raise Problem('recovery_tray_locked', 409)
    if current.load_id == active.load_id:
        raise Problem('recovery_tray_locked', 409)


def is_recovery_tray(db, ledger, proof_id):
    active = ledger.active_batch()
    if active is None or active.proof_id != proof_id:
        return False
    current = read_current_load(db)
    return current is not None and current.load_id == active.load_id
