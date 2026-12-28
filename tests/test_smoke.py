import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path

_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["DB_PATH"] = str(Path(_TMP.name) / "test.db")

import app  # noqa: E402


class TestProject1Smoke(unittest.TestCase):
    def test_init_db_seeds_tables(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            original_db = app.DB_PATH
            app.DB_PATH = Path(tmp) / "nested" / "fresh.db"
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


class TestProject1HTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls._orig_db = app.DB_PATH
        app.DB_PATH = Path(cls._tmpdir.name) / "http_test.db"
        app.init_db()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.AppHandler)
        cls.port = cls.server.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        app.DB_PATH = cls._orig_db
        cls._tmpdir.cleanup()

    def _request(self, method: str, path: str, body: dict | None = None) -> tuple[int, str]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(f"{self.base}{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as res:
                return res.status, res.read().decode("utf-8")
        except urllib.error.HTTPError as err:
            return err.code, err.read().decode("utf-8")

    def test_health_and_state_and_metrics(self) -> None:
        status, body = self._request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"status": "ok"})

        status, body = self._request("GET", "/api/state")
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertIn("today_label", state)
        self.assertEqual(len(state["tasks"]), 3)
        self.assertEqual(len(state["habits"]), 3)

        status, metrics = self._request("GET", "/metrics")
        self.assertEqual(status, 200)
        self.assertIn("app_http_requests_total", metrics)

    def test_task_crud(self) -> None:
        status, body = self._request("POST", "/api/tasks", {"title": "CI task", "priority": "high"})
        self.assertEqual(status, 201)
        task = json.loads(body)
        tid = task["id"]

        status, body = self._request("PATCH", f"/api/tasks/{tid}", {"done": True})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["done"])

        status, _ = self._request("DELETE", f"/api/tasks/{tid}")
        self.assertEqual(status, 200)

        status, _ = self._request("DELETE", f"/api/tasks/{tid}")
        self.assertEqual(status, 404)

    def test_habit_crud_and_toggle(self) -> None:
        status, body = self._request("POST", "/api/habits", {"name": "Stretch", "color": "#10b981"})
        self.assertEqual(status, 201)
        hid = json.loads(body)["id"]

        today_iso = date.today().isoformat()
        status, body = self._request("POST", f"/api/habits/{hid}/toggle", {"date": today_iso})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["completed_today"])

        status, _ = self._request("DELETE", f"/api/habits/{hid}")
        self.assertEqual(status, 200)


if __name__ == "__main__":
    unittest.main()
