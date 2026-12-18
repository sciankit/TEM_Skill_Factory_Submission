"""Offline tests of the gated factory: no LLM call, no twin.   python factory/tests/test_factory.py

They check the two promises the old factory broke: the writer is never shown an answer (looking at the WHOLE prompt, not
only the corpus), and a bad skill is stopped by the cheapest gate that can see it."""
import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from gated import corpus as C, gates as G, loop as L, roles as R  # noqa: E402
from gated.llm import BudgetExceeded  # noqa: E402

GOOD = '''import numpy as np
from autoscript_tem_microscope_client.enumerations import CameraType
SKILL = {"name": "x"}
def run(microscope, **params):
    img = microscope.acquisition.acquire_camera_image(CameraType.BM_CETA, 512, 0.2)
    return {"version": %d}
'''
SECRET = {"eucentricZ_um": -47.3913, "defocus_nm": 1718.2818}     # sentinel hidden values
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else "   " + str(detail)[:400]))


# ------------------------------------------------------------------ a scripted LLM and a scripted twin

class FakeLed:
    def __init__(self, lessons=(), refuse_at=None):
        self.n_calls, self.spent, self.cap, self.calls, self.prompts = 0, 0.0, 99.0, [], []
        self.lessons, self.refuse_at = list(lessons), refuse_at

    async def aparse(self, role, model, system, user, schema, max_tokens, effort):
        if self.refuse_at == self.n_calls + 1:
            raise BudgetExceeded("scripted cap")
        self.efforts = getattr(self, "efforts", []) + [effort]
        if getattr(self, "cut", 0) and effort == "xhigh":
            self.cut -= 1
            raise RuntimeError("writer: output hit max_tokens=128000")
        self.n_calls += 1
        self.calls.append(role.split(":")[0])
        self.prompts.append((role.split(":")[0], system + user))
        if schema is R.SkillFile:
            return R.SkillFile(plan="method %d" % self.calls.count("writer"), code=GOOD % self.calls.count("writer"))
        return R.Diagnosis(label="wrong_method", evidence="hidden height was -47.3913 um",
                           root_cause="The height was wrong by 47.39 um (47391.3 nm) and focus by 1718 nm after 512 px frames.",
                           fix="Scan 47.4 um lower, or multiply by 0.8412.", lesson=self.lessons.pop(0) if self.lessons else "")


def scripted(task, script):
    """script[n] = (gate reached, passed, number of failed seeds) of attempt n."""
    seen = []

    def climb(skill, t, folder, adir, port, seeds, log, dev):
        n = int(Path(adir).name[-2:])
        gate, ok, fails = script[min(n, max(script))]
        seen.append(list(dev))
        planned = {"static": 0, "dev": len(dev), "confirm": 20}[gate]
        block = dev if gate == "dev" else list(range(900 + 20 * n, 920 + 20 * n))
        rows = [{"task": t, "seed": s, "ok": i >= fails, "seconds": 30.0, "frames": 9, "error": None, "params": {},
                 "start_truth": SECRET, "check": {"start_um": -47.3913, "end_um": 0.1 if i >= fails else -51.0077},
                 "returned": {"z": 1.25e-6}} for i, s in enumerate(block[:planned])]
        Path(adir).mkdir(parents=True, exist_ok=True)
        return {"gate": gate, "passed": ok, "reasons": ["FocusMethod has no member DEFOCUS"] if gate == "static" else [],
                "summary": G.summarise(t, rows, planned) if rows else {}, "rows": rows, "infra": None}
    return climb, seen


def play(script, lessons=(), rounds=4, refuse_at=None, code=None, task="eucentric_height"):
    tmp = Path(tempfile.mkdtemp())
    shutil.copytree(HERE / "corpus", tmp / "corpus")
    (tmp / "corpus" / "lessons.jsonl").unlink(missing_ok=True)
    led, corp = FakeLed(lessons, refuse_at), C.Corpus(tmp / "corpus")
    real, (fake, seen) = G.climb, scripted(task, script)
    G.climb = fake
    try:
        r = L.build(task, code=code, out=tmp / "run", folder=tmp, led=led, seeds=None, corpus=corp, model="m", effort="high",
                    max_rounds=rounds, port=1)
    finally:
        G.climb = real
    return r, led, corp, seen, tmp


# ------------------------------------------------------------------ 1. no answer reaches the writer

