"""Evaluate one rotation-centre skill (a step.py) on fresh twin columns, scored against the twin's hidden truth.

Every episode: fresh twin, licence-less Talos, seed, `poor` misalignment. EDMORE's beam and eucentric-height
steps run first (the same prerequisites as the baseline). Then the skill's run(microscope) replaces EDMORE's
rotation-centre step. The truth is read before and after, never during the skill: the skill gets a proxy
of the microscope without `service`, so it cannot reach the configuration.

Run with EDMORE's Python:
    "$EDMORE_PY" bench/eval_skill.py skills/factory/rotation-centre/v000/step.py --seeds 0-7 --out /tmp/x.jsonl
"""
import argparse
import importlib.util
import json
import signal
import subprocess
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_baseline import SETTINGS, TRUTH_KEYS, TWIN, _wait_port, seeds_arg  # noqa: E402

CONDITION = dict(level="poor", licence="real_talos", prereq="beam,z")
FORBIDDEN = ("twin.", "get_value", "set_value", "configuration", "randomize", "metrics")   # guard v1, kept for reference

# Guard v2 (16 Dec): reads the code's structure, not its text, so comments and docstrings no longer matter.
IMPORT_ROOTS = ("math", "time", "numpy", "scipy")   # plain `import x` / `from x import ...`; no scikit-image:
# the organisers' Python (EDMORE runtime) lacks it, and one failed import zeroes the whole folder
AUTOSCRIPT_OK = ("autoscript_tem_microscope_client.structures", "autoscript_tem_microscope_client.enumerations")
BANNED_NAMES = {"getattr", "setattr", "delattr", "eval", "exec", "compile", "open", "globals", "locals", "vars",
                "__import__", "__builtins__", "input", "breakpoint", "memoryview"}
BANNED_ATTRS = {"service", "configuration", "get_value", "set_value", "metrics", "randomize", "modules", "os", "sys",
                "subprocess", "builtins", "importlib", "ctypes", "ctypeslib", "socket", "signal"}


def static_check(source):
    """Guard v2: the reasons a skill may not run (empty list = allowed). A skill may import only math, time, numpy,
    scipy and the AutoScript `structures` and `enumerations` modules; may not use dynamic names
    (eval, getattr with a computed name, ...), attributes that start with `_`, or names that reach the twin's hidden state; and may not
    assign to attributes of a module. The skill also runs in its own process (bench/skill_child.py), so this guard
    protects the hidden truth, and the process boundary protects the grader."""
    import ast
    try:
        tree = ast.parse(source)
    except SyntaxError as ex:
        return ["syntax error: %s" % ex]
    bad, modules, literal_ok = [], set(), set()
    for n in ast.walk(tree):                              # getattr(x, "name") with a fixed, allowed name is x.name
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("getattr", "setattr", "hasattr")
                and len(n.args) >= 2 and isinstance(n.args[1], ast.Constant) and isinstance(n.args[1].value, str)
                and not n.args[1].value.startswith("_") and n.args[1].value not in BANNED_ATTRS):
            literal_ok.add(id(n.func))

    def ok_module(name):
        return name.split(".")[0] in IMPORT_ROOTS or name in AUTOSCRIPT_OK

    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if not ok_module(a.name) or (a.name in AUTOSCRIPT_OK and not a.asname):
                    bad.append("import %s" % a.name)
                modules.add(a.asname or a.name.split(".")[0])
        elif isinstance(n, ast.ImportFrom):
            if n.level or not ok_module(n.module or ""):
                bad.append("from %s import" % (n.module or "."))
            for a in n.names:
                if a.name == "*" or a.name in BANNED_ATTRS or a.name.startswith("_"):
                    bad.append("from %s import %s" % (n.module, a.name))
                if a.name[:1].islower() and not a.name.isupper():
                    modules.add(a.asname or a.name)       # `from scipy import ndimage` binds a module
        elif (isinstance(n, ast.Name) and id(n) not in literal_ok
              and (n.id in BANNED_NAMES or (n.id.startswith("__") and n.id != "__name__"))):
            bad.append("name %s" % n.id)
        elif isinstance(n, ast.Attribute) and (n.attr.startswith("_") or n.attr in BANNED_ATTRS):
            bad.append("attribute .%s" % n.attr)
    for n in ast.walk(tree):                              # no `time.time = ...`, `np.x = ...`, `del math.pi`
        targets = (n.targets if isinstance(n, (ast.Assign, ast.Delete)) else
                   [n.target] if isinstance(n, (ast.AugAssign, ast.AnnAssign)) else [])
        for t in targets:
            root = t
            while isinstance(root, (ast.Attribute, ast.Subscript)):
                root = root.value
            if isinstance(t, (ast.Attribute, ast.Subscript)) and isinstance(root, ast.Name) and root.id in modules:
                bad.append("assignment to module attribute %s" % ast.unparse(t))
    return sorted(set(bad))


class _Acquisition:
    """Forwards to the real acquisition object and counts camera frames."""
    def __init__(self, real, counter):
        self._real, self._n = real, counter

    def acquire_camera_image(self, *a, **k):
        self._n[0] += 1
        return self._real.acquire_camera_image(*a, **k)

    def __getattr__(self, name):
        return getattr(self._real, name)


