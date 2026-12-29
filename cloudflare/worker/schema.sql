CREATE TABLE IF NOT EXISTS sync_events (
  event_id INTEGER PRIMARY KEY,
  entity_type TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  operation TEXT NOT NULL,
  payload TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sync_events_entity ON sync_events(entity_type, entity_id);
CREATE TABLE IF NOT EXISTS repository_projection (
  id TEXT PRIMARY KEY,
  platform TEXT NOT NULL,
  full_name TEXT NOT NULL,
  name TEXT NOT NULL,
  description TEXT,
  html_url TEXT NOT NULL,
  primary_language TEXT,
  stars INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_repo_projection_search ON repository_projection(platform, primary_language, stars);

CREATE TABLE IF NOT EXISTS code_snippet_projection (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  language TEXT NOT NULL DEFAULT 'Other',
  tags TEXT NOT NULL DEFAULT '[]',
  code TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_code_snippet_language ON code_snippet_projection(language, updated_at);
CREATE INDEX IF NOT EXISTS idx_code_snippet_title ON code_snippet_projection(title);

CREATE TABLE IF NOT EXISTS device_tokens (
  token_hash TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  revoked INTEGER NOT NULL DEFAULT 0
);
