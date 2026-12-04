from dataclasses import dataclass

from proof.layout import PageSlot, map_back_slot, parse_slot, validate_layout
from wire import Problem, array, fields, text, token


@dataclass(frozen=True)
class SheetPair:
    origin: str
    front: str
    back: str
    front_slot: PageSlot
    back_slot: PageSlot


def build_sheet_pairs(paper, turn, pages, backs):
    fronts = []
    back_entries = []
    for page in array(pages, 'pages'):
        fields(page, ('origin', 'slot', 'ref'))
        fronts.append((token(page['origin'], 'origin'), parse_slot(page['slot']), text(page['ref'], 'ref')))
    for plate in array(backs, 'backs'):
        fields(plate, ('slot', 'ref'))
        back_entries.append((parse_slot(plate['slot']), text(plate['ref'], 'ref')))
    if len({entry[0] for entry in fronts}) != len(fronts):
        raise Problem('duplicate_origin')
    validate_layout(paper, turn, [slot for _, slot, _ in fronts], [slot for slot, _ in back_entries])
    by_slot = dict(back_entries)
    pairs = []
    for origin, front_slot, front in fronts:
        back_slot = map_back_slot(paper, turn, front_slot)
        pairs.append(SheetPair(origin, front, by_slot[back_slot], front_slot, back_slot))
    return tuple(pairs)


def decode_pairs(rows):
    return tuple(
        SheetPair(row['origin'], row['front'], row['back'], PageSlot(**row['front_slot']), PageSlot(**row['back_slot']))
        for row in rows
    )
