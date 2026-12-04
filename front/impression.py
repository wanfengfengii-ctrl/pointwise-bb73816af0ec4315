from dataclasses import dataclass

from front.feed import FrontFeed
from front.marks import FrontMark
from wire import Problem


@dataclass(frozen=True)
class FrontImpression:
    front_id: int
    proof_id: int
    batch: str
    position: int
    origin: str
    front: str
    turn: str
    mark: str
    spoiled_reason: str | None

    def recorded_mark(self):
        return FrontMark(self.mark, self.front)


def record_front_impression(db, feed: FrontFeed):
    result = db.execute(
        '''INSERT INTO front_impressions (proof_id, batch, position, origin, front, turn, mark)
           VALUES (?, ?, ?, ?, ?, ?, ?)''',
        (feed.proof_id, feed.batch, feed.position, feed.origin, feed.front, feed.turn, feed.mark),
    )
    return read_front_impression(db, result.lastrowid)


def read_front_impression(db, front_id):
    row = db.execute('SELECT * FROM front_impressions WHERE front_id = ?', (front_id,)).fetchone()
    if row is None:
        raise Problem('front_impression_not_found', 404)
    return FrontImpression(**dict(row))
