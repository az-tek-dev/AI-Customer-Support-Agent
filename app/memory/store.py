from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class SessionRecord:
    session_id: str
    customer_id: str | None
    title: str
    summary: str
    created_at: str
    updated_at: str
    message_count: int = 0


@dataclass
class MessageRecord:
    message_id: str
    session_id: str
    role: str
    content: str
    metadata: dict[str, Any]
    created_at: str


class ConversationStore:
    """SQLite-backed conversation memory with a sliding window and rolling summary."""

    def __init__(self, db_path: Path, window_size: int = 12) -> None:
        self.db_path = db_path
        self.window_size = window_size
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _init_db(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    customer_id TEXT,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    message_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    metadata TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_messages_session
                    ON messages(session_id, created_at);
                """
            )

    def create_session(self, customer_id: str | None = None, title: str | None = None) -> SessionRecord:
        session_id = str(uuid.uuid4())
        now = utc_now()
        record = SessionRecord(
            session_id=session_id,
            customer_id=customer_id,
            title=title or "New conversation",
            summary="",
            created_at=now,
            updated_at=now,
        )
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO sessions (session_id, customer_id, title, summary, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    record.session_id,
                    record.customer_id,
                    record.title,
                    record.summary,
                    record.created_at,
                    record.updated_at,
                ),
            )
        return record

    def get_session(self, session_id: str) -> SessionRecord | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT s.*, COUNT(m.message_id) AS message_count
                FROM sessions s
                LEFT JOIN messages m ON m.session_id = s.session_id
                WHERE s.session_id = ?
                GROUP BY s.session_id
                """,
                (session_id,),
            ).fetchone()
        if not row:
            return None
        return SessionRecord(
            session_id=row["session_id"],
            customer_id=row["customer_id"],
            title=row["title"],
            summary=row["summary"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            message_count=row["message_count"],
        )

    def list_sessions(self, limit: int = 50) -> list[SessionRecord]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT s.*, COUNT(m.message_id) AS message_count
                FROM sessions s
                LEFT JOIN messages m ON m.session_id = s.session_id
                GROUP BY s.session_id
                ORDER BY s.updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            SessionRecord(
                session_id=row["session_id"],
                customer_id=row["customer_id"],
                title=row["title"],
                summary=row["summary"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                message_count=row["message_count"],
            )
            for row in rows
        ]

    def delete_session(self, session_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
            return cursor.rowcount > 0

    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> MessageRecord:
        if not self.get_session(session_id):
            raise KeyError(f"Unknown session: {session_id}")
        record = MessageRecord(
            message_id=str(uuid.uuid4()),
            session_id=session_id,
            role=role,
            content=content,
            metadata=metadata or {},
            created_at=utc_now(),
        )
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO messages (message_id, session_id, role, content, metadata, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    record.message_id,
                    record.session_id,
                    record.role,
                    record.content,
                    json.dumps(record.metadata),
                    record.created_at,
                ),
            )
            title_update = None
            if role == "user":
                existing = connection.execute(
                    "SELECT title FROM sessions WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
                if existing and existing["title"] == "New conversation":
                    title_update = content.strip().replace("\n", " ")[:72]
            if title_update:
                connection.execute(
                    "UPDATE sessions SET title = ?, updated_at = ? WHERE session_id = ?",
                    (title_update, record.created_at, session_id),
                )
            else:
                connection.execute(
                    "UPDATE sessions SET updated_at = ? WHERE session_id = ?",
                    (record.created_at, session_id),
                )
        self._refresh_summary(session_id)
        return record

    def get_messages(self, session_id: str, limit: int | None = None) -> list[MessageRecord]:
        query = """
            SELECT * FROM messages
            WHERE session_id = ?
            ORDER BY created_at ASC
        """
        params: tuple[Any, ...] = (session_id,)
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        messages = [
            MessageRecord(
                message_id=row["message_id"],
                session_id=row["session_id"],
                role=row["role"],
                content=row["content"],
                metadata=json.loads(row["metadata"] or "{}"),
                created_at=row["created_at"],
            )
            for row in rows
        ]
        if limit is not None:
            return messages[-limit:]
        return messages

    def get_context_messages(self, session_id: str) -> list[MessageRecord]:
        return self.get_messages(session_id, limit=self.window_size)

    def update_customer_id(self, session_id: str, customer_id: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE sessions SET customer_id = ?, updated_at = ? WHERE session_id = ?",
                (customer_id, utc_now(), session_id),
            )

    def update_summary(self, session_id: str, summary: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE sessions SET summary = ?, updated_at = ? WHERE session_id = ?",
                (summary, utc_now(), session_id),
            )

    def _refresh_summary(self, session_id: str) -> None:
        messages = self.get_messages(session_id)
        if len(messages) <= self.window_size:
            return
        older = messages[: -self.window_size]
        snippets = []
        for message in older[-8:]:
            prefix = "Customer" if message.role == "user" else "Agent"
            snippets.append(f"{prefix}: {message.content[:180]}")
        summary = "Earlier conversation:\n" + "\n".join(snippets)
        self.update_summary(session_id, summary)

    def as_chat_history(self, session_id: str) -> list[dict[str, str]]:
        history: list[dict[str, str]] = []
        session = self.get_session(session_id)
        if session and session.summary:
            history.append(
                {
                    "role": "system",
                    "content": f"Conversation summary for long-term memory:\n{session.summary}",
                }
            )
        for message in self.get_context_messages(session_id):
            if message.role in {"user", "assistant"}:
                history.append({"role": message.role, "content": message.content})
        return history
