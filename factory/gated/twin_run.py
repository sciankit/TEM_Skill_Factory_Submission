"""Runs under EDMORE's Python, started by gates.py. Two jobs, both free of API cost.

    twin_run.py run  <job.json>    one skill on one twin, its seeds in order, after the skills that run before it
    twin_run.py lint <job.json>    do the AutoScript names the skill uses exist in this client?

`run` uses the same prepare / time / check code as bench/run_official.py, and adds two things the gates need: rows are
written as they land, and the run stops once the skill has failed too often to pass.
"""
import importlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bench"))


def run(job):
    import run_official as R
    if any(s >= 1000 for s in job["seeds"]):
        raise SystemExit("seeds 1000+ belong to the organisers")
    out = open(job["out"], "w")

    def put(row):
        out.write(json.dumps(row, default=float) + "\n")
        out.flush()
    if R._port_busy(job["port"]) or R._port_busy(job["port"] + 1000):       # never share a twin left by another run
        return put({"infra_error": "port %d or %d is in use" % (job["port"], job["port"] + 1000)})
    bench, tw = R._twin(job["port"])
    try:
        R._wait_port(job["port"])
        time.sleep(4)
        m = bench.connect(job["port"])
        for path, task, seed in job["before"]:
            for sd in (seed, seed - 10, seed - 20):     # an earlier skill's near miss must not count against this one
                w = R._on_twin(bench, m, path, task, sd, job["port"], job["wall"], None)
                put({"warmup": task, "seed": sd, "ok": w["ok"], "error": w["error"]})
                if w["ok"]:
                    break
        fails = 0
        for seed in job["seeds"]:
            row = R._on_twin(bench, m, job["skill"], job["task"], seed, job["port"], job["wall"], job.get("trace"))
            put(row)
            fails += not row["ok"]
            if fails > job["max_fails"]:
                break
    except Exception as ex:                              # noqa: BLE001  the twin's fault, never the skill's
        put({"infra_error": repr(ex)[:300]})
    finally:
        R._stop(tw)


def lint(job):
    """job: {"names": [[module, name]], "members": [[module, name, member]]} -> the ones that do not exist."""
    bad = []
    for mod, name, *member in job["names"] + job["members"]:
        obj = getattr(importlib.import_module(mod), name, None)
        if obj is None:
            bad.append("%s does not exist in %s" % (name, mod))
        elif member and not hasattr(obj, member[0]):
            real = [a for a in dir(obj) if a[:1].isupper()]
            bad.append("%s has no member %s (it has %s)" % (name, member[0], ", ".join(real[:12])))
    print(json.dumps(sorted(set(bad))))


if __name__ == "__main__":
    {"run": run, "lint": lint}[sys.argv[1]](json.loads(Path(sys.argv[2]).read_text()))
