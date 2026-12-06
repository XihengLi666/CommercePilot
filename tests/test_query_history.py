import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from commercepilot.api import create_app
from commercepilot.config import Settings
from commercepilot.history import ConversationStore
from commercepilot.history_api import COOKIE_NAME
from commercepilot.procurement_agent import AgentAnswer

PUBLIC = Path(__file__).resolve().parents[1] / "fixtures/public"


def test_history_survives_restart_and_can_be_deleted(tmp_path):
    config = Settings(public_fixtures=PUBLIC, history_path=tmp_path / "history.sqlite3")
    with TestClient(create_app(config)) as client:
        initial = client.get("/conversations")
        assert initial.json() == []
        assert "HttpOnly" in initial.headers["set-cookie"]
        assert initial.headers["Cache-Control"] == "no-store"
        query = {"message": "AI-001 的显存是多少？", "request_id": str(uuid4())}
        original = client.post("/conversations/ask", json=query).json()
        conversation_id = original["conversation"]["id"]
        assert original["turn"]["answer"]["products"][0]["product"]["sku"] == "AI-001"
        assert client.post("/conversations/ask", json=query).json() == original
        conflict = client.post("/conversations/ask", json={**query, "message": "NB-001"})
        assert conflict.status_code == 409

        second_question = {"message": "NB-001", "conversation_id": conversation_id}
        second = client.post("/conversations/ask", json=second_question).json()
        assert second["turn"]["turn_number"] == 2
        other = client.post("/conversations/ask", json={"message": "3000元以内的笔记本"}).json()
        other_id = other["conversation"]["id"]
        assert [row["id"] for row in client.get("/conversations").json()] == [
            other_id,
            conversation_id,
        ]
        browser_cookie = client.cookies[COOKIE_NAME]

    with TestClient(create_app(config)) as restarted:
        assert restarted.get("/conversations").json() == []
        assert restarted.get(f"/conversations/{conversation_id}").status_code == 404
        assert restarted.delete(f"/conversations/{conversation_id}").status_code == 404
        assert restarted.post("/conversations/ask", json=second_question).status_code == 404

        restarted.cookies.clear()
        restarted.cookies.set(COOKIE_NAME, browser_cookie)
        restored = restarted.get(f"/conversations/{conversation_id}").json()
        assert restored["id"] == conversation_id
        assert restored["turns"] == [original["turn"], second["turn"]]
        assert restarted.delete(f"/conversations/{conversation_id}").status_code == 204
        assert restarted.get(f"/conversations/{conversation_id}").status_code == 404
        assert restarted.post("/conversations/ask", json=second_question).status_code == 404
        assert [row["id"] for row in restarted.get("/conversations").json()] == [other_id]

    with sqlite3.connect(config.history_path) as db:
        count = db.execute(
            "SELECT count(*) FROM query_turn WHERE conversation_id = ?", (conversation_id,)
        ).fetchone()[0]
        assert count == 0


def test_concurrent_saves_keep_each_unique_turn_once(tmp_path):
    store = ConversationStore.local(tmp_path / "history.sqlite3")
    store.initialize()
    first = uuid4()
    answer = AgentAnswer(answer="缓存的答案", mode="demo")

    def save(request_id: UUID, conversation_id: UUID | None = None):
        return store.save("owner", conversation_id, request_id, str(request_id), answer)

    with ThreadPoolExecutor(max_workers=4) as workers:
        duplicates = list(workers.map(save, [first] * 4))
        assert [saved.turn.turn_number for saved in duplicates] == [1] * 4
        ids = [uuid4() for _ in range(6)]
        turns = list(workers.map(lambda request_id: save(request_id, first), ids))

    assert sorted(saved.turn.turn_number for saved in turns) == list(range(2, 8))
    history = store.get("owner", first)
    assert history.turn_count == len(history.turns) == 7
    assert {turn.question for turn in history.turns} == {str(item) for item in [first, *ids]}
