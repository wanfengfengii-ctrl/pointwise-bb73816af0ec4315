from dataclasses import dataclass

from proof.layout import PAPERS
from proof.pairing import SheetPair, build_sheet_pairs
from proof.revisions import store_previewed_revision
from storage import transaction
from wire import Problem, text


@dataclass(frozen=True)
class PreviewResult:
    revision_id: int
    manuscript: str
    paper: str
    turn: str
    sheets: tuple[SheetPair, ...]


def preview_proof(db, manuscript, paper, turn, pages, backs):
    manuscript = text(manuscript, 'manuscript')
    paper = text(paper, 'paper')
    turn = text(turn, 'turn')
    profile = PAPERS.get(paper)
    if profile is None:
        raise Problem('unknown_paper')
    pairs = build_sheet_pairs(profile, turn, pages, backs)
    with transaction(db, write=True):
        revision = store_previewed_revision(db, manuscript, paper, turn, {'pages': pages, 'backs': backs}, pairs)
    return PreviewResult(revision.revision_id, manuscript, paper, turn, revision.sheets)