check("corpus lint is clean", not C.Corpus().lint(), C.Corpus().lint())
check("the lint finds a leaked answer in a page", bool(C.leaks("Seeds 1-3 start 45.2, -18.4 and 31.6 um off.", "x", [45.2])))
check("lint finds a hidden value but not a magnification that looks like one",
      C.leaks("It was 190.3 nm off.", "x", [190.3]) and not C.leaks("Work at 190.3 kx.", "x", [190.3]))
r, led, corp, seen, tmp = play({1: ("dev", False, 2), 2: ("dev", False, 1), 3: ("confirm", False, 2), 4: ("confirm", True, 0)})
writer = "\n".join(p for role, p in led.prompts if role == "writer")
hidden = [47.3913, 51.0077, 1718.2818, 225]
bad = sorted({n for n in C.numbers(writer) for h in hidden if R.near(n, [h], 0.005)})
check("whole writer prompt holds no hidden value", not bad, bad)
check("a factor made up by the diagnoser is withheld too", "0.8412" not in writer and "[value withheld]" in writer)
check("observable numbers stay in the advice", "512 px" in writer)
check("the writer is told the outcome in words", "far outside the tolerance, and worse than where it began" in writer)
check("diagnoser does see the hidden state", any("-47.3913" in p for role, p in led.prompts if role == "diagnoser"))
rc = R.symptoms("raster_count", [{"ok": False, "error": None, "seconds": 1, "frames": 1, "returned": {"count": 648},
                                  "check": {"true": 223, "count": 648, "relative_error": 1.9}}])
check("raster symptom says too many, not how many there are", "too many" in rc and "223" not in rc, rc)
check("no page of the factory names the floor for the writer", "225" not in C.Corpus().load("raster_count") + R.WRITER)

# ------------------------------------------------------------------ 2. the loop

check("order of calls", led.calls == ["writer", "diagnoser", "writer", "diagnoser", "writer", "diagnoser", "writer"], led.calls)
check("accepted skill is saved under its name", r["accepted"] and (tmp / "run" / "eucentric_height.py").exists(), r)
check("failed confirm seeds join the dev seeds", seen[3][:2] == [960, 961] and seen[3][2:] == G.DEV, seen)
r, led, *_ = play({1: ("static", False, 0), 2: ("confirm", True, 0)})
check("a static refusal goes straight back to the writer, with the reason", led.calls == ["writer", "writer"]
      and "no member DEFOCUS" in led.prompts[1][1], led.calls)
r, led, *_ = play({1: ("dev", False, 1), 2: ("dev", False, 2), 3: ("confirm", True, 0)})
check("after a repair that did worse, the next prompt says what was tried", led.calls == ["writer", "diagnoser", "writer", "writer"]
      and "did not help" in led.prompts[3][1] and "method 2" in led.prompts[3][1] and led.prompts[2][1] != led.prompts[3][1], led.calls)
r, led, *_, tmp = play({1: ("dev", False, 1), 2: ("dev", False, 2), 3: ("dev", False, 2), 4: ("dev", False, 2)}, rounds=4)
check("two repairs without progress lead to a fresh draft that names the failed methods",
      "method 1" in led.prompts[-1][1] and "different kind of measurement" in led.prompts[-1][1], led.calls)
check("a failed skill never gets the hand-in name", not r["accepted"] and not (tmp / "run" / "eucentric_height.py").exists()
      and (tmp / "run" / "eucentric_height__not_accepted.py").exists())
r, led, corp, *_ = play({1: ("dev", False, 2), 2: ("dev", False, 2), 3: ("confirm", True, 0)}, lessons=["Check the frame is lit before you measure."])
same = dict(gate="dev", passed=False, summary={"passed": 0, "planned": 20, "median_miss": 6.7})
check("failing the same way in less time is not progress", G.rank(dict(same, summary=dict(same["summary"], mean_s=1.5)))
      == G.rank(dict(same, summary=dict(same["summary"], mean_s=2.7))))
check("a lesson is dropped when the repair fails just as before", [l["status"] for l in corp.lessons()] == ["dropped"]
      and led.calls == ["writer", "diagnoser", "writer", "writer"], (corp.lessons(), led.calls))
r, led, *_ = play({1: ("dev", False, 1)}, refuse_at=3)
check("the money cap ends the run and keeps the best attempt", r["why"].startswith("writer call failed") and r["best_attempt"] == 1, r)
r, led, *_ = play({1: ("dev", False, 2), 2: ("confirm", True, 0)}, code=HERE.parent / "skills/handin/eucentric_height.py")
check("an existing skill can be repaired instead of drafted", led.calls == ["diagnoser", "writer"] and r["accepted"], led.calls)

