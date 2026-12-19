-- Migration 004: Users/RBAC, run ownership, hash-chained audit log, GitHub PR & CI tracking (MC-3)

CREATE TABLE IF NOT EXISTS users (
  uid TEXT PRIMARY KEY,
  email TEXT,
  display_name TEXT,
  role TEXT NOT NULL DEFAULT 'developer' CHECK (role IN ('developer','reviewer','admin')),
  disabled INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  last_login_at TEXT
);

ALTER TABLE swarm_run ADD COLUMN owner_uid TEXT;
CREATE INDEX IF NOT EXISTS idx_swarm_run_owner ON swarm_run (owner_uid, started_at);

CREATE TABLE IF NOT EXISTS audit_log (
  seq INTEGER PRIMARY KEY,
  ts TEXT NOT NULL,
  actor_uid TEXT NOT NULL,
  role TEXT NOT NULL,
  action TEXT NOT NULL,
  resource TEXT NOT NULL DEFAULT '',
  run_id TEXT,
  outcome TEXT NOT NULL,
  ip TEXT,
  details_json TEXT NOT NULL,
  prev_hash TEXT NOT NULL,
  entry_hash TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_log (action, seq);
CREATE INDEX IF NOT EXISTS idx_audit_run ON audit_log (run_id, seq);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
  BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
  BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;

CREATE TABLE IF NOT EXISTS pr_runs (
  run_id TEXT PRIMARY KEY,
  repo TEXT NOT NULL,
  branch TEXT NOT NULL,
  base_branch TEXT NOT NULL,
  pr_number INTEGER,
  pr_url TEXT,
  head_sha TEXT,
  state TEXT NOT NULL,
  ci_round INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ci_rounds (
  run_id TEXT NOT NULL,
  round INTEGER NOT NULL,
  head_sha TEXT NOT NULL,
  conclusion TEXT,
  failure_fingerprint TEXT,
  summary TEXT,
  fix_commit_sha TEXT,
  started_at TEXT,
  finished_at TEXT,
  PRIMARY KEY (run_id, round)
);
