import hashlib
import re
import sqlite3
from collections.abc import Callable, Iterator
from secrets import token_urlsafe
from typing import Annotated
from uuid import UUID, uuid4

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, StringConstraints

from commercepilot.history import (
    Conversation,
    ConversationNotFound,
    ConversationStore,
    ConversationSummary,
    SavedQuery,
)
from commercepilot.procurement_agent import AgentAnswer

COOKIE_NAME = "commercepilot_history"
COOKIE_FORMAT = re.compile(r"[A-Za-z0-9_-]{43}")


class AgentQuestion(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class ConversationQuery(AgentQuestion):
    conversation_id: UUID | None = None
    request_id: UUID = Field(default_factory=uuid4)


def _browser_owner(request: Request, response: Response) -> str:
    response.headers["Cache-Control"] = "no-store"
    token = request.cookies.get(COOKIE_NAME)
    if not token or not COOKIE_FORMAT.fullmatch(token):
        token = token_urlsafe(32)
        response.set_cookie(
            COOKIE_NAME,
            token,
            max_age=365 * 24 * 60 * 60,
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="strict",
        )
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _storage_errors() -> Iterator[None]:
    try:
        yield
    except ConversationNotFound as exc:
        raise HTTPException(404, "这段查询已删除或不可访问。") from exc
    except (sqlite3.Error, psycopg.Error) as exc:
        raise HTTPException(503, "查询记录暂时不可用，请稍后重试。") from exc


Owner = Annotated[str, Depends(_browser_owner)]


def create_history_router(store: ConversationStore, ask: Callable[[str], AgentAnswer]) -> APIRouter:
    router = APIRouter(
        prefix="/conversations",
        tags=["查询历史"],
        dependencies=[Depends(_storage_errors, scope="function")],
    )

    @router.get("")
    def list_conversations(owner: Owner) -> list[ConversationSummary]:
        return store.list(owner)

    @router.post("/ask")
    def save_query(question: ConversationQuery, owner: Owner) -> SavedQuery:
        target = question.conversation_id or question.request_id
        saved = store.find_turn(owner, target, question.request_id)
        if saved is None:
            if question.conversation_id and not store.exists(owner, target):
                raise ConversationNotFound
            answer = ask(question.message)
            saved = store.save(
                owner, question.conversation_id, question.request_id, question.message, answer
            )
        if saved.turn.question != question.message:
            raise HTTPException(409, "此请求编号已用于另一条问题。")
        return saved

    @router.get("/{conversation_id}")
    def open_conversation(conversation_id: UUID, owner: Owner) -> Conversation:
        return store.get(owner, conversation_id)

    @router.delete("/{conversation_id}", status_code=204)
    def delete_conversation(conversation_id: UUID, owner: Owner) -> None:
        store.delete(owner, conversation_id)

    return router
