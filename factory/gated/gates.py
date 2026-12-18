"""The verifier. A skill climbs four gates, cheapest first, and stops at the first one it fails. Plain code decides;
no LLM takes part. See ../DESIGN.md for why each gate exists and what it caught in calibration.

    0 static   no twin, under a second: guard, imports, API names, parameters, "does it measure anything at all?"
    1 dev      20 known seeds, in order on one twin, AFTER the skills that run before it on the organisers' bench
    2 confirm  20 seeds nobody has used, a new block every time
    3 final    20 more unused seeds, run once, for the reported score only

The seed ledger makes sure a confirm or final block is never used twice, in any run.
"""
import ast
import fcntl
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]               # the factory folder
ROOT = HERE                                              # holds bench/ and third_party/
sys.path.insert(0, str(ROOT / "bench"))
from eval_skill import static_check  # noqa: E402

TASKS = ["tem_autofocus", "eucentric_height", "center_c2_aperture", "find_particles", "raster_count"]   # bench order
EDMORE_PY = next(iter(sorted((Path.home() / "Library/Application Support/Microscopy Hackathon 3/runtime").glob(
    "*/venv/bin/python"))), None)
ENV = {"PYTHONPATH": str(ROOT / "bench" / ".pydeps"), "PATH": "/usr/bin:/bin", "HOME": str(Path.home())}

# What the verifier knows about each task. `params`: what the bench passes. `tol`: the check's tolerance.
# `blocked`: evidence that no skill can pass on this bench; the factory then refuses to spend money on it.
SPEC = {
    "tem_autofocus": {"params": [], "tol": 50.0},
    "eucentric_height": {"params": [], "tol": 0.5},
    "center_c2_aperture": {"params": [], "tol": 0.01, "blocked":
                           "In TEM two errors move the beam in the same way, so no image tells them apart; in STEM the "
                           "reading is 70-150 times too noisy (our measurements on the twin)."},
    "find_particles": {"params": ["size_nm", "aspect"], "tol": 0.4, "blocked":
                       "The stage readout is off by 190-670 nm and a hit needs 10-65 nm (our measurement on the twin)."},
    "raster_count": {"params": ["region_nm"], "tol": 0.15, "floor": 225},
}
DEV = [2, 1, 3, 4] + list(range(5, 21))                  # the hardest eucentric start first: fail early
CONFIRM_N, FINAL_N = 20, 20


ACCEPT, USABLE = 18, 12                                  # seeds of 20 for the two levels a skill can reach


