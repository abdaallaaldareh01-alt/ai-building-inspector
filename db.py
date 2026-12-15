"""سجل الفحوصات (SQLite): ملف inspections.db ينحفظ بجانب المشروع."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).with_name("inspections.db")


@contextmanager
def _conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute(
        """CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            property_name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            issues_count INTEGER,
            total_cost REAL,
            needs_engineer INTEGER,
            data TEXT NOT NULL
        )"""
    )
    try:
        yield c
        c.commit()
    finally:
        c.close()


def total_cost(report: dict) -> float:
    return sum((i.get("estimated_cost_jod") or 0) for i in report.get("issues", []))


def save_report(property_name: str, report: dict) -> int:
    name = (property_name or "").strip() or "مبنى بدون اسم"
    with _conn() as c:
        cur = c.execute(
            "INSERT INTO reports (property_name, created_at, issues_count, total_cost, needs_engineer, data)"
            " VALUES (?,?,?,?,?,?)",
            (
                name,
                datetime.now().strftime("%Y-%m-%d %H:%M"),
                len(report.get("issues", [])),
                total_cost(report),
                int(bool(report.get("needs_engineer"))),
                json.dumps(report, ensure_ascii=False),
            ),
        )
        return cur.lastrowid


def list_properties() -> list[str]:
    with _conn() as c:
        rows = c.execute("SELECT DISTINCT property_name FROM reports ORDER BY property_name").fetchall()
    return [r["property_name"] for r in rows]


def list_reports(property_name: str | None = None) -> list[dict]:
    q = "SELECT id, property_name, created_at, issues_count, total_cost, needs_engineer FROM reports"
    args = ()
    if property_name:
        q += " WHERE property_name = ?"
        args = (property_name,)
    q += " ORDER BY created_at DESC, id DESC"
    with _conn() as c:
        return [dict(r) for r in c.execute(q, args).fetchall()]


def get_report(report_id: int) -> dict | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["report"] = json.loads(d.pop("data"))
    return d


def delete_report(report_id: int) -> None:
    with _conn() as c:
        c.execute("DELETE FROM reports WHERE id = ?", (report_id,))
