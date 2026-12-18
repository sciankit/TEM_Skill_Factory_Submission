"""The two LLM roles. The writer never sees a hidden value; the diagnoser does, and its advice is screened.

    writer     corpus + (symptoms, advice)                 -> SkillFile
    diagnoser  corpus + code + hidden results and traces   -> Diagnosis"""
import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .corpus import numbers
from .gates import SPEC, miss, weak


class SkillFile(BaseModel):
    plan: str = Field(description="What is measured, how, and the precision expected against the tolerance. 5 sentences at most.")
    code: str = Field(description="The complete Python file.")


class Diagnosis(BaseModel):
    label: Literal["code_error", "dark_or_invalid_frame", "wrong_method", "precision", "left_bad_state", "too_slow", "other"]
    evidence: str = Field(description="The trace lines and hidden values that show the cause. Kept for people; the writer never sees it.")
    root_cause: str = Field(description="Why it failed, in terms of what the skill can observe. 3 sentences at most.")
    fix: str = Field(description="The one change that removes the cause. 3 sentences at most.")
    lesson: str = Field(description="One general sentence that would help with a different task on a microscope, or an empty "
                                    "string. No task name, code, or value.")


WRITER = """You write microscope skills for a transmission electron microscope: short Python files that run without you.
Your skill is tested on seeds in order, on a microscope that earlier skills have already used, then on new seeds you will
never see. Choose one method whose precision you have estimated against the tolerance. Check every measurement before
acting on it. Use only the calls in the notes; if a fact is not in the notes, measure it at run time.
Plan briefly and then write the file. Every version is run on the microscope and you are told what went wrong, so a
short, clear first version is worth more than a long analysis."""

DIAGNOSER = """You find out why a microscope skill failed. You see its code, its calls and the hidden state of the microscope,
which the writer and the skill never see. Find the first call where things went wrong, not the last symptom.
Write `root_cause` and `fix` so that the skill could discover the same thing from its own images and readings. Never
hand over a hidden value, a correction factor, a search range or a direction taken from one; numbers in those two fields
that the skill could not have observed are removed before the writer reads them. If the method itself cannot
reach the tolerance, say so and name a different kind of measurement."""


# ------------------------------------------------------------------ what the writer is told about a result

def symptoms(task, rows):
    """The outcome of each seed in words. Returned values and errors come from the skill itself, so they are not hidden."""
    out = []
    for i, r in enumerate(rows, 1):
        m = miss(task, r)
        if r["ok"]:
            line = "passed"
        elif r["error"]:
            line = "raised: " + str(r["error"])[-300:]
        else:
            line = "returned normally, but the result is %s the tolerance" % (
                "just outside" if m < 2 else "clearly outside" if m < 10 else "far outside")
            c, before = r.get("check") or {}, r.get("start_truth") or {}
            start = {"tem_autofocus": before.get("defocus_nm"), "eucentric_height": c.get("start_um"),
                     "center_c2_aperture": c.get("start")}.get(task)
            end = {"tem_autofocus": c.get("defocus_nm"), "eucentric_height": c.get("end_um"),
                   "center_c2_aperture": c.get("end")}.get(task)
            if start is not None and end is not None and abs(end) > abs(start):
                line += ", and worse than where it began"
            if task == "raster_count" and "count" in c and "true" in c:
                line += ", too " + ("many" if (c["count"] or 0) > c["true"] else "few")
        returned = json.dumps(r.get("returned") or {}, default=str)[:200]
        out.append("- run %d: %s (%.0f s, %d frames, returned %s)" % (i, line, r["seconds"], r["frames"], returned))
    return "\n".join(out)


def outcome(task, res):
    if not res["rows"]:
        return "- refused before running: " + "; ".join(res["reasons"])
    s = res["summary"]
    note = "\n- testing stopped here: too many failures" if s.get("ran", 0) < s.get("planned", 0) else ""
    if weak(s):
        note += "\n- passing is not enough here: the average error over the runs is still too large, so measure more accurately"
    return symptoms(task, res["rows"]) + note


NUMBER = r"(?<![\w.])\d{1,3}(?:,\d{3})+(?![\w.])|(?<![\w.])\d+\.?\d*(?:e[-+]?\d+)?"


