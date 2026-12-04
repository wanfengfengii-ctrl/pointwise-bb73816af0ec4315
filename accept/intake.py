from dataclasses import dataclass

from accept.closeout import close_acceptance
from accept.matching import match_sample_evidence
from back.impression import read_back_impression
from back.receipts import BackReceipt, read_receipt
from front.impression import read_front_impression
from storage import transaction
from wire import Problem


@dataclass(frozen=True)
class SampleSubmission:
    proof_id: int
    front_id: int
    request: str
    front: str
    back: str
    mark: str


def accept_sample(press_db, accepted_db, sample, read_frozen):
    with transaction(press_db):
        front = read_front_impression(press_db, sample.front_id)
        receipt = read_receipt(press_db, sample.request)
        if not isinstance(receipt, BackReceipt):
            raise Problem('missing_impression', 409)
        impression = read_back_impression(press_db, receipt.sequence)
        matched = match_sample_evidence(sample, front, receipt, impression)
    frozen = read_frozen(sample.proof_id)
    return close_acceptance(accepted_db, matched, frozen)
