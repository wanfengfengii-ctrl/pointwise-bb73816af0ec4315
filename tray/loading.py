import json
from dataclasses import dataclass

from front.impression import read_front_impression
from front.spoilage import is_loadable_impression
from tray.evidence import TrayEvidence
from tray.turnover import TurnoverFacts, ordered_stack_after_turn, orders_after_reload
from wire import Problem


@dataclass(frozen=True)
class TrayLoad:
    load_id: int
    proof_id: int
    batch: str
    facts: TurnoverFacts
    evidence: TrayEvidence
    version: int

    def stamp(self):
        return self.load_id, self.version


def read_current_load(db):
    row = db.execute('SELECT * FROM tray_loads ORDER BY load_id DESC LIMIT 1').fetchone()
    if row is None:
        return None
    return TrayLoad(
        row['load_id'], row['proof_id'], row['batch'], TurnoverFacts(row['mode'], row['turn']),
        TrayEvidence(tuple(tuple(order) for order in json.loads(row['orders']))), row['version'],
    )


def eligible_papers(db, front_ids, proof_id, batch):
    impressions = [read_front_impression(db, front_id) for front_id in front_ids]
    if any(item.proof_id != proof_id or item.batch != batch for item in impressions):
        raise Problem('mixed_load', 409)
    if any(not is_loadable_impression(item) for item in impressions):
        raise Problem('spoiled_load', 409)
    return impressions


def load_tray(db, proof_id, batch, facts, front_ids, previously_printed):
    if front_ids is not None and len(set(front_ids)) != len(front_ids):
        raise Problem('duplicate_front_impression')
    if facts.mode == 'whole-stack':
        if not front_ids:
            raise Problem('invalid_initial_load')
        impressions = eligible_papers(db, front_ids, proof_id, batch)
        if len({item.position for item in impressions}) != len(impressions):
            raise Problem('duplicate_proof_position', 409)
        if any(previously_printed(front_id) for front_id in front_ids):
            raise Problem('possibly_already_printed', 409)
        orders = ordered_stack_after_turn(impressions, facts)
    elif facts.mode == 'reload':
        current = read_current_load(db)
        if current is None or (current.proof_id, current.batch, current.facts.turn) != (proof_id, batch, facts.turn):
            raise Problem('reload_not_current_batch', 409)
        if front_ids is not None:
            eligible_papers(db, front_ids, proof_id, batch)
        declared = None if front_ids is None else set(front_ids)
        orders = orders_after_reload(current.evidence.orders, declared)
    else:
        raise Problem('invalid_load_mode')
    encoded = json.dumps(orders)
    result = db.execute(
        '''INSERT INTO tray_loads (proof_id, batch, mode, turn, initial_orders, orders, version)
           VALUES (?, ?, ?, ?, ?, ?, 0)''',
        (proof_id, batch, facts.mode, facts.turn, encoded, encoded),
    )
    return TrayLoad(result.lastrowid, proof_id, batch, facts, TrayEvidence(orders), 0)
