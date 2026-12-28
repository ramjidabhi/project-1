#!/usr/bin/env python3
"""Minimal Task & Habit Tracker backend using only Python stdlib + SQLite."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DB_PATH = Path(os.environ.get("DB_PATH", BASE_DIR / "data.db"))
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8000"))

MAX_BODY_BYTES = 64 * 1024
VALID_PRIORITIES = {"low", "medium", "high"}
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

PRIORITY_ORDER = {"high": 3, "medium": 2, "low": 1}

HTTP_REQUESTS_TOTAL = Counter(
    "app_http_requests_total",
    "Total HTTP requests",
    ["method", "route", "status_code"],
)
HTTP_REQUEST_DURATION = Histogram(
    "app_http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["method", "route"],
)
HTTP_ERRORS_TOTAL = Counter(
    "app_http_errors_total",
    "Total HTTP 5xx error responses",
    ["method", "route", "status_code"],
)


def normalize_route(raw_path: str) -> str:
    path = urlparse(raw_path).path
    if path in {
        "/",
        "/index.html",
        "/metrics",
        "/health",
        "/api/health",
        "/favicon.ico",
        "/api/state",
        "/api/tasks",
        "/api/habits",
        "/style.css",
        "/app.js",
    }:
        return "/" if path == "/index.html" else path
    if re.fullmatch(r"/api/tasks/\d+", path):
        return "/api/tasks/:id"
    if re.fullmatch(r"/api/habits/\d+/toggle", path):
        return "/api/habits/:id/toggle"
    if re.fullmatch(r"/api/habits/\d+", path):
        return "/api/habits/:id"
    if path.startswith("/api/"):
        return "/api/*"
    return "/static/*"


def track_request(fn):
    def wrapper(self: "AppHandler") -> None:
        self._status_code = 500
        start = time.perf_counter()
        try:
            fn(self)
        except Exception:
            self._status_code = 500
            raise
        finally:
            route = normalize_route(self.path)
            if route != "/metrics":
                duration = time.perf_counter() - start
                status = str(self._status_code)
                method = self.command or "UNKNOWN"
                HTTP_REQUESTS_TOTAL.labels(
                    method=method, route=route, status_code=status
                ).inc()
                HTTP_REQUEST_DURATION.labels(method=method, route=route).observe(
                    duration
                )
                if self._status_code >= 500:
                    HTTP_ERRORS_TOTAL.labels(
                        method=method, route=route, status_code=status
                    ).inc()

    return wrapper


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    is_new = not DB_PATH.exists()
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                priority TEXT NOT NULL DEFAULT 'medium'
                    CHECK (priority IN ('low', 'medium', 'high')),
                done INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS habits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                color TEXT NOT NULL DEFAULT '#4f46e5',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS habit_logs (
                habit_id INTEGER NOT NULL,
                log_date TEXT NOT NULL,
                PRIMARY KEY (habit_id, log_date),
                FOREIGN KEY (habit_id) REFERENCES habits(id) ON DELETE CASCADE
            );
            """
        )

        if is_new:
            now = datetime.now(timezone.utc).isoformat()
            today = date.today()
            conn.executemany(
                "INSERT INTO tasks (title, priority, done, created_at) VALUES (?, ?, ?, ?)",
                [
                    ("Plan priorities for today", "high", 1, now),
                    ("Review project notes", "medium", 0, now),
                    ("Take a short afternoon walk", "low", 0, now),
                ],
            )
            cur = conn.cursor()
            seed_habits = [
                ("Drink 2L water", "#0ea5e9", [0, 1, 2, 3]),
                ("Read 20 minutes", "#8b5cf6", [1, 2, 4]),
                ("Move / exercise", "#10b981", [0, 2, 4, 5]),
            ]
            for name, color, offsets in seed_habits:
                cur.execute(
                    "INSERT INTO habits (name, color, created_at) VALUES (?, ?, ?)",
                    (name, color, now),
                )
                habit_id = cur.lastrowid
                for offset in offsets:
                    log_day = (today - timedelta(days=offset)).isoformat()
                    conn.execute(
                        "INSERT OR IGNORE INTO habit_logs (habit_id, log_date) VALUES (?, ?)",
                        (habit_id, log_day),
                    )
            conn.commit()


