"""Every paid model call goes through here: priced, logged, and capped by MAX_SPEND_USD."""

import json
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import anthropic

from app.config import ROOT, Settings

# USD per million tokens (input, output), first-party API list prices as of 2026-12-10.
PRICES = {
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),  # prompts up to 100K tokens
    "claude-sonnet-5-6": (Decimal("2.00"), Decimal("10.00")),
    "claude-sonnet-5-5": (Decimal("2.00"), Decimal("10.00")),  # refusal fallback
}
LEDGER = ROOT / "var" / "spend.jsonl"  # one ledger across every database


class SpendLimitReached(Exception):
    pass


class ModelUnavailable(Exception):
    pass


def cost_of(model: str, input_tokens: int, output_tokens: int) -> Decimal:
    if model not in PRICES:
        raise ValueError(f"no price known for {model}: refusing to make an uncosted call")
    input_price, output_price = PRICES[model]
    return (input_tokens * input_price + output_tokens * output_price) / Decimal(1_000_000)


@dataclass
class Call:
    case_id: str | None
    node: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    latency_ms: int


class Meter:
    def __init__(self, limit_usd: Decimal, ledger: Path = LEDGER, record=None):
        self.limit_usd = limit_usd
        self.ledger = ledger
        self.record = record  # optional: also writes the model_calls table

    def spent(self) -> Decimal:
        if not self.ledger.exists():
            return Decimal(0)
        lines = self.ledger.read_text().splitlines()
        return sum((Decimal(json.loads(line)["cost_usd"]) for line in lines), Decimal(0))

    def check(self) -> None:
        if self.spent() >= self.limit_usd:
            raise SpendLimitReached(f"spent ${self.spent():.4f} of ${self.limit_usd}")

    def add(self, call: Call) -> None:
        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        entry = {**call.__dict__, "cost_usd": str(call.cost_usd), "at": datetime.now().isoformat()}
        with self.ledger.open("a") as handle:
            handle.write(json.dumps(entry) + "\n")
        if self.record:
            self.record(call)


class Models:
    """A thin, metered wrapper. The SDK itself retries twice with backoff."""

    def __init__(self, settings: Settings, meter: Meter, client=None):
        if client is None:
            key = settings.anthropic_api_key
            if not key or not key.get_secret_value():
                raise ModelUnavailable("LLM_MODE=live needs ANTHROPIC_API_KEY in .env")
            client = anthropic.Anthropic(api_key=key.get_secret_value(), max_retries=2)
        self.client = client
        self.meter = meter

    def create(self, *, node: str, case_id: str | None = None, **request):
        self.meter.check()
        cost_of(request["model"], 0, 0)  # fail before spending
        started = time.monotonic()
        try:
            # Refusal fallbacks are served by the beta endpoint.
            api = self.client.beta.messages if "fallbacks" in request else self.client.messages
            response = api.create(**request)
        except anthropic.APIError as error:
            raise ModelUnavailable(f"{type(error).__name__}: {error}") from error
        # After a fallback, `iterations` lists every attempt that was billed.
        attempts = getattr(response.usage, "iterations", None) or [response.usage]
        tokens_in = sum(
            a.input_tokens
            + (getattr(a, "cache_creation_input_tokens", 0) or 0)
            + (getattr(a, "cache_read_input_tokens", 0) or 0)
            for a in attempts
        )
        tokens_out = sum(a.output_tokens for a in attempts)
        served = getattr(response, "model", None)
        model = served if served in PRICES else request["model"]
        self.meter.add(
            Call(
                case_id=case_id,
                node=node,
                model=model,
                input_tokens=tokens_in,
                output_tokens=tokens_out,
                cost_usd=cost_of(model, tokens_in, tokens_out),
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        )
        return response
