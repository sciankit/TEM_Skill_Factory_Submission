"""Claude calls through Pydantic AI, with a hard dollar cap and a per-call cost log. The API key comes from the
environment or .env; it is never printed or logged.

Each role is a Pydantic AI `Agent` whose output type is the role's Pydantic schema (structured output, sent as the
API's JSON-schema output format). Calls stream, so long skill files never hit the HTTP timeout. A call that could
push the total past the cap is refused before it is sent; every answered call is priced and logged, failed or not."""
import asyncio
import json
import os
import re
import time
from pathlib import Path

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

import anthropic  # noqa: E402
from pydantic_ai import Agent, NativeOutput, capture_run_messages  # noqa: E402
from pydantic_ai.models.anthropic import AnthropicModel, AnthropicModelSettings  # noqa: E402
from pydantic_ai.providers.anthropic import AnthropicProvider  # noqa: E402
from pydantic_ai.usage import RunUsage  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]   # the factory folder; an optional .env here holds the key
OPUS, FABLE = "claude-opus-5-5", "claude-fable-5-2"
# $ per million tokens: input, output, cache write, cache read (first-party API, Dec 2026)
PRICE = {OPUS: (4.00, 20.00, 5.00, 0.20), FABLE: (8.00, 40.00, 10.00, 0.20)}


class BudgetExceeded(RuntimeError):
    pass


def _load_dotenv():
    env = ROOT / ".env"
    if "ANTHROPIC_API_KEY" in os.environ or not env.exists():
        return
    for line in env.read_text().splitlines():
        k, sep, v = line.strip().partition("=")
        if sep and k.strip() == "ANTHROPIC_API_KEY":
            os.environ["ANTHROPIC_API_KEY"] = v.strip().strip("'\"")


def redact(text):
    return re.sub(r"sk-ant[A-Za-z0-9_\-]*", "[REDACTED]", str(text))


class Ledger:
    """Every call is priced from its usage and appended to calls.jsonl. A call that could push the total past the
    cap is refused before it is sent."""

    def __init__(self, path, cap_usd, client_factory=None):
        self.path, self.cap = Path(path), cap_usd
        self.spent, self.n_calls = 0.0, 0
        if self.path.exists():                          # resume: count what earlier calls of this run spent
            self.spent = sum(json.loads(l)["usd"] for l in self.path.read_text().splitlines() if l.strip())
        _load_dotenv()
        # a silent connection is dropped after 5 min without data and retried, instead of hanging the run;
        # one client per call, because each graph run has its own event loop (tests pass a mock transport here)
        self.client_factory = client_factory or (lambda: anthropic.AsyncAnthropic(
            timeout=anthropic.Timeout(300.0, connect=15.0), max_retries=3))

    def _cost(self, model, d):
        p_in, p_out, p_cw, p_cr = PRICE[model]
        return (d["in"] * p_in + d["out"] * p_out + d["cache_write"] * p_cw + d["cache_read"] * p_cr) / 1e6

    async def aparse(self, role, model, system, user, schema, max_tokens, effort):
        """One structured call: an Agent with `schema` as its output type, the role's system prompt as instructions."""
        p_in, p_out = PRICE[model][:2]
        worst = (len(system) + len(user)) / 3 * p_in / 1e6 + max_tokens * p_out / 1e6
        if self.spent + worst > self.cap:
            raise BudgetExceeded("%s call refused: $%.2f spent, worst case $%.2f, cap $%.2f"
                                 % (role, self.spent, worst, self.cap))
        settings = AnthropicModelSettings(max_tokens=max_tokens, anthropic_effort=effort)
        settings.update(extra_headers={"anthropic-beta": "server-side-fallback-2026-07-01"},   # if a classifier declines
                        extra_body={"fallbacks": "default"})
        client = self.client_factory()
        agent = Agent(AnthropicModel(model, provider=AnthropicProvider(anthropic_client=client)),
                      output_type=NativeOutput(schema), retries=0, name=role.split(":")[0])
        usage, out, err, t0 = RunUsage(), None, None, time.time()
        with capture_run_messages() as msgs:
            try:                                        # a stream handler makes Pydantic AI stream the request
                out = (await agent.run(user, instructions=system, model_settings=settings, usage=usage,
                                       event_stream_handler=_drain)).output
            except Exception as ex:                     # noqa: BLE001  priced below, then raised again
                err = ex
            finally:
                await client.close()
        answers = [m for m in msgs if m.kind == "response"]
        if not answers:                                 # no answer arrived (network, auth): nothing to pay for
            raise err
        self.n_calls += 1
        d = {k: int(usage.details.get(k2) or 0) for k, k2 in (("in", "input_tokens"), ("out", "output_tokens"),
             ("cache_write", "cache_creation_input_tokens"), ("cache_read", "cache_read_input_tokens"))}
        usd = self._cost(model, d)                     # logged before any failure check: a failed call is paid too
        self.spent += usd
        stop = (answers[-1].provider_details or {}).get("finish_reason")
        with open(self.path, "a") as f:
            f.write(json.dumps({"t": time.strftime("%H:%M:%S"), "role": role, "model": model, "effort": effort,
                                "in": d["in"], "out": d["out"], "cache_read": d["cache_read"], "usd": round(usd, 4),
                                "total_usd": round(self.spent, 4), "s": round(time.time() - t0, 1),
                                "stop": stop}) + "\n")
        if stop == "refusal":
            raise RuntimeError("%s: request declined (%s)" % (role, answers[-1].provider_details))
        if stop == "max_tokens":
            raise RuntimeError("%s: output hit max_tokens=%d" % (role, max_tokens))
        if err is not None:
            raise err
        return out


async def _drain(ctx, events):
    async for _ in events:
        pass