def compute_streak(completed_dates: set[str], today: date) -> int:
    cursor = today if today.isoformat() in completed_dates else today - timedelta(days=1)
    streak = 0
    while cursor.isoformat() in completed_dates:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def serialize_habit(conn: sqlite3.Connection, row: sqlite3.Row, today: date) -> dict[str, Any]:
    logs = conn.execute(
        "SELECT log_date FROM habit_logs WHERE habit_id = ?",
        (row["id"],),
    ).fetchall()
    completed = {r["log_date"] for r in logs}

    days = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        iso = d.isoformat()
        days.append(
            {
                "date": iso,
                "weekday": d.strftime("%a")[:2],
                "day_num": d.day,
                "done": iso in completed,
                "is_today": i == 0,
            }
        )

    return {
        "id": row["id"],
        "name": row["name"],
        "color": row["color"],
        "created_at": row["created_at"],
        "days": days,
        "streak": compute_streak(completed, today),
        "completed_today": today.isoformat() in completed,
        "total_completed": len(completed),
    }


def serialize_task(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "priority": row["priority"],
        "done": bool(row["done"]),
        "created_at": row["created_at"],
    }


class AppHandler(BaseHTTPRequestHandler):
    server_version = "TaskHabitTracker/1.0"

    def send_response(self, code: int, message: str | None = None) -> None:
        self._status_code = int(code)
        super().send_response(code, message)

    def log_message(self, format: str, *args: Any) -> None:
        print(f"[{self.log_date_time_string()}] {format % args}")

    def send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, message: str, status: int = HTTPStatus.BAD_REQUEST) -> None:
        self.send_json({"error": message}, status=status)

    def read_json_body(self) -> dict[str, Any] | None:
        length_header = self.headers.get("Content-Length")
        if not length_header:
            return {}
        try:
            length = int(length_header)
        except ValueError:
            self.send_error_json("Invalid Content-Length header.")
            return None
        if length < 0 or length > MAX_BODY_BYTES:
            self.send_error_json("Request body too large.", HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            return None
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.send_error_json("Invalid JSON body.")
            return None
        if not isinstance(data, dict):
            self.send_error_json("JSON body must be an object.")
            return None
        return data

    def serve_static(self, rel_path: str) -> None:
        clean = rel_path.lstrip("/") or "index.html"
        target = (STATIC_DIR / clean).resolve()
        if not target.is_relative_to(STATIC_DIR.resolve()) or not target.is_file():
            self.send_error_json("Not found.", HTTPStatus.NOT_FOUND)
            return

        content = target.read_bytes()
        mime, _ = mimetypes.guess_type(str(target))
        if mime is None:
            mime = "application/octet-stream"
        if mime.startswith("text/") or mime in {"application/javascript", "application/json"}:
            mime = f"{mime}; charset=utf-8"

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    # ---------- HTTP Methods ----------

    @track_request
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/metrics":
            payload = generate_latest()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", CONTENT_TYPE_LATEST)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        if path in {"/health", "/api/health"}:
            self.send_json({"status": "ok"})
            return

        if path == "/favicon.ico":
            self.send_response(HTTPStatus.NO_CONTENT)
            self.end_headers()
            return

        if path == "/api/state":
            today = date.today()
            with get_conn() as conn:
                task_rows = conn.execute(
                    "SELECT id, title, priority, done, created_at FROM tasks"
                ).fetchall()
                tasks = sorted(
                    (serialize_task(r) for r in task_rows),
                    key=lambda t: (t["done"], -PRIORITY_ORDER[t["priority"]], -t["id"]),
                )
                habit_rows = conn.execute(
                    "SELECT id, name, color, created_at FROM habits ORDER BY id ASC"
                ).fetchall()
                habits = [serialize_habit(conn, r, today) for r in habit_rows]

            self.send_json(
                {
                    "today": today.isoformat(),
                    "today_label": f"{today.strftime('%A, %b')} {today.day}",
                    "tasks": tasks,
                    "habits": habits,
                }
            )
            return

        if path == "/api/tasks":
            with get_conn() as conn:
                rows = conn.execute(
                    "SELECT id, title, priority, done, created_at FROM tasks"
                ).fetchall()
            tasks = sorted(
                (serialize_task(r) for r in rows),
                key=lambda t: (t["done"], -PRIORITY_ORDER[t["priority"]], -t["id"]),
            )
            self.send_json(tasks)
            return

        if path == "/api/habits":
            today = date.today()
            with get_conn() as conn:
                rows = conn.execute(
                    "SELECT id, name, color, created_at FROM habits ORDER BY id ASC"
                ).fetchall()
                habits = [serialize_habit(conn, r, today) for r in rows]
            self.send_json(habits)
            return

        if path.startswith("/api/"):
            self.send_error_json("API endpoint not found.", HTTPStatus.NOT_FOUND)
            return

        if path == "/":
            self.serve_static("index.html")
        else:
            self.serve_static(path)

    @track_request
    def do_POST(self) -> None:
        path = urlparse(self.path).path

        if path == "/api/tasks":
            data = self.read_json_body()
            if data is None:
                return
            title = str(data.get("title", "")).strip()
            priority = str(data.get("priority", "medium")).strip().lower()
            if not title:
                self.send_error_json("Task title is required.")
                return
            if len(title) > 160:
                self.send_error_json("Task title must be 160 characters or fewer.")
                return
            if priority not in VALID_PRIORITIES:
                self.send_error_json("Priority must be low, medium, or high.")
                return

            now = datetime.now(timezone.utc).isoformat()
            with get_conn() as conn:
                cur = conn.execute(
                    "INSERT INTO tasks (title, priority, done, created_at) VALUES (?, ?, 0, ?)",
                    (title, priority, now),
                )
                row = conn.execute(
                    "SELECT id, title, priority, done, created_at FROM tasks WHERE id = ?",
                    (cur.lastrowid,),
                ).fetchone()
                conn.commit()
            self.send_json(serialize_task(row), HTTPStatus.CREATED)
            return

        if path == "/api/habits":
            data = self.read_json_body()
            if data is None:
                return
            name = str(data.get("name", "")).strip()
            color = str(data.get("color", "#4f46e5")).strip()
            if not name:
                self.send_error_json("Habit name is required.")
                return
            if len(name) > 80:
                self.send_error_json("Habit name must be 80 characters or fewer.")
                return
            if not HEX_COLOR_RE.match(color):
                self.send_error_json("Color must be a valid hex code like #4f46e5.")
                return

            now = datetime.now(timezone.utc).isoformat()
            today = date.today()
            with get_conn() as conn:
                cur = conn.execute(
                    "INSERT INTO habits (name, color, created_at) VALUES (?, ?, ?)",
                    (name, color, now),
                )
                row = conn.execute(
                    "SELECT id, name, color, created_at FROM habits WHERE id = ?",
                    (cur.lastrowid,),
                ).fetchone()
                habit = serialize_habit(conn, row, today)
                conn.commit()
            self.send_json(habit, HTTPStatus.CREATED)
            return

        toggle_match = re.fullmatch(r"/api/habits/(\d+)/toggle", path)
        if toggle_match:
            habit_id = int(toggle_match.group(1))
            data = self.read_json_body()
            if data is None:
                return
            today = date.today()
            log_date = str(data.get("date", today.isoformat())).strip()
            if not DATE_RE.match(log_date):
                self.send_error_json("Date must be in YYYY-MM-DD format.")
                return
            try:
                parsed_date = date.fromisoformat(log_date)
            except ValueError:
                self.send_error_json("Invalid calendar date.")
                return
            if parsed_date > today:
                self.send_error_json("Cannot check off a future date.")
                return

            with get_conn() as conn:
                row = conn.execute(
                    "SELECT id, name, color, created_at FROM habits WHERE id = ?",
                    (habit_id,),
                ).fetchone()
                if row is None:
                    self.send_error_json("Habit not found.", HTTPStatus.NOT_FOUND)
                    return

                existing = conn.execute(
                    "SELECT 1 FROM habit_logs WHERE habit_id = ? AND log_date = ?",
                    (habit_id, log_date),
                ).fetchone()
                if existing:
                    conn.execute(
                        "DELETE FROM habit_logs WHERE habit_id = ? AND log_date = ?",
                        (habit_id, log_date),
                    )
                else:
                    conn.execute(
                        "INSERT INTO habit_logs (habit_id, log_date) VALUES (?, ?)",
                        (habit_id, log_date),
                    )
                habit = serialize_habit(conn, row, today)
                conn.commit()
            self.send_json(habit)
            return

        self.send_error_json("API endpoint not found.", HTTPStatus.NOT_FOUND)

    @track_request
    def do_PATCH(self) -> None:
        path = urlparse(self.path).path
        task_match = re.fullmatch(r"/api/tasks/(\d+)", path)
        if not task_match:
            self.send_error_json("API endpoint not found.", HTTPStatus.NOT_FOUND)
            return

        task_id = int(task_match.group(1))
        data = self.read_json_body()
        if data is None:
            return

        with get_conn() as conn:
            row = conn.execute(
                "SELECT id, title, priority, done, created_at FROM tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
            if row is None:
                self.send_error_json("Task not found.", HTTPStatus.NOT_FOUND)
                return

            title = row["title"]
            priority = row["priority"]
            done = row["done"]

            if "title" in data:
                title = str(data["title"]).strip()
                if not title:
                    self.send_error_json("Task title cannot be empty.")
                    return
                if len(title) > 160:
                    self.send_error_json("Task title must be 160 characters or fewer.")
                    return

            if "priority" in data:
                priority = str(data["priority"]).strip().lower()
                if priority not in VALID_PRIORITIES:
                    self.send_error_json("Priority must be low, medium, or high.")
                    return

            if "done" in data:
                if not isinstance(data["done"], bool):
                    self.send_error_json("done must be a boolean.")
                    return
                done = 1 if data["done"] else 0

            conn.execute(
                "UPDATE tasks SET title = ?, priority = ?, done = ? WHERE id = ?",
                (title, priority, done, task_id),
            )
            updated = conn.execute(
                "SELECT id, title, priority, done, created_at FROM tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
            conn.commit()
        self.send_json(serialize_task(updated))

    @track_request
    def do_DELETE(self) -> None:
        path = urlparse(self.path).path

        task_match = re.fullmatch(r"/api/tasks/(\d+)", path)
        if task_match:
            task_id = int(task_match.group(1))
            with get_conn() as conn:
                cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
                conn.commit()
            if cur.rowcount == 0:
                self.send_error_json("Task not found.", HTTPStatus.NOT_FOUND)
                return
            self.send_json({"deleted": task_id})
            return

        habit_match = re.fullmatch(r"/api/habits/(\d+)", path)
        if habit_match:
            habit_id = int(habit_match.group(1))
            with get_conn() as conn:
                cur = conn.execute("DELETE FROM habits WHERE id = ?", (habit_id,))
                conn.commit()
            if cur.rowcount == 0:
                self.send_error_json("Habit not found.", HTTPStatus.NOT_FOUND)
                return
            self.send_json({"deleted": habit_id})
            return

        self.send_error_json("API endpoint not found.", HTTPStatus.NOT_FOUND)


def main() -> None:
    init_db()
    server = ThreadingHTTPServer((HOST, PORT), AppHandler)
    print(f"Task & Habit Tracker running at http://{HOST}:{PORT}")
    print(f"Database: {DB_PATH}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
