import sqlite3
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from pydantic import BaseModel

from commercepilot.procurement_agent import AgentAnswer

Connection = sqlite3.Connection | psycopg.Connection
SCHEMA = Path(__file__).with_name("query_history.sql")


class ConversationSummary(BaseModel):
    id: UUID
    title: str
    updated_at: datetime
    turn_count: int


class QueryTurn(BaseModel):
    turn_number: int
    question: str
    answer: AgentAnswer


class Conversation(ConversationSummary):
    turns: list[QueryTurn]


class SavedQuery(BaseModel):
    conversation: ConversationSummary
    turn: QueryTurn


class ConversationNotFound(Exception):
    pass


def _execute(conn: Connection, sql: str, *params: Any):
    if isinstance(conn, sqlite3.Connection):
        return conn.execute(sql.replace("%s", "?"), params)
    return conn.execute(sql, params)


def _read_turn(row) -> QueryTurn:
    return QueryTurn(
        turn_number=row["turn_number"],
        question=row["question"],
        answer=AgentAnswer.model_validate_json(row["answer_json"]),
    )


class ConversationStore:
    def __init__(
        self,
        connect: Callable[[], AbstractContextManager[Connection]],
        local_path: Path | None = None,
    ):
        self.connect = connect
        self.local_path = local_path

    @classmethod
    def local(cls, path: Path) -> "ConversationStore":
        @contextmanager
        def connect() -> Iterator[sqlite3.Connection]:
            with closing(sqlite3.connect(path, timeout=5)) as conn, conn:
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA foreign_keys = ON")
                yield conn

        return cls(connect, local_path=path)

    def initialize(self) -> None:
        if self.local_path is not None:
            self.local_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            if isinstance(conn, sqlite3.Connection):
                conn.executescript(SCHEMA.read_text(encoding="utf-8"))
            else:
                conn.execute("SELECT 1 FROM query_conversation JOIN query_turn ON false")

    def list(self, owner: str) -> list[ConversationSummary]:
        with self.connect() as conn:
            rows = _execute(
                conn,
                """
                SELECT id, title, updated_at, turn_count FROM query_conversation
                WHERE owner_key = %s ORDER BY updated_at DESC, id
                """,
                owner,
            ).fetchall()
        return [ConversationSummary.model_validate(dict(row)) for row in rows]

    def exists(self, owner: str, conversation_id: UUID) -> bool:
        with self.connect() as conn:
            return (
                _execute(
                    conn,
                    "SELECT 1 FROM query_conversation WHERE owner_key = %s AND id = %s",
                    owner,
                    str(conversation_id),
                ).fetchone()
                is not None
            )

    def get(self, owner: str, conversation_id: UUID) -> Conversation:
        with self.connect() as conn:
            rows = _execute(
                conn,
                """
                SELECT c.id, c.title, c.updated_at, c.turn_count, t.turn_number,
                       t.question, t.answer_json
                FROM query_conversation AS c JOIN query_turn AS t ON c.id = t.conversation_id
                WHERE c.owner_key = %s AND c.id = %s ORDER BY t.turn_number
                """,
                owner,
                str(conversation_id),
            ).fetchall()
        if not rows:
            raise ConversationNotFound
        return Conversation(**dict(rows[0]), turns=[_read_turn(row) for row in rows])

    def find_turn(self, owner: str, conversation_id: UUID, request_id: UUID) -> SavedQuery | None:
        with self.connect() as conn:
            row = self._find_turn(conn, owner, conversation_id, request_id)
        if row:
            return SavedQuery(
                conversation=ConversationSummary.model_validate(dict(row)),
                turn=_read_turn(row),
            )
        return None

    @staticmethod
    def _find_turn(conn: Connection, owner: str, conversation_id: UUID, request_id: UUID):
        return _execute(
            conn,
            """
            SELECT c.id, c.title, c.updated_at, c.turn_count, t.turn_number,
                   t.question, t.answer_json
            FROM query_conversation AS c JOIN query_turn AS t ON c.id = t.conversation_id
            WHERE c.owner_key = %s AND c.id = %s AND t.request_id = %s
            """,
            owner,
            str(conversation_id),
            str(request_id),
        ).fetchone()

    def save(
        self,
        owner: str,
        conversation_id: UUID | None,
        request_id: UUID,
        question: str,
        answer: AgentAnswer,
    ) -> SavedQuery:
        target = conversation_id or request_id
        now = datetime.now(UTC).isoformat(timespec="microseconds")
        with self.connect() as conn:
            if conversation_id is None:
                title = " ".join(question.split())
                title = title if len(title) <= 65 else f"{title[:64]}…"
                _execute(
                    conn,
                    """
                    INSERT INTO query_conversation (id, owner_key, title, updated_at)
                    VALUES (%s, %s, %s, %s) ON CONFLICT (id) DO NOTHING
                    """,
                    str(target),
                    owner,
                    title,
                    now,
                )

            # Lock the conversation before checking the retry key or allocating a turn number.
            conversation = _execute(
                conn,
                """
                UPDATE query_conversation SET turn_count = turn_count
                WHERE owner_key = %s AND id = %s RETURNING id, title, updated_at, turn_count
                """,
                owner,
                str(target),
            ).fetchone()
            if conversation is None:
                raise ConversationNotFound
            previous = self._find_turn(conn, owner, target, request_id)
            if previous is not None:
                return SavedQuery(
                    conversation=ConversationSummary.model_validate(dict(conversation)),
                    turn=_read_turn(previous),
                )

            turn_number = conversation["turn_count"] + 1
            updated_at = max(conversation["updated_at"], now)
            _execute(
                conn,
                "UPDATE query_conversation SET turn_count = %s, updated_at = %s WHERE id = %s",
                turn_number,
                updated_at,
                str(target),
            )
            _execute(
                conn,
                """
                INSERT INTO query_turn
                    (conversation_id, turn_number, request_id, question, answer_json)
                VALUES (%s, %s, %s, %s, %s)
                """,
                str(target),
                turn_number,
                str(request_id),
                question,
                answer.model_dump_json(),
            )
            return SavedQuery(
                conversation=ConversationSummary(
                    id=target,
                    title=conversation["title"],
                    updated_at=updated_at,
                    turn_count=turn_number,
                ),
                turn=QueryTurn(turn_number=turn_number, question=question, answer=answer),
            )

    def delete(self, owner: str, conversation_id: UUID) -> None:
        with self.connect() as conn:
            row = _execute(
                conn,
                "DELETE FROM query_conversation WHERE owner_key = %s AND id = %s RETURNING id",
                owner,
                str(conversation_id),
            ).fetchone()
            if row is None:
                raise ConversationNotFound
