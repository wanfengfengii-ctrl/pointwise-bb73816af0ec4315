from dataclasses import dataclass

from wire import Problem, fields, integer


@dataclass(frozen=True, order=True)
class PageSlot:
    row: int
    col: int


@dataclass(frozen=True)
class PaperFormat:
    name: str
    rows: int
    columns: int
    turn_axes: tuple[tuple[str, str], ...]


PAPERS = {
    'landscape': PaperFormat('landscape', 2, 2, (('short', 'col'), ('long', 'row'))),
    'portrait': PaperFormat('portrait', 2, 2, (('long', 'col'),)),
}


def parse_slot(value):
    fields(value, ('row', 'col'))
    return PageSlot(integer(value['row'], 'row'), integer(value['col'], 'col'))


def require_slot(paper, slot):
    if not (0 <= slot.row < paper.rows and 0 <= slot.col < paper.columns):
        raise Problem('slot_out_of_bounds')


def turn_axis(paper, turn):
    axis = dict(paper.turn_axes).get(turn)
    if axis is None:
        raise Problem('unsupported_turn')
    return axis


def map_back_slot(paper, turn, slot):
    require_slot(paper, slot)
    if turn_axis(paper, turn) == 'col':
        return PageSlot(slot.row, paper.columns - 1 - slot.col)
    return PageSlot(paper.rows - 1 - slot.row, slot.col)


def validate_layout(paper, turn, front_slots, back_slots):
    turn_axis(paper, turn)
    if not front_slots:
        raise Problem('empty_pages')
    for slot in (*front_slots, *back_slots):
        require_slot(paper, slot)
    if len(set(front_slots)) != len(front_slots) or len(set(back_slots)) != len(back_slots):
        raise Problem('overlapping_slots')
    required = {map_back_slot(paper, turn, slot) for slot in front_slots}
    if required != set(back_slots):
        raise Problem('back_slots_mismatch')
