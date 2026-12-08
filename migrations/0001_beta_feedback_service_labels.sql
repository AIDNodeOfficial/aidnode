-- Widen beta_feedback.service to repair, verify, witness, monitor, recovery, and overall.
-- SQLite cannot change a CHECK constraint in place, so this rebuilds the table,
-- copies every existing row, and recreates the beta_feedback_by_date index.
-- Fresh databases already have this constraint in migrations/0000_schema.sql.
-- Rollback file: migrations/rollback/0001_beta_feedback_service_labels.sql
-- Apply this file alone with wrangler d1 execute --file. Do not use
-- `wrangler d1 migrations apply` on production: that also runs 0000_schema.sql.
-- D1 applies this file atomically and rejects explicit transaction statements.
-- No other table references beta_feedback, so DROP TABLE is valid with foreign keys on.

CREATE TABLE beta_feedback_new (
  id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL REFERENCES accounts(id),
  checkpoint INTEGER NOT NULL CHECK(checkpoint IN (10,50,100,250,500)),
  service TEXT NOT NULL CHECK(service IN ('repair','verify','witness','monitor','recovery','overall')),
  helpful TEXT NOT NULL CHECK(helpful IN ('yes','no','unsure')),
  would_reuse TEXT NOT NULL CHECK(would_reuse IN ('yes','no','unsure')),
  would_pay_half_cent TEXT NOT NULL CHECK(would_pay_half_cent IN ('yes','no','unsure')),
  outcome TEXT NOT NULL CHECK(outcome IN ('resolved','partially_resolved','not_resolved','not_applicable')),
  comment TEXT NOT NULL DEFAULT '',
  submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(account_id,checkpoint,service)
);

INSERT INTO beta_feedback_new (
  id, account_id, checkpoint, service, helpful, would_reuse,
  would_pay_half_cent, outcome, comment, submitted_at
)
SELECT
  id, account_id, checkpoint, service, helpful, would_reuse,
  would_pay_half_cent, outcome, comment, submitted_at
FROM beta_feedback;

DROP TABLE beta_feedback;

ALTER TABLE beta_feedback_new RENAME TO beta_feedback;

CREATE INDEX beta_feedback_by_date ON beta_feedback(submitted_at);
