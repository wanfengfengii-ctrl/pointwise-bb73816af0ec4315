import json

from tray.evidence import TrayEvidence
from wire import Problem


def advance_tray_after_impression(evidence):
    if not evidence.orders or any(not order for order in evidence.orders):
        raise Problem('empty_tray', 409)
    return TrayEvidence(tuple(dict.fromkeys(order[1:] for order in evidence.orders)))


def store_remaining_evidence(db, load, remaining):
    result = db.execute(
        '''UPDATE tray_loads SET orders = ?, version = version + 1
           WHERE load_id = ? AND version = ?''',
        (json.dumps(remaining.orders), load.load_id, load.version),
    )
    if result.rowcount != 1:
        raise Problem('tray_changed', 409)
