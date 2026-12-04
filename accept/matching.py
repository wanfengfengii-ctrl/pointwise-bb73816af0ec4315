from dataclasses import dataclass

from back.impression import BackImpression
from back.receipts import BackReceipt
from front.impression import FrontImpression
from front.marks import FrontMark, matches_front_mark
from wire import Problem


@dataclass(frozen=True)
class MatchedSample:
    proof_id: int
    front: FrontImpression
    impression: BackImpression
    receipt: BackReceipt
    observed: FrontMark


def match_sample_evidence(sample, front, receipt, impression):
    if {front.proof_id, receipt.proof_id, impression.proof_id} != {sample.proof_id}:
        raise Problem('sample_proof_mismatch', 409)
    if front.spoiled_reason is not None:
        raise Problem('spoiled_sample', 409)
    observation = FrontMark(sample.mark, sample.front)
    if not matches_front_mark(observation, front.recorded_mark()):
        raise Problem('sample_front_mismatch', 409)
    if (impression.request != receipt.request or impression.sequence != receipt.sequence
            or impression.back != receipt.back or sample.back != impression.back
            or impression.load_id != receipt.load_id or impression.evidence_version != receipt.evidence_version):
        raise Problem('sample_back_mismatch', 409)
    if front.front_id not in receipt.possible_fronts or front.origin not in receipt.possible_origins:
        raise Problem('sample_outside_receipt', 409)
    return MatchedSample(sample.proof_id, front, impression, receipt, observation)
