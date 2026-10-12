"""Thin LLM provider interface: structured output through OpenAI's Responses API
(client.responses.parse with a pydantic text_format), a disk cache, and a per-call usage log.

Prompt layout, static first so OpenAI's prompt cache can reuse it across calls:
  1. the output schema (text_format), which OpenAI renders into the prefix
  2. a developer message holding the static instructions, ending in a cache breakpoint
  3. a user message holding everything variable (the chat context and the message)
With llm.prompt_cache = explicit, only that breakpoint is written to OpenAI's cache. Top-level
`instructions` can't carry a breakpoint (OpenAI prompt caching guide), so it isn't used.

Model, reasoning effort and prices come from config; the API key from .env. The local disk cache
key is hash(model + effort + prompt_version + instructions + input + schema), so changing any of
them re-asks. The usage log holds counts and cost only, never message text. Responses are not
stored on OpenAI's side (store=False).
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Generic, TypeVar

from pydantic import BaseModel

from purchase_agent.config import ROOT, LLMConfig

T = TypeVar("T", bound=BaseModel)

CACHE_DIR = ROOT / "data" / "cache" / "llm"
USAGE_LOG = ROOT / "data" / "logs" / "llm_calls.jsonl"


class LLMError(RuntimeError):
    """The call produced no usable structured output (refusal, truncation, API error)."""


@dataclass
class Usage:
    input_tokens: int = 0
    cached_input_tokens: int = 0  # read from OpenAI's prompt cache
    cache_write_tokens: int = 0  # written to it (billed above the normal input rate)
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cost_usd: float | None = None


@dataclass
class LLMResult(Generic[T]):
    parsed: T
    model: str
    prompt_version: str
    usage: Usage
    from_cache: bool
    seconds: float


class LLM:
    def __init__(self, cfg: LLMConfig, api_key: str | None) -> None:
        if cfg.provider != "openai":
            raise ValueError(f"unsupported llm.provider {cfg.provider!r}")
        if not cfg.model:
            raise ValueError("llm.model is not set in config")
        self.cfg = cfg
        self._api_key = api_key
        self._client = None  # created on the first uncached call, so cached runs need no key

    def _cost(self, u: Usage) -> float | None:
        c = self.cfg
        if c.input_cost_usd_per_mtok is None or c.output_cost_usd_per_mtok is None:
            return None
        def rate(x: float | None) -> float:
            return c.input_cost_usd_per_mtok if x is None else x

        # cached and written tokens are both counted inside input_tokens
        uncached = max(0, u.input_tokens - u.cached_input_tokens - u.cache_write_tokens)
        return (
            uncached * c.input_cost_usd_per_mtok
            + u.cached_input_tokens * rate(c.cached_input_cost_usd_per_mtok)
            + u.cache_write_tokens * rate(c.cache_write_cost_usd_per_mtok)
            + u.output_tokens * c.output_cost_usd_per_mtok
        ) / 1_000_000

    def parse(self, *, instructions: str, input: str, schema: type[T], prompt_version: str) -> LLMResult[T]:
        c = self.cfg
        key = hashlib.sha256(json.dumps(
            [c.model, c.reasoning_effort, prompt_version, instructions, input, schema.model_json_schema()],
            sort_keys=True,
        ).encode()).hexdigest()
        path = CACHE_DIR / f"{key}.json"
        started = time.monotonic()
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            result = LLMResult(schema.model_validate(data["parsed"]), data["model"], prompt_version,
                               Usage(**data["usage"]), True, 0.0)
            self._log(result, "cache_hit", Usage(cost_usd=0.0))  # nothing spent this time
            return result

        if self._client is None:
            if not self._api_key:
                raise LLMError("OPENAI_API_KEY is empty: put your key in .env")
            from openai import OpenAI

            self._client = OpenAI(api_key=self._api_key)
        static = {"type": "input_text", "text": instructions}
        if c.prompt_cache == "explicit":
            static["prompt_cache_breakpoint"] = {"mode": "explicit"}  # end of the reusable prefix
        kwargs: dict = dict(
            model=c.model, text_format=schema, max_output_tokens=c.max_output_tokens, store=False,
            input=[
                {"role": "developer", "content": [static]},
                {"role": "user", "content": [{"type": "input_text", "text": input}]},
            ],
        )
        if c.prompt_cache in ("explicit", "off"):  # explicit mode with no breakpoint = no caching
            kwargs["prompt_cache_options"] = {"mode": "explicit"}
        if c.reasoning_effort:
            kwargs["reasoning"] = {"effort": c.reasoning_effort}
        if c.temperature is not None:
            kwargs["temperature"] = c.temperature
        from openai import BadRequestError

        try:
            response = self._client.responses.parse(**kwargs)
        except BadRequestError as e:  # some models reject temperature: retry once without it
            if "temperature" not in kwargs or "temperature" not in str(e):
                raise
            del kwargs["temperature"]
            response = self._client.responses.parse(**kwargs)

        u = response.usage
        usage = Usage(
            input_tokens=u.input_tokens, output_tokens=u.output_tokens,
            cached_input_tokens=u.input_tokens_details.cached_tokens or 0,
            cache_write_tokens=getattr(u.input_tokens_details, "cache_write_tokens", 0) or 0,
            reasoning_tokens=u.output_tokens_details.reasoning_tokens,
        )
        usage.cost_usd = self._cost(usage)
        refusal = next((part.refusal for item in response.output if item.type == "message"
                        for part in item.content if part.type == "refusal"), None)
        # response.model is the snapshot that actually ran, not the configured alias
        result = LLMResult(response.output_parsed, response.model, prompt_version, usage, False,
                           round(time.monotonic() - started, 2))
        if result.parsed is None:
            self._log(result, "no_output")
            raise LLMError(f"no structured output (status={response.status}, refusal={refusal!r})")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"parsed": result.parsed.model_dump(mode="json"), "model": result.model,
                                    "usage": usage.__dict__}), encoding="utf-8")
        self._log(result, "ok")
        return result

    def _log(self, r: LLMResult, status: str, usage: Usage | None = None) -> None:
        USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
        line = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "status": status,
                "model": r.model, "prompt_version": r.prompt_version, "seconds": r.seconds,
                **(usage or r.usage).__dict__}
        with USAGE_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