def near(n, values, tol):
    """Is n one of the values, in any metric unit (m, mm, um, nm)?"""
    return any(v and abs(n * 10.0 ** e / v - 1) < tol for v in values for e in (-9, -6, -3, 0, 3, 6, 9))


def screen(text, allowed, hidden=()):
    """Remove every number the skill could not have seen (not in its code, its own readings or the corpus), and every
    number that equals a hidden value. Whole numbers up to 10 stay."""
    def keep(n):
        return n <= 10 and n == int(n) or (near(n, allowed, 0.002) and not near(n, hidden, 0.005))
    return re.sub(NUMBER, lambda m: m.group(0) if keep(numbers(m.group(0))[0]) else "[value withheld]", text, flags=re.I)


# ------------------------------------------------------------------ prompts

def draft_prompt(corpus, failed=()):
    text = corpus + "\n\nWrite the skill."
    if failed:
        text += ("\n\nThese methods were tried and did not get through testing. Use a different kind of measurement:\n"
                 + "\n".join("- " + f for f in failed))
    return text


def repair_prompt(corpus, code, gate, result, advice, tried=()):
    text = "%s\n\nThe skill so far:\n```python\n%s```\n\nWhat happened in the %s test:\n%s\n\n%s" % (corpus, code, gate, result, advice)
    if tried:
        text += "\n\nRepairs of this file that did not help, so do something else:\n\n" + "\n\n".join(tried)
    return text + "\n\nReturn the whole corrected file. Remove the cause; do not add retries or fallbacks around it."


def diagnose_prompt(task, corpus, code, rows, adir, gate):
    bad = [r for r in rows if not r["ok"]][:2] or sorted(rows, key=lambda r: -miss(task, r))[:2]
    traces = "\n\n".join("Seed %s:\n%s" % (r["seed"], trace_text(adir, gate, task, r["seed"])[0]) for r in bad)
    table = "\n".join(json.dumps({k: r.get(k) for k in ("seed", "ok", "seconds", "error", "params", "start_truth", "check",
                                                        "returned", "truth_hint") if r.get(k) is not None}) for r in rows)
    blocked = SPEC[task].get("blocked")
    return ("%s\n\nThe skill:\n```python\n%s```\n\nHidden results, seeds in the order they ran:\n%s\n\nCalls of two failed "
            "or worst seeds, with the hidden state after each:\n%s%s" % (
                corpus, code, table, traces, "\n\nKnown about this bench: " + blocked if blocked else ""))


def trace_text(adir, gate, task, seed, limit=120):
    """(trace with hidden state for the diagnoser, the same calls without it) for one seed."""
    f = Path(adir) / (gate + "_traces") / ("%s_seed%s.jsonl" % (task, seed))
    if not f.exists():
        return "(no trace)", ""
    ev = [json.loads(l) for l in f.read_text().splitlines()]
    full = ["%6.1f s  %s %s%s" % (e["t"], e.get("call", ""), e.get("detail", ""), "  hidden " + json.dumps(
        {k: round(v, 4) if isinstance(v, float) else v for k, v in e["truth"].items()}) if e.get("truth") else "") for e in ev]
    if len(full) > limit:
        full = full[:limit // 2] + ["  ... %d calls left out ..." % (len(full) - limit)] + full[-limit // 2:]
    return "\n".join(full), "\n".join(str(e.get("detail", "")) for e in ev)


def advice(d, corpus, code, rows, adir, gate, task):
    """The screened part of a diagnosis: what the writer reads."""
    visible = [corpus, code] + [trace_text(adir, gate, task, r["seed"])[1] for r in rows]
    own = [json.dumps([r.get("params"), r.get("returned"), r.get("error")], default=str) for r in rows]
    secret = [json.dumps([r.get("start_truth"), r.get("check"), r.get("truth_hint")], default=str) for r in rows]
    allowed = [n for t in visible + own for n in numbers(t)]
    told = {n for t in [corpus, code] + own for n in numbers(t)}
    hidden = [n for t in secret for n in numbers(t) if n not in told]
    return "Why it failed: %s\nWhat to change: %s" % tuple(screen(t, allowed, hidden) for t in (d.root_cause, d.fix))
