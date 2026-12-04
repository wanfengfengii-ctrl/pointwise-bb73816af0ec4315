from front.impression import read_front_impression
from wire import Problem, text


def is_loadable_impression(impression):
    return impression.spoiled_reason is None


def mark_spoiled(db, front_id, reason):
    reason = text(reason, 'reason')
    impression = read_front_impression(db, front_id)
    if impression.spoiled_reason == reason:
        return impression
    if not is_loadable_impression(impression):
        raise Problem('already_spoiled', 409)
    db.execute('UPDATE front_impressions SET spoiled_reason = ? WHERE front_id = ?', (reason, front_id))
    return read_front_impression(db, front_id)
