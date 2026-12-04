from accept.closeout import read_accepted_proof


def get_acceptance_history(db, acceptance_id):
    return read_accepted_proof(db, acceptance_id)
