"""Regression tests for five-tool beta feedback service labels.

Run: python3 -m unittest discover -s tests -p 'test_beta_feedback_schema.py'
No network, Cloudflare credentials, or production database required.
"""
from pathlib import Path
import sqlite3
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "migrations" / "0000_schema.sql"
MIGRATION = ROOT / "migrations" / "0001_beta_feedback_service_labels.sql"
ROLLBACK = ROOT / "migrations" / "rollback" / "0001_beta_feedback_service_labels.sql"
WIDE = "CHECK(service IN ('repair','verify','witness','monitor','recovery','overall'))"
NARROW = "CHECK(service IN ('repair','verify','witness','overall'))"
COLUMNS = (
    "id", "account_id", "checkpoint", "service", "helpful", "would_reuse",
    "would_pay_half_cent", "outcome", "comment", "submitted_at",
)
LEGACY_ROWS = (
    ("fb-overall", "op-1", 250, "overall", "yes", "unsure", "no", "not_applicable", "sum", "2026-11-04T00:00:00Z"),
    ("fb-repair", "op-1", 10, "repair", "yes", "yes", "no", "resolved", "kept", "2026-11-01T00:00:00Z"),
    ("fb-verify", "op-1", 50, "verify", "no", "unsure", "unsure", "partially_resolved", "", "2026-11-02T00:00:00Z"),
    ("fb-witness", "op-1", 100, "witness", "unsure", "no", "yes", "not_resolved", "note", "2026-11-03T00:00:00Z"),
)


def connect():
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.execute("PRAGMA foreign_keys=ON")
    return db


def run_sql(db, sql):
    db.executescript(sql)


def sql_statements(sql):
    """Split a migration file on semicolons. Comments are not statements."""
    statements = []
    buffer = []
    for line in sql.splitlines():
        code = line.split("--", 1)[0]
        buffer.append(code)
        if code.rstrip().endswith(";"):
            statement = "\n".join(buffer).strip()
            if statement:
                statements.append(statement)
            buffer = []
    tail = "\n".join(buffer).strip()
    if tail:
        statements.append(tail)
    return statements


def run_migration(db, sql):
    """Run a migration file as one transaction, which is what D1 does for an executed file."""
    db.execute("BEGIN")
    try:
        for statement in sql_statements(sql):
            db.execute(statement)
    except Exception:
        db.rollback()
        raise
    else:
        db.execute("COMMIT")


def feedback_rows(db):
    return db.execute(
        f"SELECT {', '.join(COLUMNS)} FROM beta_feedback ORDER BY id"
    ).fetchall()


def other_master(db):
    return db.execute(
        """SELECT type, name, sql FROM sqlite_master
           WHERE IFNULL(tbl_name, '') NOT IN ('beta_feedback', 'beta_feedback_new', 'beta_feedback_legacy')
           ORDER BY type, name"""
    ).fetchall()