def need(n, k):
    """Seeds of n a skill must pass for a level set as k of 20."""
    return -(-k * n // 20)


def allowed(n):
    """Misses a skill may have in n seeds before even the usable level is out of reach. A gate stops at the next miss."""
    return n - need(n, USABLE)


WARM = {"dev": 99, "confirm": 98, "final": 97}
WALL_S = 300                                             # past 300 s a skill has already lost half its score


# ------------------------------------------------------------------ seeds

class SeedLedger:
    """Hands out blocks of unused seeds from 400 to 899. One file for all runs, so no block is ever reused."""

    def __init__(self, path=HERE / "seed_ledger.json"):
        self.path = Path(path)

    def take(self, n, why):
        with open(self.path.with_suffix(".lock"), "w") as lock:          # several runs may share the ledger
            fcntl.flock(lock, fcntl.LOCK_EX)
            return self._take(n, why)

    def _take(self, n, why):
        used = json.loads(self.path.read_text()) if self.path.exists() else []
        start = max([400] + [u["last"] + 1 for u in used])
        if start + n > 900:
            raise SystemExit("no unused seeds left below 900")
        used.append({"first": start, "last": start + n - 1, "why": why, "when": time.strftime("%Y-%m-%d %H:%M")})
        self.path.write_text(json.dumps(used, indent=1))
        return list(range(start, start + n))


# ------------------------------------------------------------------ gate 0: static

def _edmore(mode, job, workdir):
    f = Path(workdir) / ("%s_job.json" % mode)
    f.write_text(json.dumps(job))
    return subprocess.run([str(EDMORE_PY), str(HERE / "gated" / "twin_run.py"), mode, str(f)], cwd=ROOT, env=ENV,
                          capture_output=True, text=True)


def static_gate(code, task, workdir):
    """Reasons the skill may not run; empty = pass."""
    bad = static_check(code)
    if bad:
        return bad
    tree = ast.parse(code)
    fn = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run"), None)
    if fn is None:
        return ["no function run(microscope, **params)"]
    if not any(isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "SKILL" for n in tree.body):
        bad.append("no SKILL dictionary")
    args = [a.arg for a in fn.args.posonlyargs + fn.args.args]
    need = [p for p in SPEC.get(task, {}).get("params", []) if p not in args + [a.arg for a in fn.args.kwonlyargs]]
    if need and not fn.args.kwarg:
        bad.append("run() does not accept the parameters %s" % need)
    attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    if not any(a.startswith("acquire_") for a in attrs) and "auto_functions" not in attrs:
        bad.append("the skill never takes an image or calls an auto-function, so its answer is a guess")
    names, owner = [], {}
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("autoscript"):
            for a in n.names:
                names.append([n.module, a.name])
                owner[a.asname or a.name] = (n.module, a.name)
    members = [[*owner[n.value.id], n.attr] for n in ast.walk(tree) if isinstance(n, ast.Attribute)
               and isinstance(n.value, ast.Name) and n.value.id in owner]
    if names:
        p = _edmore("lint", {"names": names, "members": members}, workdir)
        bad += json.loads(p.stdout) if p.returncode == 0 else ["API check failed: " + p.stderr.strip()[-200:]]
    return bad


# ------------------------------------------------------------------ gates 1-3: the twin

def before_list(task, folder, warm):
    """The skills the organisers run on the same twin before `task`, in their order."""
    return [[str((Path(folder) / (t + ".py")).resolve()), t, warm] for t in TASKS[:TASKS.index(task)]
            if (Path(folder) / (t + ".py")).exists()]


def twin_gate(skill, task, gate, seeds, folder, out, port, trace=None):
    """Run the seeds; returns (scored rows, infrastructure error or None)."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    p = _edmore("run", {"skill": str(Path(skill).resolve()), "task": task, "seeds": seeds, "port": port,
                        "before": before_list(task, folder, WARM[gate]), "max_fails": len(seeds) if gate == "final" else allowed(len(seeds)),
                        "wall": WALL_S, "trace": str(trace) if trace else None, "out": str(out.resolve())}, out.parent)
    rows = [json.loads(l) for l in out.read_text().splitlines()] if out.exists() else []
    infra = next((r["infra_error"] for r in rows if "infra_error" in r), None)
    warm = {r["warmup"]: r["ok"] for r in rows if "warmup" in r}                  # the last try of each earlier skill
    if not all(warm.values()):
        infra = infra or "an earlier skill failed its warm-up on 3 seeds (%s)" % [t for t, ok in warm.items() if not ok]
    rows = [r for r in rows if "check" in r]
    if not rows and not infra:
        infra = "no seed ran: " + p.stderr.strip()[-200:]
    return rows, infra


def miss(task, r):
    """How far the result is from passing, in units of the check's tolerance (1 = exactly at the limit)."""
    c, tol = r.get("check") or {}, SPEC[task]["tol"]
    try:
        v = {"tem_autofocus": lambda: abs(c["defocus_nm"]), "eucentric_height": lambda: abs(c["end_um"]),
             "center_c2_aperture": lambda: c["end"], "find_particles": lambda: 1 - c["f1"],
             "raster_count": lambda: c["relative_error"]}[task]()
        return min(v / tol, 999.0)
    except (KeyError, TypeError):
        return 999.0


def summarise(task, rows, planned):
    n, ok = len(rows), sum(r["ok"] for r in rows)
    t = sum(r["seconds"] for r in rows) / max(n, 1)
    s = {"ran": n, "planned": planned, "passed": ok, "mean_s": round(t, 1), "score": round(ok / max(n, 1) / (1 + t / 300), 3),
         "median_miss": round(sorted(miss(task, r) for r in rows)[n // 2], 2) if n else None,
         "silent_failures": sum(1 for r in rows if not r["ok"] and not r["error"])}
    floor = SPEC[task].get("floor")
    if floor and n:                                      # the same seeds answered with the trivial constant
        true = [r["check"]["true"] for r in rows]
        s["error"] = round(sum(min(miss(task, r) * SPEC[task]["tol"], 9.99) for r in rows) / n, 4)
        s["floor_error"] = round(sum(abs(floor - v) / v for v in true) / n, 4)
        s["distinct"] = len({r["check"].get("count") for r in rows})
    return s


def level(s):
    """"accepted": 18 of 20 and, where a constant answer exists, closer to the truth than that constant on the same seeds.
    "usable": 12 of 20, and answers that change from seed to seed, so the skill measures something. None: neither."""
    if s["ran"] < s["planned"]:
        return None
    if s["passed"] >= need(s["planned"], ACCEPT) and not weak(s):
        return "accepted"
    if s["passed"] >= need(s["planned"], USABLE) and 2 * s.get("distinct", s["ran"]) >= s["ran"]:
        return "usable"
    return None


def passed(gate, s):
    return level(s) is not None


def weak(s):
    return "floor_error" in s and s["error"] >= s["floor_error"]


def final(skill, task, folder, adir, port, seeds, log=print):
    """20 unused seeds, run once, after everything is decided. Nothing in the factory reads this result."""
    block = seeds.take(FINAL_N, "final %s" % task)
    rows, infra = twin_gate(skill, task, "final", block, folder, Path(adir) / "final.jsonl", port)
    s = summarise(task, rows, len(block))
    log("final:", "INFRA " + infra if infra else json.dumps(s))
    return s


def climb(skill, task, folder, adir, port, seeds, log=print, dev=None, upto="confirm"):
    """Run the gates in order. Returns {"gate": last gate reached, "passed", "reasons", "summary", "rows", "infra"}."""
    adir = Path(adir)
    adir.mkdir(parents=True, exist_ok=True)
    res = {"gate": "static", "passed": False, "reasons": [], "summary": {}, "rows": [], "infra": None}
    res["reasons"] = static_gate(Path(skill).read_text(), task, adir)
    if res["reasons"]:
        log("static: FAIL", "; ".join(res["reasons"])[:200])
        return res
    for gate in ("dev", "confirm"):
        block = (dev or DEV) if gate == "dev" else seeds.take(CONFIRM_N, "confirm %s %s" % (task, adir.name))
        t0 = time.time()
        rows, infra = twin_gate(skill, task, gate, block, folder, adir / (gate + ".jsonl"), port, adir / (gate + "_traces"))
        res.update(gate=gate, rows=rows, infra=infra, summary=summarise(task, rows, len(block)))
        res["passed"] = not infra and passed(gate, res["summary"])
        lv = level(res["summary"]) if res["passed"] else None   # the lower of the levels reached at dev and confirm
        res["level"] = lv if gate == "dev" or lv is None or res.get("level") == lv else "usable"
        log("%s: %s %s (%.0f s)" % (gate, "PASS" if res["passed"] else "INFRA " + infra if infra else "FAIL",
                                    json.dumps(res["summary"]), time.time() - t0))
        if not res["passed"] or gate == upto:
            return res
    return res


def rank(res):
    """Which of two attempts got further: the gate it reached, the share it passed there, then the typical miss.
    Time is left out on purpose. A skill that fails the same way in fewer seconds has not got further."""
    s = res["summary"]
    return (["static", "dev", "confirm"].index(res["gate"]), res["passed"], s.get("passed", 0) / max(s.get("planned", 1), 1),
            -(s.get("median_miss") or 999.0))
