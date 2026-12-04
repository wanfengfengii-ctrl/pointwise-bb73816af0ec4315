import json
from dataclasses import dataclass, replace

from front.impression import read_front_impression
from front.marks import FrontMark, matches_front_mark
from tray.evidence import filter_orders
from tray.loading import read_current_load
from wire import Problem


@dataclass(frozen=True)
class TrayObservation:
    load_id: int
    position: int
    mark: FrontMark


def record_observation(db, observation):
    current = read_current_load(db)
    if current is None or current.load_id != observation.load_id:
        raise Problem('old_load_observation', 409)
    candidates = {
        order[observation.position]
        for order in current.evidence.orders if observation.position < len(order)
    }
    matches = {
        front_id for front_id in candidates
        if matches_front_mark(observation.mark, read_front_impression(db, front_id).recorded_mark())
    }
    narrowed = filter_orders(current.evidence, observation.position, matches.__contains__)
    if not narrowed.orders:
        raise Problem('conflicting_observation', 409)
    version = current.version + 1
    db.execute(
        'INSERT INTO tray_observations (load_id, version, position, code, front) VALUES (?, ?, ?, ?, ?)',
        (current.load_id, version, observation.position, observation.mark.code, observation.mark.front),
    )
    db.execute('UPDATE tray_loads SET orders = ?, version = ? WHERE load_id = ?',
               (json.dumps(narrowed.orders), version, current.load_id))
    return replace(current, evidence=narrowed, version=version)
