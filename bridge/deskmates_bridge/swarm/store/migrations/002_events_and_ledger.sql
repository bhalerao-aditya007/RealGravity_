-- Migration 002: Durable per-run event log, Failure Ledger (WP-14), and Assurance Cases/Attestations (WP-20)
CREATE TABLE IF NOT EXISTS run_events (
  run_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  ts_real TEXT NOT NULL,
  ts_sim TEXT NOT NULL,
  mode TEXT NOT NULL DEFAULT 'LIVE',
  type TEXT NOT NULL,
  agent_id TEXT,
  task_id TEXT,
  payload_json TEXT NOT NULL,
  PRIMARY KEY (run_id, seq)
);

CREATE INDEX IF NOT EXISTS idx_run_events_run_seq ON run_events (run_id, seq);

CREATE TABLE IF NOT EXISTS failure_ledger (
  prediction_id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  persona TEXT NOT NULL,
  model TEXT NOT NULL,
  family TEXT NOT NULL,
  prediction TEXT NOT NULL,
  severity TEXT NOT NULL DEFAULT 'medium',
  likelihood REAL NOT NULL DEFAULT 0.5,
  detectability REAL NOT NULL DEFAULT 0.5,
  created_at REAL NOT NULL,
  outcome TEXT,
  resolved_at REAL,
  evidence_link TEXT
);

CREATE TABLE IF NOT EXISTS assurance_cases (
  run_id TEXT PRIMARY KEY,
  passed INTEGER NOT NULL,
  case_json TEXT NOT NULL,
  markdown TEXT NOT NULL,
  signature_b64 TEXT NOT NULL,
  public_key_b64 TEXT NOT NULL,
  created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS attestations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL,
  step_idx INTEGER NOT NULL,
  agent_id TEXT NOT NULL,
  model TEXT NOT NULL,
  prompt_hash TEXT NOT NULL,
  inputs_hash TEXT NOT NULL,
  outputs_hash TEXT NOT NULL,
  prev_hash TEXT NOT NULL,
  entry_hash TEXT NOT NULL,
  signature_b64 TEXT NOT NULL,
  created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_attestations_run ON attestations (run_id, step_idx);
