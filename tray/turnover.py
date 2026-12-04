from dataclasses import dataclass
from itertools import permutations

from wire import Problem


@dataclass(frozen=True)
class TurnoverFacts:
    mode: str
    turn: str


def ordered_stack_after_turn(impressions, facts):
    if facts.mode != 'whole-stack' or not impressions:
        raise Problem('invalid_initial_load')
    if any(item.turn != facts.turn for item in impressions):
        raise Problem('turn_mismatch', 409)
    before_turn = sorted((item.front_id for item in impressions), reverse=True)
    return (tuple(reversed(before_turn)),)


def orders_after_reload(remaining, declared):
    allowed_contents = {
        tuple(sorted(order)) for order in remaining
        if order and (declared is None or set(order) == declared)
    }
    if not allowed_contents:
        raise Problem('reload_contents_changed', 409)
    return tuple(order for contents in sorted(allowed_contents) for order in permutations(contents))
