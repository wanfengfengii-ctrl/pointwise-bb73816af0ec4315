from dataclasses import dataclass

from wire import Problem, fields, text


@dataclass(frozen=True)
class FrontMark:
    code: str | None = None
    front: str | None = None


def parse_front_mark(value):
    fields(value, (), ('code', 'front'))
    if not value:
        raise Problem('empty_mark')
    code = text(value['code'], 'mark') if 'code' in value else None
    front = text(value['front'], 'front') if 'front' in value else None
    return FrontMark(code, front)


def matches_front_mark(evidence, recorded):
    return ((evidence.code is None or evidence.code == recorded.code)
            and (evidence.front is None or evidence.front == recorded.front))
