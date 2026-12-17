"""Claude adapter: JSON-producing completions with cost guard + usage tracking.

Premium tier (default claude-opus-5-5) is used for creative/strategic work; the cheap tier
(default claude-haiku-5-5) for triage/classification, per your cost requirements.
If no Anthropic credential is configured, `available()` is False and callers use their
clearly-labelled offline generators instead.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

from ..security import get_secret
from . import costs
from .app_settings import get_setting

FALLBACK_CAPABLE = {"claude-opus-5-5", "claude-fable-5-2", "claude-opus-5", "claude-fable-5-1"}


class LLMError(Exception):
    pass


@dataclass
class LLMResult:
    data: dict | list
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float


def configured(db: Session) -> bool:
    return bool(get_secret(db, "ANTHROPIC_API_KEY"))


def enabled(db: Session) -> bool:
    return bool(get_setting(db, "models").get("ai_enabled", True))


def available(db: Session) -> bool:
    """True only when a key is saved AND AI generation is switched on in Settings."""
    return configured(db) and enabled(db)


def offline_reason(db: Session) -> str:
    if not configured(db):
        return "No Anthropic key configured"
    return "AI generation is switched off in Settings (offline mode)"


def model_for(db: Session, tier: str) -> str:
    m = get_setting(db, "models")
    model = m["premium"] if tier == "premium" else m["cheap"]
    from .. import tenancy

    ws = tenancy.current(db)
    if ws is not None:
        from . import billing, plans

        if model in plans.PREMIUM_LLMS and not billing.effective_plan(db, ws).premium_models:
            return plans.STANDARD_LLM  # plans without premium models write with Claude Sonnet
    return model


def estimate(db: Session, tier: str, prompt_chars: int, max_tokens: int) -> float:
    """Conservative pre-call estimate: assumes the full output budget is used."""
    return costs.estimate_llm(model_for(db, tier), int(prompt_chars / 3.5) + 400, max_tokens)


def extract_json(text: str):
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    for opener, closer in (("{", "}"), ("[", "]")):
        start = text.find(opener)
        end = text.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                continue
    raise LLMError("Model did not return valid JSON")


def complete_json(db: Session, *, system: str, prompt: str, tier: str = "premium", max_tokens: int = 8000,
                  operation: str = "llm", confirmed: bool = False, effort: str | None = None,
                  idea_id: int | None = None, script_id: int | None = None) -> LLMResult:
    import anthropic

    key = get_secret(db, "ANTHROPIC_API_KEY")
    if not key:
        raise LLMError("ANTHROPIC_API_KEY is not configured")
    model = model_for(db, tier)
    est = estimate(db, tier, len(system) + len(prompt), max_tokens)
    costs.guard(db, est, f"{operation} with {model}", confirmed=confirmed, price_key=model)

    if effort is None:
        effort = get_setting(db, "models").get("premium_effort", "high") if tier == "premium" else "low"
    client = anthropic.Anthropic(api_key=key, max_retries=2, timeout=600)
    params = dict(
        model=model,
        max_tokens=max_tokens,
        # Stable system prompt first so it can be served from the prompt cache across calls.
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": prompt}],
    )
    extra_body: dict = {"output_config": {"effort": effort}}
    try:
        if model in FALLBACK_CAPABLE:
            # Server-side refusal fallback (routes a declined request to a fallback model).
            extra_body["fallbacks"] = "default"
            with client.beta.messages.stream(**params, betas=["server-side-fallback-2026-07-01"],
                                             extra_body=extra_body) as stream:
                msg = stream.get_final_message()
        else:
            with client.messages.stream(**params, extra_body=extra_body) as stream:
                msg = stream.get_final_message()
    except anthropic.RateLimitError as e:
        costs.record(db, provider="anthropic", model=model, operation=operation, cost_usd=0, success=False,
                     error="rate limited", idea_id=idea_id, script_id=script_id)
        raise LLMError("Anthropic rate limit hit; retry shortly") from e
    except anthropic.AuthenticationError as e:
        raise LLMError("Anthropic API key was rejected; update it in Settings") from e
    except anthropic.APIStatusError as e:
        costs.record(db, provider="anthropic", model=model, operation=operation, cost_usd=0, success=False,
                     error=str(e)[:500], idea_id=idea_id, script_id=script_id)
        raise LLMError(f"Anthropic API error {e.status_code}: {getattr(e, 'message', e)}") from e
    except anthropic.APIConnectionError as e:
        raise LLMError("Could not reach the Anthropic API") from e

    u = msg.usage
    in_tok = (u.input_tokens or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0)
    cached_tok = getattr(u, "cache_read_input_tokens", 0) or 0
    pin, pout = costs.LLM_PRICES.get(model, (4.0, 20.0))
    cost = in_tok / 1e6 * pin + cached_tok / 1e6 * pin * 0.1 + u.output_tokens / 1e6 * pout
    rec = costs.record(db, provider="anthropic", model=model, operation=operation, cost_usd=cost,
                       input_units=in_tok + cached_tok, output_units=u.output_tokens, cached=cached_tok > 0,
                       idea_id=idea_id, script_id=script_id)

    def unusable(reason: str) -> LLMError:
        """No usable output: give the customer's credits back (the platform absorbs the provider cost)."""
        charged = float(getattr(rec, "credits_charged", 0) or 0)
        if charged > 0:
            from . import credits

            credits.refund(db, charged, f"Refund: {operation.replace('_', ' ')} produced no usable result",
                           "usage_record", rec.id)
        return LLMError(reason + (" Your credits for this attempt were refunded." if charged > 0 else ""))

    if msg.stop_reason == "refusal":
        raise unusable("The model declined this request. Try rephrasing the topic.")
    text = "".join(getattr(b, "text", "") for b in msg.content if getattr(b, "type", "") == "text")
    if msg.stop_reason == "max_tokens" and not text.rstrip().endswith(("}", "]", "```")):
        raise unusable("Claude's answer ran too long and was cut off.")
    try:
        data = extract_json(text)
    except LLMError:
        raise unusable("Claude's answer couldn't be read.") from None
    return LLMResult(data=data, model=model, input_tokens=in_tok, output_tokens=u.output_tokens, cost_usd=cost)
