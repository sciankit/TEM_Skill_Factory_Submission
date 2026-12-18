"""The loop, as a Pydantic Graph. One skill at a time:

    Write -> Check -> Done                      every gate passed, or the round limit or the money ran out
                   -> Write                     refused by the static gate: the reasons are the advice, no diagnosis is paid
                   -> Diagnose -> Write         failed on the twin

Repairs start from the best attempt so far. After two attempts in a row that did not get further, the next one is a fresh
draft that is told which methods failed. A seed that fails the confirm gate joins the dev seeds, and the next confirm
uses seeds nobody has used."""
from __future__ import annotations

import asyncio
import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, get_args, get_origin, get_type_hints

from pydantic_graph import BaseNode, Edge, End, GraphBuilder, GraphRunContext, StepContext

from . import gates as G
from . import roles as R
from .corpus import Corpus
from .llm import BudgetExceeded, Ledger, redact


@dataclass
class State:
    task: str
    out: Path                                            # this task's folder
    folder: Path                                         # the hand-in folder the earlier skills come from
    led: Ledger
    seeds: G.SeedLedger
    corpus: Corpus
    model: str
    effort: str
    max_rounds: int
    port: int
    attempts: list = field(default_factory=list)         # {"n", "file", "plan", "res", "kind", "lesson"}
    dev: list = field(default_factory=lambda: list(G.DEV))
    stale: int = 0                                       # attempts in a row that did not beat the best
    advice: str = ""
    tried: list = field(default_factory=list)            # repairs of the best attempt that did not help, in words
    lesson: int | None = None                            # the trial lesson the next attempt will use
    stop: str = ""
    given: Path | None = None                            # an existing skill to start from

    def log(self, *x):
        line = redact(" ".join(str(i) for i in (time.strftime("%H:%M:%S"), self.task) + x))
        print(line, flush=True)
        with open(self.out / "log.txt", "a") as f:
            f.write(line + "\n")

    def best(self):
        return max(self.attempts, key=lambda a: G.rank(a["res"])) if self.attempts else None

    async def ask(self, role, system, user, schema, max_tokens):
        """One call. A dropped connection is tried once more; an answer cut off at xhigh is tried once more at high."""
        (self.out / ("prompt_%02d_%s.md" % (self.led.n_calls + 1, role))).write_text(system + "\n\n---\n\n" + user)
        effort = self.effort
        for last in (False, True):
            try:
                return await self.led.aparse("%s:%s" % (role, self.task), self.model, system, user, schema, max_tokens, effort)
            except BudgetExceeded:
                raise
            except Exception as ex:                      # noqa: BLE001
                cut = "max_tokens" in str(ex)
                if last or (cut and effort != "xhigh"):
                    raise RuntimeError(redact(ex)) from ex
                self.log("%s call failed (%s); trying once more%s" % (role, redact(ex)[:120], " at high effort" if cut else ""))
                effort = "high" if cut else effort


@dataclass
class Begin(BaseNode[State]):
    async def run(self, ctx: GraphRunContext[State]) -> (
            Annotated[Write, Edge(label="new skill")] | Annotated[Check, Edge(label="existing skill")]):
        f = ctx.state.given
        return Check(f, "an existing skill", "given") if f else Write()


@dataclass
class Write(BaseNode[State]):
    async def run(self, ctx: GraphRunContext[State]) -> Annotated[Check, Edge(label="file")] | Annotated[Done, Edge(label="no money")]:
        s, notes = ctx.state, ctx.state.corpus.load(ctx.state.task)
        best = s.best()
        if best is None or s.stale >= 2:
            kind, s.stale, s.lesson = "draft", 0, None
            prompt = R.draft_prompt(notes, [a["plan"] for a in s.attempts])
        else:
            kind = "repair"
            res = best["res"]
            prompt = R.repair_prompt(notes, best["file"].read_text(), res["gate"], R.outcome(s.task, res), s.advice, s.tried)
        try:
            skill = await s.ask("writer", R.WRITER, prompt, R.SkillFile, 128000)
        except (BudgetExceeded, RuntimeError) as ex:
            s.stop = "writer call failed: " + redact(ex)
            return Done()
        n = len(s.attempts) + 1
        f = s.out / ("attempt%02d" % n) / (s.task + ".py")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(skill.code.rstrip() + "\n")
        s.log("attempt %d (%s, %d lines): %s" % (n, kind, len(skill.code.splitlines()), skill.plan[:200]))
        return Check(f, skill.plan, kind)


