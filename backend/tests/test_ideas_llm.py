"""Idea generation with Claude: small batches, and no charge when Claude's reply is unusable."""
from __future__ import annotations

import json
from types import SimpleNamespace

import anthropic
import pytest

from app import tenancy
from app.db import SessionLocal
from app.services import credits, ideas, llm
from app.services.app_settings import update_setting
from test_billing import signup, subscribe, ws_of


class FakeClient:
    """Stands in for anthropic.Anthropic: replays queued replies and records each request."""
    queue: list = []
    calls: list = []

    def __init__(self, **_):
        self.messages = SimpleNamespace(stream=self._stream)
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **params):
        FakeClient.calls.append(params)
        text, stop = FakeClient.queue.pop(0)
        msg = SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=text)],
                              usage=SimpleNamespace(input_tokens=3000, output_tokens=16000 if stop == "max_tokens" else 4000,
                                                    cache_creation_input_tokens=0, cache_read_input_tokens=0))
        return _Ctx(msg)


class _Ctx:
    def __init__(self, msg):
        self.msg = msg

    def __enter__(self):
        return SimpleNamespace(get_final_message=lambda: self.msg)

    def __exit__(self, *a):
        return False


WORDS = ("otter volcano lantern cactus comet walrus violin glacier pretzel falcon tundra mosaic quartz harbor "
         "nebula saffron canyon origami beetle monsoon").split()


def _ideas(n, start=0):
    """n ideas whose titles share no words, so the duplicate filter keeps them all."""
    picks = [(WORDS[(start + i) % 20], WORDS[(start + i * 3 + 7) % 20], start + i) for i in range(n)]
    return json.dumps({"ideas": [{"title": f"{a} {b} x{k}", "concept": f"{a} {b}", "scores": {}}
                                 for a, b, k in picks]})


@pytest.fixture
def claude(client, monkeypatch):
    monkeypatch.setattr(anthropic, "Anthropic", FakeClient)
    monkeypatch.setattr(llm, "get_secret", lambda db, name: "sk-test" if name == "ANTHROPIC_API_KEY" else None)
    db = SessionLocal()
    update_setting(db, "models", {"ai_enabled": True})
    update_setting(db, "platform_budget", {"daily_limit_usd": 50.0, "monthly_limit_usd": 800.0})
    db.close()
    FakeClient.queue, FakeClient.calls = [], []
    yield FakeClient
    db = SessionLocal()
    update_setting(db, "models", {"ai_enabled": False})
    db.close()


def test_cut_off_reply_refunds_the_customers_credits(claude):
    c = signup("cutoff@example.test")
    db = SessionLocal()
    tenancy.scope(db, ws_of(c))
    before = credits.balance(db)
    claude.queue.append(('{"ideas": [{"title": "half an ide', "max_tokens"))
    with pytest.raises(llm.LLMError, match="refunded"):
        llm.complete_json(db, system="s", prompt="p", operation="idea_generation", confirmed=True)
    assert credits.balance(db) == before  # charged for the attempt, then given back
    db.close()


def test_research_asks_for_five_ideas_per_call_at_medium_effort(claude, fake):
    c = signup("batches@example.test")
    subscribe(c, fake, "starter")  # Free's 50 credits a day only covers one call's worst case
    db = SessionLocal()
    tenancy.scope(db, ws_of(c))
    claude.queue += [(_ideas(5, 0), "end_turn"), (_ideas(5, 5), "end_turn"), (_ideas(2, 10), "end_turn")]
    cycle = ideas.run_cycle(db, confirmed=True, n=12)
    assert len(claude.calls) == 3
    assert all(call["extra_body"]["output_config"]["effort"] == "medium" for call in claude.calls)
    assert "Generate 5 fresh ideas" in claude.calls[0]["messages"][0]["content"]
    assert "Generate 2 fresh ideas" in claude.calls[2]["messages"][0]["content"]
    assert cycle.status == "done" and cycle.idea_count == 12
    db.close()


def test_research_keeps_the_ideas_made_before_a_later_call_fails(claude, fake):
    c = signup("partial@example.test")
    subscribe(c, fake, "starter")
    db = SessionLocal()
    tenancy.scope(db, ws_of(c))
    claude.queue += [(_ideas(5, 12), "end_turn"), ('{"ideas": [', "max_tokens")]
    cycle = ideas.run_cycle(db, confirmed=True, n=10)
    assert cycle.status == "done" and cycle.idea_count == 5
    assert "Made 5 of 10 ideas" in cycle.notes
    db.close()
