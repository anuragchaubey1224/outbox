"""Thin, opinionated wrapper around the Claude API.

Everything the pipeline needs from the model goes through `parse_structured`, so
stop-reason handling, retries, caching and cost accounting live in exactly one place.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import anthropic
from pydantic import BaseModel

from app.config import Effort, settings

log = logging.getLogger(__name__)

# USD per million tokens for claude-opus-5-6.
# Cache writes bill at ~1.25x input, cache reads at ~0.05x input.
_PRICING: dict[str, tuple[float, float, float, float]] = {
    # model: (input, output, cache_write, cache_read)
    "claude-opus-5-6": (4.00, 20.00, 5.00, 0.20),
    "claude-opus-5-5": (4.00, 20.00, 5.00, 0.20),
    "claude-sonnet-5-6": (2.00, 10.00, 2.50, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}

_client: anthropic.Anthropic | None = None


def get_client() -> anthropic.Anthropic:
    """Single shared client. Resolves credentials from the environment:
    ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, or an `ant auth login` profile."""
    global _client
    if _client is None:
        kwargs: dict[str, Any] = {"max_retries": 3, "timeout": 120.0}
        if settings.anthropic_api_key:
            kwargs["api_key"] = settings.anthropic_api_key
        _client = anthropic.Anthropic(**kwargs)
    return _client


@dataclass
class Spend:
    """Running token/cost tally so the product can show real numbers per application."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    calls: int = 0
    by_step: dict[str, float] = field(default_factory=dict)

    def add(self, step: str, usage: Any, model: str) -> float:
        inp = getattr(usage, "input_tokens", 0) or 0
        out = getattr(usage, "output_tokens", 0) or 0
        cw = getattr(usage, "cache_creation_input_tokens", 0) or 0
        cr = getattr(usage, "cache_read_input_tokens", 0) or 0

        self.input_tokens += inp
        self.output_tokens += out
        self.cache_write_tokens += cw
        self.cache_read_tokens += cr
        self.calls += 1

        p_in, p_out, p_cw, p_cr = _PRICING.get(model, _PRICING["claude-opus-5-6"])
        cost = (
            inp * p_in + out * p_out + cw * p_cw + cr * p_cr
        ) / 1_000_000
        self.by_step[step] = self.by_step.get(step, 0.0) + cost
        return cost

    @property
    def total_usd(self) -> float:
        return sum(self.by_step.values())

    def summary(self) -> str:
        parts = ", ".join(f"{k}=${v:.4f}" for k, v in self.by_step.items())
        return (
            f"${self.total_usd:.4f} across {self.calls} call(s) "
            f"[{parts}] "
            f"(in={self.input_tokens} out={self.output_tokens} "
            f"cache_w={self.cache_write_tokens} cache_r={self.cache_read_tokens})"
        )


class ModelRefusal(RuntimeError):
    """The safety classifier declined the request and no fallback rescued it."""


class SchemaEnforcementFailed(RuntimeError):
    """The model could not produce output matching the schema, twice."""


def _system_blocks(system: str, cache: bool) -> list[dict[str, Any]]:
    """System prompt as content blocks.

    When `cache` is on we mark the block ephemeral. Because caching is a prefix match,
    the caller must keep this string byte-identical between calls — no timestamps,
    no UUIDs, no reordered dicts.
    """
    block: dict[str, Any] = {"type": "text", "text": system}
    if cache:
        block["cache_control"] = {"type": "ephemeral"}
    return [block]


def parse_structured[T: BaseModel](
    *,
    step: str,
    system: str,
    content: list[dict[str, Any]] | str,
    output_model: type[T],
    effort: Effort = "medium",
    max_tokens: int = 16000,
    cache_system: bool = True,
    spend: Spend | None = None,
    _retry: int = 0,
) -> T:
    """Run one structured-output call and return a validated model instance.

    `content` is either a plain string or a list of content blocks (for images).
    """
    client = get_client()
    model = settings.apply_model

    request: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "system": _system_blocks(system, cache_system),
        "messages": [
            {"role": "user", "content": content if isinstance(content, list) else content}
        ],
        "output_format": output_model,
        # format is merged into output_config by the SDK; effort rides alongside it.
        "output_config": {"effort": effort},
    }

    use_fallback = settings.enable_refusal_fallback and _retry == 0
    try:
        if use_fallback:
            response = client.beta.messages.parse(
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                **request,
            )
        else:
            response = client.messages.parse(**request)
    except anthropic.BadRequestError as exc:
        # The refusal-fallback beta is not available everywhere. Degrade rather than die.
        if use_fallback:
            log.warning("refusal fallback rejected (%s); retrying without it", exc)
            return parse_structured(
                step=step,
                system=system,
                content=content,
                output_model=output_model,
                effort=effort,
                max_tokens=max_tokens,
                cache_system=cache_system,
                spend=spend,
                _retry=_retry + 1,
            )
        raise

    if spend is not None:
        spend.add(step, response.usage, model)

    stop = response.stop_reason

    if stop == "refusal":
        detail = getattr(response, "stop_details", None)
        category = getattr(detail, "category", None)
        raise ModelRefusal(f"step={step} declined (category={category})")

    if stop == "schema_enforcement_failed":
        # Per the API contract: discard this response entirely and resend.
        if _retry < 2:
            log.warning("schema_enforcement_failed on step=%s; resending", step)
            return parse_structured(
                step=step,
                system=system,
                content=content,
                output_model=output_model,
                effort=effort,
                max_tokens=max_tokens,
                cache_system=cache_system,
                spend=spend,
                _retry=_retry + 1,
            )
        raise SchemaEnforcementFailed(f"step={step} never matched schema")

    if stop != "end_turn":
        raise RuntimeError(f"step={step} produced no usable output (stop_reason={stop})")

    parsed = response.parsed_output
    if parsed is None:
        raise RuntimeError(f"step={step} returned an empty response")
    return parsed
