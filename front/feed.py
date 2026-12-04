from dataclasses import dataclass

from front.marks import parse_front_mark
from wire import Problem, integer, token


@dataclass(frozen=True)
class FrontFeed:
    proof_id: int
    batch: str
    position: int
    origin: str
    front: str
    turn: str
    mark: str


def prepare_front_feed(plan, position, batch, mark):
    position = integer(position, 'position')
    batch = token(batch, 'batch')
    mark = parse_front_mark({'code': mark})
    if position >= len(plan['sheets']):
        raise Problem('position_outside_proof')
    sheet = plan['sheets'][position]
    return FrontFeed(plan['proof_id'], batch, position, sheet['origin'], sheet['front'], plan['turn'], mark.code)
