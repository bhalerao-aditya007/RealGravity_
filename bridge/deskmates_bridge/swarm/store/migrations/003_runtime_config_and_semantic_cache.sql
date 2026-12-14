-- Migration 003: Persisted runtime configuration, active run recovery, and partitioned semantic cache
CREATE TABLE IF NOT EXISTS runtime_config (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS semantic_cache (
  cache_id TEXT PRIMARY KEY,
  partition_key TEXT NOT NULL,
  data_class TEXT NOT NULL,
  privacy_mode TEXT NOT NULL,
  repo_state_hash TEXT NOT NULL,
  model_alias TEXT NOT NULL,
  prompt_text TEXT NOT NULL,
  embedding_json TEXT NOT NULL,
  response_json TEXT NOT NULL,
  tokens_saved INTEGER NOT NULL DEFAULT 0,
  hits INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_semantic_cache_partition ON semantic_cache (partition_key, created_at);
