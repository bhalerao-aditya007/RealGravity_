-- Migration 001: Initial schema baseline (runs, seats, phases, proposals, clusters, critiques, votes, cells, candidates, msgs, facts, audit)
CREATE TABLE IF NOT EXISTS schema_migrations (
  version INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  applied_at REAL NOT NULL
);
