from dataclasses import dataclass

from wire import Problem


@dataclass(frozen=True)
class BackDecision:
    back: str | None
    origins: tuple[str, ...] = ()
    front_ids: tuple[int, ...] = ()
    reason: str | None = None


def decide_back_print(requirements, tops):
    ordered_tops = sorted(tops, key=lambda paper: (paper.position, paper.front_id))
    origins = tuple(dict.fromkeys(paper.origin for paper in ordered_tops))
    if set(requirements) != set(origins):
        raise Problem('incomplete_issued_requirements', 502)
    if not ordered_tops:
        return BackDecision(None, reason='no_top')
    backs = set(requirements.values())
    if len(backs) != 1:
        return BackDecision(None, reason='ambiguous_back')
    return BackDecision(backs.pop(), origins, tuple(paper.front_id for paper in ordered_tops))