@dataclass
class Check(BaseNode[State]):
    file: Path
    plan: str
    kind: str

    async def run(self, ctx: GraphRunContext[State]) -> (
            Annotated[Diagnose, Edge(label="failed on the twin")] | Annotated[Write, Edge(label="refused before running")]
            | Annotated[Done, Edge(label="passed, or round limit")]):
        s = ctx.state
        for _ in range(2):                               # a crashed twin gets one more try, then the run stops
            res = await asyncio.to_thread(G.climb, self.file, s.task, s.folder, self.file.parent, s.port, s.seeds, s.log, s.dev)
            if not res["infra"]:
                break
        before = s.best()
        s.attempts.append({"n": len(s.attempts) + 1, "file": self.file, "plan": self.plan, "res": res, "kind": self.kind})
        (self.file.parent / "result.json").write_text(json.dumps(dict(res, plan=self.plan, kind=self.kind), indent=1, default=str))
        if res["infra"]:
            s.stop = "the twin failed twice: " + res["infra"]
            return Done()
        better = before is None or G.rank(res) > G.rank(before["res"])
        if s.lesson:                                     # the lesson earns its place only if this repair got further
            s.corpus.settle(s.lesson, better)
            s.log("lesson %d %s" % (s.lesson, "kept" if better else "dropped"))
            s.lesson = None
        s.stale = 0 if better else s.stale + 1
        s.tried = [] if better else s.tried + ["%s\nResult in the %s test:\n%s" % (self.plan, res["gate"], R.outcome(s.task, res))]
        if res["passed"]:
            s.stop = "passed every gate"
            return Done()
        if res["gate"] == "confirm":
            s.dev = [r["seed"] for r in res["rows"] if not r["ok"]][:2] + [d for d in s.dev if d in G.DEV]
        if len(s.attempts) >= s.max_rounds:
            s.stop = "round limit"
            return Done()
        if res["gate"] == "static":
            if better:
                s.advice = "The checker refused the file before it ran:\n- " + "\n- ".join(res["reasons"])
            return Write()
        return Diagnose()


@dataclass
class Diagnose(BaseNode[State]):
    """Looks at the best attempt, because that is the one the next repair starts from."""

    async def run(self, ctx: GraphRunContext[State]) -> Annotated[Write, Edge(label="screened advice")] | Annotated[Done, Edge(label="no money")]:
        s, b = ctx.state, ctx.state.best()
        if s.stale >= 2 or b["res"]["gate"] == "static" or "diagnosis" in b:
            return Write()                               # a fresh draft follows, or the advice is already there
        notes, code, res = s.corpus.load(s.task), b["file"].read_text(), b["res"]
        try:
            d = await s.ask("diagnoser", R.DIAGNOSER, R.diagnose_prompt(s.task, notes, code, res["rows"], b["file"].parent, res["gate"]),
                            R.Diagnosis, 32000)
        except (BudgetExceeded, RuntimeError) as ex:
            s.stop = "diagnoser call failed: " + redact(ex)
            return Done()
        b["diagnosis"] = d.model_dump()
        (b["file"].parent / "diagnosis.json").write_text(d.model_dump_json(indent=1))
        s.advice = R.advice(d, notes, code, res["rows"], b["file"].parent, res["gate"], s.task)
        s.log("diagnosis (%s): %s" % (d.label, s.advice[:300].replace("\n", " ")))
        s.lesson, why = s.corpus.propose(d.lesson, s.task)
        if s.lesson:                                     # on trial: only the next repair sees it
            s.advice += "\nGeneral lesson: " + " ".join(d.lesson.split())
        s.log("lesson %s: %s" % (s.lesson or "refused", why))
        return Write()


@dataclass
class Done(BaseNode[State, None, dict]):
    async def run(self, ctx: GraphRunContext[State]) -> End[dict]:
        s, b = ctx.state, ctx.state.best()
        if s.lesson:                                     # proposed but never tested
            s.corpus.settle(s.lesson, False)
        ok = bool(b and b["res"]["passed"])
        if b:                                            # a skill that failed is never called by the hand-in name
            shutil.copy(b["file"], s.out / ("%s.py" % s.task if ok else "%s__not_accepted.py" % s.task))
        r = {"task": s.task, "accepted": ok, "level": b and b["res"].get("level"), "why": s.stop, "attempts": len(s.attempts), "usd": round(s.led.spent, 2),
             "best_attempt": b and b["n"], "gate": b and b["res"]["gate"], "summary": b and b["res"]["summary"]}
        (s.out / "result.json").write_text(json.dumps(r, indent=1))
        s.log(json.dumps(r))
        return End(r)


NODES = [Begin, Write, Check, Diagnose, Done]
_g = GraphBuilder(name="gated_factory", state_type=State, input_type=type(None), output_type=dict)


@_g.step
async def start(ctx: StepContext[State, None, None]) -> Begin:
    return Begin()


_g.add(*[_g.node(n) for n in NODES], _g.edge_from(_g.start_node).to(start))
graph = _g.build()


def diagram():
    """Mermaid text of the loop, read from the return types of the nodes."""
    out = ["stateDiagram-v2", "  [*] --> Begin"]
    for n in NODES:
        ret = get_type_hints(n.run, include_extras=True)["return"]
        for t in get_args(ret) if get_origin(ret) is not End else [ret]:
            target, *meta = get_args(t) if get_origin(t) is Annotated else (t,)
            out.append("  %s --> %s%s" % (n.__name__, "[*]" if get_origin(target) is End else target.__name__,
                                          ": " + meta[0].label if meta else ""))
    return "\n".join(out)


def build(task, code=None, **kw):
    """Make one skill. `code`: an existing skill file to start from instead of a first draft."""
    s = State(task=task, **kw)
    s.out.mkdir(parents=True, exist_ok=True)
    if code:
        s.given = s.out / "attempt01" / (task + ".py")
        s.given.parent.mkdir(exist_ok=True)
        shutil.copy(code, s.given)
    return asyncio.run(graph.run(state=s))