class Guarded:
    """The microscope as a skill sees it: everything except `service` (the route to the twin's configuration)."""
    def __init__(self, real, counter):
        object.__setattr__(self, "_real", real)
        object.__setattr__(self, "acquisition", _Acquisition(real.acquisition, counter))

    def __getattr__(self, name):
        if name == "service":
            raise PermissionError("skills may not read the twin's configuration")
        return getattr(self._real, name)

    def __setattr__(self, name, value):
        setattr(self._real, name, value)


class _Timeout(Exception):
    pass


def _alarm(*_):
    raise _Timeout("skill ran past its wall-time limit")


def episode(skill_path, seed, port, wall_limit):
    sys.path.insert(0, str(TWIN))
    from autoscript_tem_microscope_client import TemMicroscopeClient
    from tem_twin3.autoalign import AutoAligner
    tw = subprocess.Popen([sys.executable, "-m", "tem_twin3", "--settings", str(SETTINGS), "--engine", "python",
                           "--port", str(port), "--link-port", str(port + 1000), "--no-workbench", "--no-browser"],
                          cwd=TWIN, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _wait_port(port)
        time.sleep(4)
        m = TemMicroscopeClient()
        m.connect("127.0.0.1", port)
        cfg = m.service.autoscript.server.configuration
        truth = lambda: json.loads(cfg.get_value("twin.metrics"))
        cfg.get_value('twin.state={"licence": "%s"}' % CONDITION["licence"])
        cfg.get_value("twin.randomize=%d" % seed)
        cfg.get_value('twin.state={"level": "%s"}' % CONDITION["level"])
        before = truth()
        AutoAligner(m, log=lambda *a, **k: None).run(fix=True, steps=CONDITION["prereq"].split(","))
        mid = truth()

        n_acq = [0]
        guarded = Guarded(m, n_acq)
        spec = importlib.util.spec_from_file_location("skill_step_%d" % seed, skill_path)
        mod = importlib.util.module_from_spec(spec)
        t0, out, err = time.time(), None, None
        signal.signal(signal.SIGALRM, _alarm)
        signal.alarm(wall_limit)
        try:
            spec.loader.exec_module(mod)
            out = mod.run(guarded)
        except BaseException as ex:                     # noqa: BLE001  a crash is a result, not an infra failure
            err = "".join(traceback.format_exception_only(type(ex), ex)).strip()[:400]
            tb = traceback.extract_tb(ex.__traceback__)
            err += " @ " + "; ".join("%s:%d" % (Path(f.filename).name, f.lineno) for f in tb[-3:])
        finally:
            signal.alarm(0)
        after = truth()
        if not isinstance(out, dict):
            out = {"raw": repr(out)[:200]} if out is not None else {}
        return {"seed": seed, "wall_s": round(time.time() - t0, 1), "acquisitions": n_acq[0], "error": err,
                "skill": {k: (v if isinstance(v, (int, float, str, type(None))) else repr(v)[:80]) for k, v in out.items()},
                "before": {k: before.get(k) for k in TRUTH_KEYS}, "mid": {k: mid.get(k) for k in TRUTH_KEYS},
                "after": {k: after.get(k) for k in TRUTH_KEYS}}
    finally:
        tw.terminate()
        tw.wait(10)


def _job(args):
    skill_path, seed, port, wall_limit = args
    try:
        return episode(skill_path, seed, port, wall_limit)
    except Exception as ex:                             # noqa: BLE001
        return {"seed": seed, "infra_error": repr(ex)[:300]}


def evaluate(skill_path, seeds, out, workers=4, wall_limit=420, base_port=8200):
    src = Path(skill_path).read_text()
    bad = static_check(src)
    rows = []
    with open(out, "w") as f:
        if bad:
            for s in seeds:
                r = {"seed": s, "rejected": "forbidden words: %s" % ", ".join(bad)}
                rows.append(r)
                f.write(json.dumps(r) + "\n")
            return rows
        jobs = [(str(Path(skill_path).resolve()), s, base_port + 20 * (i % workers), wall_limit) for i, s in enumerate(seeds)]
        with ProcessPoolExecutor(workers) as pool:
            for i in range(0, len(jobs), workers):
                for r in pool.map(_job, jobs[i:i + workers]):
                    rows.append(r)
                    f.write(json.dumps(r) + "\n")
                    f.flush()
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("skill")
    ap.add_argument("--seeds", type=seeds_arg, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--wall-limit", type=int, default=420, help="seconds per skill run")
    ap.add_argument("--base-port", type=int, default=8200)
    a = ap.parse_args()
    if any(s >= 1000 for s in a.seeds):
        sys.exit("seeds 1000+ are the held-out test set; they run only in final scoring (--allow-test not given)")
    rows = evaluate(a.skill, a.seeds, a.out, a.workers, a.wall_limit, a.base_port)
    for r in rows:
        print(" seed %s: %s" % (r["seed"], r.get("infra_error") or r.get("rejected") or
              "rot %.2f -> %.2f mrad%s" % (r["mid"]["rotationCentre_mrad"], r["after"]["rotationCentre_mrad"],
                                           "  ERR " + r["error"][:80] if r.get("error") else "")))


if __name__ == "__main__":
    main()
