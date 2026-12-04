import sqlite3
from contextlib import contextmanager


PROOF_SCHEMA = '''
CREATE TABLE IF NOT EXISTS revisions (
    revision_id INTEGER PRIMARY KEY,
    manuscript TEXT NOT NULL,
    paper TEXT NOT NULL,
    turn TEXT NOT NULL,
    draft TEXT NOT NULL,
    sheets TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS frozen_proofs (
    proof_id INTEGER PRIMARY KEY,
    revision_id INTEGER NOT NULL UNIQUE REFERENCES revisions,
    manuscript TEXT NOT NULL,
    paper TEXT NOT NULL,
    turn TEXT NOT NULL,
    sheets TEXT NOT NULL
);
'''

PRESS_SCHEMA = '''
CREATE TABLE IF NOT EXISTS front_impressions (
    front_id INTEGER PRIMARY KEY,
    proof_id INTEGER NOT NULL,
    batch TEXT NOT NULL,
    position INTEGER NOT NULL,
    origin TEXT NOT NULL,
    front TEXT NOT NULL,
    turn TEXT NOT NULL,
    mark TEXT NOT NULL,
    spoiled_reason TEXT
);
CREATE TABLE IF NOT EXISTS tray_loads (
    load_id INTEGER PRIMARY KEY,
    proof_id INTEGER NOT NULL,
    batch TEXT NOT NULL,
    mode TEXT NOT NULL,
    turn TEXT NOT NULL,
    initial_orders TEXT NOT NULL,
    orders TEXT NOT NULL,
    version INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS tray_observations (
    observation_id INTEGER PRIMARY KEY,
    load_id INTEGER NOT NULL REFERENCES tray_loads,
    version INTEGER NOT NULL,
    position INTEGER NOT NULL,
    code TEXT,
    front TEXT,
    UNIQUE (load_id, version)
);
CREATE TABLE IF NOT EXISTS back_requests (
    request TEXT PRIMARY KEY NOT NULL,
    proof_id INTEGER NOT NULL,
    reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS back_impressions (
    sequence INTEGER PRIMARY KEY,
    request TEXT NOT NULL UNIQUE REFERENCES back_requests,
    proof_id INTEGER NOT NULL,
    back TEXT NOT NULL,
    load_id INTEGER NOT NULL REFERENCES tray_loads,
    evidence_version INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS back_sources (
    sequence INTEGER NOT NULL REFERENCES back_impressions,
    front_id INTEGER NOT NULL REFERENCES front_impressions,
    PRIMARY KEY (front_id, sequence)
);
CREATE TABLE IF NOT EXISTS back_receipts (
    request TEXT PRIMARY KEY NOT NULL REFERENCES back_requests,
    sequence INTEGER NOT NULL UNIQUE REFERENCES back_impressions,
    payload TEXT NOT NULL
);
'''

ACCEPTANCE_SCHEMA = '''
CREATE TABLE IF NOT EXISTS accepted_proofs (
    acceptance_id INTEGER PRIMARY KEY,
    proof_id INTEGER NOT NULL,
    front_id INTEGER NOT NULL UNIQUE,
    sequence INTEGER NOT NULL UNIQUE,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS provisional_acceptances (
    acceptance_id INTEGER PRIMARY KEY,
    proof_id INTEGER NOT NULL,
    recovery_batch TEXT NOT NULL,
    front_id INTEGER NOT NULL UNIQUE,
    request TEXT NOT NULL,
    sample TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS provisional_id_mappings (
    provisional_id INTEGER PRIMARY KEY,
    acceptance_id INTEGER NOT NULL UNIQUE REFERENCES accepted_proofs
);
'''


@contextmanager
def connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    try:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        yield db
    finally:
        db.close()


@contextmanager
def transaction(db, *, write=False):
    db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def initialize(path, schema):
    with connect(path) as db:
        db.executescript(schema)
