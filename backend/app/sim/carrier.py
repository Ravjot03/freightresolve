"""The carrier: a separate service with its own database that only it writes.

It accepts repeated messages unless `enforce_keys` is on (tests leave it off, so the app gets no
help), offers lookup by key, and answers according to a behavior set per case.
"""

import json
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from app.sim.paperwork import invoice_doc
from app.sim.render import render

REPLY_AFTER_DAYS = 3
BEHAVIORS = ("corrects", "silent")  # the remaining behaviors arrive in milestone 5


class CarrierRejected(Exception):
    """The message was definitely not accepted."""


class CarrierTimeout(Exception):
    """No answer: the carrier may or may not have the message."""


class LookupUnavailable(Exception):
    pass


class CarrierSimulator:
    def __init__(self, directory: Path, books: Path, *, enforce_keys: bool = False):
        self.directory = directory
        self.books = books
        self.enforce_keys = enforce_keys
        self.lookup_down = False
        directory.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS inbox (
                    id INTEGER PRIMARY KEY, key TEXT NOT NULL, case_ref TEXT NOT NULL,
                    invoice_number TEXT NOT NULL, body TEXT NOT NULL, received_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS behaviors (case_ref TEXT PRIMARY KEY, behavior TEXT);
                CREATE TABLE IF NOT EXISTS replies (
                    reply_id TEXT PRIMARY KEY, case_ref TEXT NOT NULL, inbox_id INTEGER UNIQUE,
                    payload TEXT NOT NULL);
                """
            )

    def _db(self):
        connection = sqlite3.connect(
            self.directory / "carrier.db", timeout=10, isolation_level=None
        )
        return closing(connection)

    # -- what the application may call -------------------------------------------------

    def send(self, key: str, case_ref: str, invoice_number: str, body: str, now: datetime) -> dict:
        with self._db() as db:
            if self.enforce_keys:
                row = db.execute("SELECT id FROM inbox WHERE key = ?", (key,)).fetchone()
                if row:
                    return {"carrier_message_id": row[0]}
            cursor = db.execute(
                "INSERT INTO inbox (key, case_ref, invoice_number, body, received_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (key, case_ref, invoice_number, body, now.isoformat()),
            )
            return {"carrier_message_id": cursor.lastrowid}

    def lookup(self, key: str) -> dict | None:
        if self.lookup_down:
            raise LookupUnavailable(key)
        with self._db() as db:
            row = db.execute("SELECT id FROM inbox WHERE key = ? ORDER BY id", (key,)).fetchone()
        return {"carrier_message_id": row[0]} if row else None

    def replies(self, case_ref: str, now: datetime) -> list[dict]:
        """Replies that have arrived by `now`, oldest first."""
        with self._db() as db:
            waiting = db.execute(
                "SELECT i.id, i.invoice_number, i.received_at FROM inbox i "
                "LEFT JOIN replies r ON r.inbox_id = i.id "
                "WHERE i.case_ref = ? AND r.reply_id IS NULL ORDER BY i.id",
                (case_ref,),
            ).fetchall()
            for inbox_id, invoice_number, received in waiting:
                due = datetime.fromisoformat(received) + timedelta(days=REPLY_AFTER_DAYS)
                if due > now:
                    continue
                payload = self._compose(case_ref, inbox_id, invoice_number, due)
                if payload:
                    db.execute(
                        "INSERT OR IGNORE INTO replies VALUES (?, ?, ?, ?)",
                        (payload["reply_id"], case_ref, inbox_id, json.dumps(payload)),
                    )
            rows = db.execute(
                "SELECT payload FROM replies WHERE case_ref = ? ORDER BY inbox_id", (case_ref,)
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    # -- test and demo controls ---------------------------------------------------------

    def set_behavior(self, case_ref: str, behavior: str) -> None:
        if behavior not in BEHAVIORS:
            raise ValueError(f"unknown behavior {behavior!r}")
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO behaviors VALUES (?, ?)", (case_ref, behavior))

    def behavior(self, case_ref: str) -> str:
        with self._db() as db:
            row = db.execute(
                "SELECT behavior FROM behaviors WHERE case_ref = ?", (case_ref,)
            ).fetchone()
        return row[0] if row else "corrects"

    def inbox(self) -> list[dict]:
        with self._db() as db:
            rows = db.execute("SELECT key, case_ref, body FROM inbox ORDER BY id").fetchall()
        return [dict(zip(("key", "case_ref", "body"), row, strict=True)) for row in rows]

    # -- the carrier's own side ----------------------------------------------------------

    def _book(self, invoice_number: str) -> dict:
        for book in json.loads(self.books.read_text()):
            if invoice_number.split("-C")[0] == book["invoice_number"]:
                return book
        raise KeyError(invoice_number)

    def _compose(
        self, case_ref: str, inbox_id: int, invoice_number: str, sent: datetime
    ) -> dict | None:
        behavior = self.behavior(case_ref)
        if behavior == "silent":
            return None
        book = self._book(invoice_number)
        number = f"{book['invoice_number']}-C{inbox_id}"
        charges = [(code, Decimal(amount)) for code, amount in book["correct"]]
        path = self.directory / f"{number}.pdf"
        path.write_bytes(
            render(
                invoice_doc(
                    carrier=book["carrier"],
                    pro_number=book["pro_number"],
                    number=number,
                    invoice_date=date.fromisoformat(sent.date().isoformat()),
                    weight_lb=book["correct_weight_lb"],
                    freight_class=book["correct_class"],
                    charges=charges,
                    corrects=invoice_number,
                ),
                book["layout"],
            )
        )
        return {
            "reply_id": f"reply-{inbox_id}",
            "text": f"Revised invoice {number} replaces {invoice_number}.",
            "files": [{"path": str(path), "type": "invoice"}],
        }