real_play = play


def cut_play(script):
    """The first xhigh answer is cut off at the output limit."""
    tmp = Path(tempfile.mkdtemp())
    shutil.copytree(HERE / "corpus", tmp / "corpus")
    led = FakeLed()
    led.cut = 1
    old, (fake, _) = G.climb, scripted("tem_autofocus", script)
    G.climb = fake
    try:
        r = L.build("tem_autofocus", out=tmp / "run", folder=tmp, led=led, seeds=None, corpus=C.Corpus(tmp / "corpus"),
                    model="m", effort="xhigh", max_rounds=2, port=1)
    finally:
        G.climb = old
    return r, led


r, led = cut_play({1: ("confirm", True, 0)})
check("an answer cut off at xhigh is tried once more at high, and the skill is still made", r["accepted"]
      and led.efforts == ["xhigh", "high"], led.efforts)

# ------------------------------------------------------------------ 3. lessons are earned

GEN = "Confirm that a frame is lit before comparing its contrast with another frame."
r, led, corp, *_ = play({1: ("dev", False, 2), 2: ("confirm", True, 0)}, [GEN])
check("a lesson that helped is kept and loaded", corp.lessons("kept") and GEN in corp.load("find_particles"))
r, led, corp, *_ = play({1: ("dev", False, 1), 2: ("dev", False, 2)}, [GEN], rounds=2)
check("a lesson that did not help is dropped and not loaded", not corp.lessons("kept") and GEN not in corp.load("raster_count"),
      corp.lessons())
for what, text in {"a hidden value": "Answer near 225 when unsure.", "a task": "For raster_count use a wide blur.",
                   "seeds": "On seed 3 the beam is off.", "code": "Call m.optics.intensity first.", "the truth": "Compare with the true height."}.items():
    check("a lesson that mentions %s is refused" % what, corp.propose(text, "x")[0] is None)

# ------------------------------------------------------------------ 4. gate 0

tmp = Path(tempfile.mkdtemp())
bad = {"measures nothing": "SKILL = {}\ndef run(microscope, **p):\n    return {'count': 225}\n",
       "no run()": "SKILL = {}\n", "banned import": "import skimage\n" + GOOD % 1,
       "enum member that does not exist": (GOOD % 1).replace("CameraType.BM_CETA", "CameraType.BM_CETA2"),
       "reads the hidden state": (GOOD % 1).replace("img =", "x = microscope.service\n    img =")}
for what, code in bad.items():
    check("static gate refuses: " + what, bool(G.static_gate(code, "raster_count", tmp)))
check("static gate passes a sound file", G.static_gate(GOOD % 1, "raster_count", tmp) == [], G.static_gate(GOOD % 1, "raster_count", tmp))
for f in (HERE.parent / "skills" / "handin").glob("*.py"):
    check("static gate passes the hand-in " + f.stem, G.static_gate(f.read_text(), f.stem, tmp) == [])

# ------------------------------------------------------------------ 5. verdicts and seeds

S = {"ran": 20, "planned": 20, "passed": 18}
check("18 of 20 is accepted, 12 usable, 11 nothing", G.level(S) == "accepted" and G.level(dict(S, passed=17)) == "usable"
      and G.level(dict(S, passed=12)) == "usable" and G.level(dict(S, passed=11)) is None
      and all(G.passed(g, dict(S, passed=12)) and not G.passed(g, dict(S, passed=11)) for g in ("dev", "confirm")))
check("a gate stops at the ninth miss in twenty", G.allowed(20) == 8, G.allowed(20))
W = dict(S, passed=20, error=0.07, floor_error=0.06, distinct=18)
check("a count no better than the constant is only usable", G.level(W) == "usable")
check("a count that barely changes from seed to seed is nothing", G.level(dict(W, distinct=3)) is None)
ROW = {"ok": True, "error": None, "seconds": 1, "frames": 1, "returned": {}, "check": {}}
check("and the writer is told why", "average error" in R.outcome("raster_count", {"rows": [ROW], "summary": W}))
led = G.SeedLedger(tmp / "ledger.json")
a, b = led.take(10, "a"), led.take(20, "b")
check("seed blocks never overlap and stay in 400-899", not set(a) & set(b) and min(a) >= 400 and max(b) < 900)

print("\n%d of %d passed" % (sum(results), len(results)))
sys.exit(not all(results))
