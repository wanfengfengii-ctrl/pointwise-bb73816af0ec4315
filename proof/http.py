from dataclasses import asdict

from proof.preview import preview_proof
from proof.release import freeze_proof, front_plan, issued_back_requirements, read_frozen_proof
from storage import PROOF_SCHEMA, connect, initialize
from wire import JsonHandler, Problem, array, fields, integer, loopback_server, path_id, token


class ProofRequestHandler(JsonHandler):
    def route(self, method, parts, body):
        with connect(self.server.database_path) as db:
            if method == 'POST' and parts == ('previews',):
                fields(body, ('manuscript', 'paper', 'turn', 'pages', 'backs'))
                return 201, asdict(preview_proof(db, **body))
            if method == 'POST' and parts == ('freezes',):
                fields(body, ('revision_id',))
                return 201, asdict(freeze_proof(db, integer(body['revision_id'], 'revision_id', 1)))
            if len(parts) in (2, 3) and parts[0] == 'proofs':
                proof_id = path_id(parts[1])
                if method == 'GET' and len(parts) == 2:
                    return 200, asdict(read_frozen_proof(db, proof_id))
                if method == 'GET' and parts[2:] == ('front-plan',):
                    return 200, front_plan(read_frozen_proof(db, proof_id))
                if method == 'POST' and parts[2:] == ('back-requirements',):
                    fields(body, ('origins',))
                    origins = [token(value, 'origin') for value in array(body['origins'], 'origins')]
                    return 200, issued_back_requirements(db, proof_id, origins)
        raise Problem('route_not_found', 404)


def serve_proof(database_path, port=0):
    initialize(database_path, PROOF_SCHEMA)
    return loopback_server(ProofRequestHandler, port, database_path=database_path)
