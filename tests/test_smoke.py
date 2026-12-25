import os
import tempfile
import unittest
from datetime import date
from pathlib import Path

_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["DB_PATH"] = str(Path(_TMP.name) / "test.db")

import app  # noqa: E402


class TestProject1Smoke(unittest.TestCase):
    def test_init_db_seeds_tables(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            original_db = app.DB_PATH
            app.DB_PATH = Path(tmp) / "fresh.db"
            try:
                app.init_db()
                conn = app.get_conn()
                try:
                    tasks_count = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
                    habits_count = conn.execute("SELECT COUNT(*) FROM habits").fetchone()[0]
                finally:
                    conn.close()
                self.assertEqual(tasks_count, 3)
                self.assertEqual(habits_count, 3)
            finally:
                app.DB_PATH = original_db

    def test_normalize_route_prevents_cardinality_explosion(self) -> None:
        self.assertEqual(app.normalize_route("/"), "/")
        self.assertEqual(app.normalize_route("/index.html"), "/")
        self.assertEqual(app.normalize_route("/metrics"), "/metrics")
        self.assertEqual(app.normalize_route("/api/tasks/42"), "/api/tasks/:id")
        self.assertEqual(app.normalize_route("/api/habits/7/toggle"), "/api/habits/:id/toggle")
        self.assertEqual(app.normalize_route("/api/habits/7?x=1"), "/api/habits/:id")
        self.assertEqual(app.normalize_route("/unknown.js"), "/static/*")

    def test_compute_streak(self) -> None:
        today = date(2026, 12, 24)
        self.assertEqual(app.compute_streak({"2026-12-24", "2026-12-23", "2026-12-21"}, today), 2)
        self.assertEqual(app.compute_streak({"2026-12-23"}, today), 1)
        self.assertEqual(app.compute_streak(set(), today), 0)


if __name__ == "__main__":
    unittest.main()
