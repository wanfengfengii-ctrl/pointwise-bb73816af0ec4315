import json
from dataclasses import asdict, dataclass

from proof.pairing import SheetPair, decode_pairs
from wire import Problem


@dataclass(frozen=True)
class ProofRevision:
    revision_id: int
    manuscript: str
    paper: str
    turn: str
    draft: dict
    sheets: tuple[SheetPair, ...]


def store_previewed_revision(db, manuscript, paper, turn, draft, sheets):
    saved = db.execute(
        'INSERT INTO revisions (manuscript, paper, turn, draft, sheets) VALUES (?, ?, ?, ?, ?)',
        (manuscript, paper, turn, json.dumps(draft), json.dumps([asdict(sheet) for sheet in sheets])),
    )
    return ProofRevision(saved.lastrowid, manuscript, paper, turn, draft, sheets)


def read_previewed_revision(db, revision_id):
    row = db.execute('SELECT * FROM revisions WHERE revision_id = ?', (revision_id,)).fetchone()
    if row is None:
        raise Problem('revision_not_found', 404)
    return ProofRevision(
        row['revision_id'], row['manuscript'], row['paper'], row['turn'],
        json.loads(row['draft']), decode_pairs(json.loads(row['sheets'])),
    )
