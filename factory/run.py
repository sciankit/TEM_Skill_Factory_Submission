"""The gated skill factory.

  free:  run.py lint                                        is the corpus free of leaks?
         run.py check FILE --task T [--final]               put any skill through the gates
         run.py diagram                                     the loop, drawn from the code
  paid:  run.py build T [T ...] --cap DOLLARS [--model opus|fable] [--effort high] [--max-rounds 4]
"""
import argparse
import json
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from gated import gates as G  # noqa: E402
from gated.corpus import Corpus  # noqa: E402

HANDIN = HERE.parent / "skills" / "handin"            # skills that run before a new one, as on the organisers' bench


def known_answers():
    """Hidden values of the development seeds, from any run so far: none of them may appear in the corpus."""
    from gated.corpus import numbers
    seen = set()
    for f in HERE.rglob("*dev*.jsonl"):
        for l in f.read_text().splitlines():
            r = json.loads(l)
            own = set(numbers(json.dumps([r.get("params"), r.get("returned")])))
            c = {k: v for k, v in (r.get("check") or {}).items() if k.startswith(("true", "start"))}   # not a past skill's error
            seen |= {round(n, 6) for n in numbers(json.dumps([r.get("start_truth"), c])) if n not in own}
    return seen


def lint():
    bad = Corpus().lint(known_answers())
    print("\n".join(bad) or "corpus: no leaks found (%d hidden values checked)" % len(known_answers()))
    return bad


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("lint")
    sub.add_parser("diagram")
    c = sub.add_parser("check")
    c.add_argument("file")
    c.add_argument("--task", required=True, choices=G.TASKS)
    c.add_argument("--final", action="store_true", help="after a pass, also run the 20 reporting seeds")
    b = sub.add_parser("build")
    b.add_argument("tasks", nargs="+", choices=G.TASKS)
    b.add_argument("--cap", type=float, required=True, help="dollars this run may spend, all tasks together")
    b.add_argument("--model", choices=["opus", "fable"], default="opus")
    b.add_argument("--effort", default="high", choices=["medium", "high", "xhigh"])
    b.add_argument("--max-rounds", type=int, default=4)
    b.add_argument("--start-from", help="repair this skill instead of drafting (one task only)")
    b.add_argument("--force", action="store_true", help="also try a task the bench makes impossible")
    for p in (c, b):
        p.add_argument("--folder", default=str(HANDIN), help="skills that run before this one, as on the organisers' bench")
        p.add_argument("--port", type=int, default=44000)
        p.add_argument("--out", default=str(HERE / "runs" / time.strftime("%m%d_%H%M")))
    a = ap.parse_args()

    if a.cmd == "lint":
        sys.exit(bool(lint()))
    if a.cmd == "diagram":
        from gated.loop import diagram
        print(diagram())
        sys.exit()
    out, seeds = Path(a.out), G.SeedLedger()
    if a.cmd == "check":
        res = G.climb(a.file, a.task, a.folder, out, a.port, seeds)
        if res["passed"] and a.final:
            G.final(a.file, a.task, a.folder, out, a.port, seeds)
        sys.exit(not res["passed"])

    from gated.llm import FABLE, OPUS, Ledger
    from gated.loop import build
    for t in a.tasks:
        if "blocked" in G.SPEC[t] and not a.force:
            sys.exit("%s cannot pass on this bench, so no money is spent on it. %s Use --force to try anyway."
                     % (t, G.SPEC[t]["blocked"]))
    if a.start_from and len(a.tasks) > 1:
        sys.exit("--start-from works with one task")
    if lint():
        sys.exit("the corpus leaks; fix it before paying for a run")
    folder = out / "folder"                              # a task built later in this run starts after the newly accepted skills
    folder.mkdir(parents=True, exist_ok=True)
    for f in Path(a.folder).glob("*.py"):
        shutil.copy(f, folder)
    led = Ledger(out / "calls.jsonl", a.cap)
    for t in sorted(a.tasks, key=G.TASKS.index):
        r = build(t, code=a.start_from, out=out / t, folder=folder, led=led, seeds=seeds, corpus=Corpus(),
                  model=FABLE if a.model == "fable" else OPUS, effort=a.effort, max_rounds=a.max_rounds, port=a.port)
        if r["accepted"]:
            G.final(out / t / (t + ".py"), t, folder, out / t, a.port, seeds)      # 20 more unused seeds, for the report
            shutil.copy(out / t / (t + ".py"), folder)
    print("spent $%.2f of $%.2f" % (led.spent, led.cap))
