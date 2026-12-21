-- Esquema do banco (PLANO_CONSTRUCAO.md, 2.3). Datas em ISO 8601 UTC. Vetores em BLOB float32; dh em BLOB de 64 bytes 0/1.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS owner (
  owner_id      TEXT PRIMARY KEY,
  created_at    TEXT NOT NULL,
  area          TEXT,
  alerts_opt_in INTEGER NOT NULL DEFAULT 1,
  is_demo       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS session (
  token_hash TEXT PRIMARY KEY,
  owner_id   TEXT NOT NULL REFERENCES owner(owner_id) ON DELETE CASCADE,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS upload (
  upload_id  TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  owner_id   TEXT REFERENCES owner(owner_id) ON DELETE CASCADE,
  key_hash   TEXT NOT NULL,
  file_path  TEXT NOT NULL,
  thumb_path TEXT NOT NULL,
  animal     BLOB NOT NULL,
  orig       BLOB NOT NULL,
  dh         BLOB NOT NULL,
  area_frac  REAL NOT NULL,
  model_id   TEXT NOT NULL,
  used       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS pet (
  pet_id           TEXT PRIMARY KEY,
  owner_id         TEXT NOT NULL REFERENCES owner(owner_id) ON DELETE CASCADE,
  name             TEXT,
  species          TEXT NOT NULL CHECK (species IN ('dog', 'cat')),
  main_color       INTEGER NOT NULL CHECK (main_color BETWEEN 1 AND 7),
  area             TEXT NOT NULL,
  status           TEXT NOT NULL DEFAULT 'home' CHECK (status IN ('home', 'lost')),
  secret_salt      BLOB NOT NULL,
  secret_hash      BLOB NOT NULL,
  secret_iters     INTEGER NOT NULL,
  mark_attempts    INTEGER NOT NULL DEFAULT 0,
  mark_locked_until TEXT,
  created_at       TEXT NOT NULL,
  is_demo          INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS pet_photo (
  photo_id   TEXT PRIMARY KEY,
  pet_id     TEXT NOT NULL REFERENCES pet(pet_id) ON DELETE CASCADE,
  file_path  TEXT NOT NULL,
  thumb_path TEXT NOT NULL,
  animal     BLOB NOT NULL,
  orig       BLOB NOT NULL,
  dh         BLOB NOT NULL,
  area_frac  REAL NOT NULL,
  model_id   TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sighting (
  sighting_id          TEXT PRIMARY KEY,
  finder_token_hash    TEXT NOT NULL,
  finder_token_expires TEXT NOT NULL,
  species              TEXT NOT NULL CHECK (species IN ('dog', 'cat')),
  main_color           INTEGER CHECK (main_color IS NULL OR main_color BETWEEN 1 AND 7),
  area                 TEXT NOT NULL,
  file_path            TEXT,
  thumb_path           TEXT,
  animal               BLOB NOT NULL,
  area_frac            REAL NOT NULL,
  listed               INTEGER NOT NULL DEFAULT 0,
  created_at           TEXT NOT NULL,
  photo_deleted_at     TEXT
);

CREATE TABLE IF NOT EXISTS "match" (
  match_id        TEXT PRIMARY KEY,
  sighting_id     TEXT NOT NULL REFERENCES sighting(sighting_id) ON DELETE CASCADE,
  filter_color    INTEGER,
  candidates_json TEXT NOT NULL,
  created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS thread (
  thread_id          TEXT PRIMARY KEY,
  sighting_id        TEXT NOT NULL REFERENCES sighting(sighting_id) ON DELETE CASCADE,
  pet_id             TEXT NOT NULL REFERENCES pet(pet_id) ON DELETE CASCADE,
  state              TEXT NOT NULL CHECK (state IN ('pending_owner', 'open', 'closed')),
  owner_confirmed_at TEXT,
  created_at         TEXT NOT NULL,
  closed_at          TEXT,
  UNIQUE (sighting_id, pet_id)
);

CREATE TABLE IF NOT EXISTS message (
  message_id  TEXT PRIMARY KEY,
  thread_id   TEXT NOT NULL REFERENCES thread(thread_id) ON DELETE CASCADE,
  sender_role TEXT NOT NULL CHECK (sender_role IN ('owner', 'finder', 'system')),
  text        TEXT NOT NULL,
  sent_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alert (
  alert_id   TEXT PRIMARY KEY,
  pet_id     TEXT NOT NULL REFERENCES pet(pet_id) ON DELETE CASCADE,
  area       TEXT NOT NULL,
  sent_at    TEXT NOT NULL,
  recipients INTEGER NOT NULL,
  queued     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS notice (
  notice_id  TEXT PRIMARY KEY,
  owner_id   TEXT NOT NULL REFERENCES owner(owner_id) ON DELETE CASCADE,
  alert_id   TEXT NOT NULL REFERENCES alert(alert_id) ON DELETE CASCADE,
  created_at TEXT NOT NULL,
  read_at    TEXT
);

CREATE TABLE IF NOT EXISTS shelter (
  shelter_id TEXT PRIMARY KEY,
  name       TEXT NOT NULL,
  kind       TEXT NOT NULL CHECK (kind IN ('shelter', 'rescuer')),
  is_demo    INTEGER NOT NULL CHECK (is_demo = 1)
);

CREATE TABLE IF NOT EXISTS subscription (
  subscription_id TEXT PRIMARY KEY,
  owner_id        TEXT NOT NULL UNIQUE REFERENCES owner(owner_id) ON DELETE CASCADE,
  shelter_id      TEXT NOT NULL REFERENCES shelter(shelter_id),
  status          TEXT NOT NULL CHECK (status IN ('active', 'cancelled')),
  wall_name       TEXT,
  tribute         TEXT,
  started_at      TEXT NOT NULL,
  cancelled_at    TEXT
);

CREATE TABLE IF NOT EXISTS payment (
  payment_id  TEXT PRIMARY KEY,
  simulated   INTEGER NOT NULL CHECK (simulated = 1),
  kind        TEXT NOT NULL CHECK (kind IN ('subscription', 'sponsor')),
  owner_id    TEXT REFERENCES owner(owner_id) ON DELETE SET NULL,
  shelter_id  TEXT REFERENCES shelter(shelter_id),
  sponsor_name TEXT,
  amount_sen  INTEGER NOT NULL,
  fee_sen     INTEGER NOT NULL,
  status      TEXT NOT NULL CHECK (status IN ('approved', 'declined')),
  month       TEXT NOT NULL,
  created_at  TEXT NOT NULL,
  seeded      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS report (
  report_id   TEXT PRIMARY KEY,
  target_type TEXT NOT NULL CHECK (target_type IN ('pet', 'sighting', 'thread')),
  target_id   TEXT NOT NULL,
  reason      TEXT NOT NULL,
  created_at  TEXT NOT NULL,
  state       TEXT NOT NULL DEFAULT 'open'
);

CREATE TABLE IF NOT EXISTS rate_event (
  key_hash TEXT NOT NULL,
  action   TEXT NOT NULL,
  at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS event (
  event_id  TEXT PRIMARY KEY,
  type      TEXT NOT NULL,
  at        TEXT NOT NULL,
  meta_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_session_owner ON session(owner_id);
CREATE INDEX IF NOT EXISTS ix_upload_key ON upload(key_hash);
CREATE INDEX IF NOT EXISTS ix_upload_created ON upload(created_at);
CREATE INDEX IF NOT EXISTS ix_pet_owner ON pet(owner_id);
CREATE INDEX IF NOT EXISTS ix_pet_status ON pet(status);
CREATE INDEX IF NOT EXISTS ix_photo_pet ON pet_photo(pet_id);
CREATE INDEX IF NOT EXISTS ix_sighting_token ON sighting(finder_token_hash);
CREATE INDEX IF NOT EXISTS ix_sighting_listed ON sighting(listed, species);
CREATE INDEX IF NOT EXISTS ix_match_sighting ON "match"(sighting_id);
CREATE INDEX IF NOT EXISTS ix_thread_pet ON thread(pet_id);
CREATE INDEX IF NOT EXISTS ix_message_thread ON message(thread_id, sender_role, sent_at);
CREATE INDEX IF NOT EXISTS ix_alert_pet ON alert(pet_id, sent_at);
CREATE INDEX IF NOT EXISTS ix_notice_owner ON notice(owner_id);
CREATE INDEX IF NOT EXISTS ix_payment_month ON payment(month, status);
CREATE INDEX IF NOT EXISTS ix_payment_owner ON payment(owner_id, status, created_at);
CREATE INDEX IF NOT EXISTS ix_rate ON rate_event(key_hash, action, at);

-- Achados criados por este navegador (cookie __session). Vale por link_dias; some junto com o achado.
CREATE TABLE IF NOT EXISTS browser_sighting (
  key_hash    TEXT NOT NULL,
  sighting_id TEXT NOT NULL REFERENCES sighting(sighting_id) ON DELETE CASCADE,
  expires_at  TEXT NOT NULL,
  PRIMARY KEY (key_hash, sighting_id)
);
CREATE INDEX IF NOT EXISTS ix_rate_action ON rate_event(action, at);