class FeedbackSchemaTest(unittest.TestCase):
    def test_all_five_tools_have_feedback_labels(self):
        sql = SCHEMA.read_text(encoding="utf-8")
        db = sqlite3.connect(":memory:")
        try:
            db.executescript(sql)
            db.execute(
                "INSERT INTO accounts (id,name,api_key_hash) VALUES (?,?,?)",
                ("test-operator", "test", "dummy-hash"),
            )
            for i, service in enumerate(
                ("repair", "verify", "witness", "monitor", "recovery", "overall")
            ):
                with self.subTest(service=service):
                    db.execute(
                        """INSERT INTO beta_feedback
                        (id,account_id,checkpoint,service,helpful,would_reuse,
                         would_pay_half_cent,outcome,comment)
                        VALUES (?,?,?,?,?,?,?,?,?)""",
                        (
                            f"feedback-{i}", "test-operator", 10, service,
                            "unsure", "unsure", "unsure", "not_applicable", "",
                        ),
                    )
        finally:
            db.close()

    def test_unknown_feedback_service_is_rejected(self):
        db = sqlite3.connect(":memory:")
        try:
            db.executescript(SCHEMA.read_text(encoding="utf-8"))
            db.execute(
                "INSERT INTO accounts (id,name,api_key_hash) VALUES (?,?,?)",
                ("test-operator", "test", "dummy-hash"),
            )
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    """INSERT INTO beta_feedback
                    (id,account_id,checkpoint,service,helpful,would_reuse,
                     would_pay_half_cent,outcome)
                    VALUES (?,?,?,?,?,?,?,?)""",
                    (
                        "bad-feedback", "test-operator", 10, "unknown_tool",
                        "unsure", "unsure", "unsure", "not_applicable",
                    ),
                )
        finally:
            db.close()

    def test_migration_preserves_rows_and_rollback_restores_narrow_check(self):
        schema = SCHEMA.read_text(encoding="utf-8")
        migration = MIGRATION.read_text(encoding="utf-8")
        rollback = ROLLBACK.read_text(encoding="utf-8")
        self.assertEqual(schema.count(WIDE), 1)
        self.assertNotIn(NARROW, schema)
        self.assertIn(WIDE, migration)
        self.assertIn(NARROW, rollback)
        self.assertNotIn(WIDE, rollback)
        for text in (migration, rollback):
            for line in text.splitlines():
                code = line.split("--", 1)[0].strip().upper()
                self.assertFalse(code.startswith(("BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT", "RELEASE")))
        legacy = schema.replace(WIDE, NARROW, 1)
        db = connect()
        try:
            run_sql(db, legacy)
            db.execute(
                "INSERT INTO accounts (id,name,api_key_hash) VALUES (?,?,?)",
                ("op-1", "internal", "hash-1"),
            )
            db.executemany(
                f"INSERT INTO beta_feedback ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
                LEGACY_ROWS,
            )
            before_rows = feedback_rows(db)
            before_master = other_master(db)
            self.assertEqual(len(before_rows), 4)
            referencing = []
            for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
                for fk in db.execute(f"PRAGMA foreign_key_list({table})"):
                    if fk[2] == "beta_feedback":
                        referencing.append(table)
            self.assertEqual(referencing, [])
            run_migration(db, migration)
            run_migration(db, migration)
            self.assertEqual(feedback_rows(db), before_rows)
            self.assertEqual(other_master(db), before_master)
            self.assertIsNone(db.execute(
                "SELECT name FROM sqlite_master WHERE name='beta_feedback_new'"
            ).fetchone())
            table_sql = db.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='beta_feedback'"
            ).fetchone()[0]
            self.assertIn(WIDE, table_sql)
            self.assertEqual(
                [row[1] for row in db.execute("PRAGMA table_info(beta_feedback)")],
                list(COLUMNS),
            )
            fk = db.execute("PRAGMA foreign_key_list(beta_feedback)").fetchone()
            self.assertEqual(fk[2], "accounts")
            self.assertEqual(fk[3], "account_id")
            self.assertEqual(fk[4], "id")
            self.assertEqual(
                db.execute(
                    "SELECT sql FROM sqlite_master WHERE type='index' AND name='beta_feedback_by_date'"
                ).fetchone()[0],
                "CREATE INDEX beta_feedback_by_date ON beta_feedback(submitted_at)",
            )
            for service in ("monitor", "recovery"):
                db.execute(
                    """INSERT INTO beta_feedback
                    (id,account_id,checkpoint,service,helpful,would_reuse,would_pay_half_cent,outcome,comment,submitted_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (f"fb-{service}", "op-1", 500, service, "yes", "yes", "no", "resolved", "", "2026-11-05T00:00:00Z"),
                )
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    """INSERT INTO beta_feedback
                    (id,account_id,checkpoint,service,helpful,would_reuse,would_pay_half_cent,outcome)
                    VALUES (?,?,?,?,?,?,?,?)""",
                    ("fb-bad", "op-1", 10, "unknown_tool", "unsure", "unsure", "unsure", "not_applicable"),
                )
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    """INSERT INTO beta_feedback
                    (id,account_id,checkpoint,service,helpful,would_reuse,would_pay_half_cent,outcome)
                    VALUES (?,?,?,?,?,?,?,?)""",
                    ("fb-dup", "op-1", 10, "repair", "yes", "yes", "no", "resolved"),
                )
            with self.assertRaises(sqlite3.IntegrityError):
                run_migration(db, rollback)
            self.assertIsNone(db.execute(
                "SELECT name FROM sqlite_master WHERE name='beta_feedback_legacy'"
            ).fetchone())
            self.assertEqual(
                sorted(row[3] for row in feedback_rows(db)),
                ["monitor", "overall", "recovery", "repair", "verify", "witness"],
            )
            db.execute("DELETE FROM beta_feedback WHERE service IN ('monitor','recovery')")
            run_migration(db, rollback)
            self.assertEqual(feedback_rows(db), before_rows)
            self.assertEqual(other_master(db), before_master)
            self.assertIn(NARROW, db.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='beta_feedback'"
            ).fetchone()[0])
            self.assertEqual(
                db.execute(
                    "SELECT sql FROM sqlite_master WHERE type='index' AND name='beta_feedback_by_date'"
                ).fetchone()[0],
                "CREATE INDEX beta_feedback_by_date ON beta_feedback(submitted_at)",
            )
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    """INSERT INTO beta_feedback
                    (id,account_id,checkpoint,service,helpful,would_reuse,would_pay_half_cent,outcome)
                    VALUES (?,?,?,?,?,?,?,?)""",
                    ("fb-monitor", "op-1", 500, "monitor", "yes", "yes", "no", "resolved"),
                )
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
