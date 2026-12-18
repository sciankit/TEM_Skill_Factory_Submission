"""Run skills on the official 3.13 bench tasks (mlm3.skills prepare / check), one fresh twin per episode, or with
--sequential one twin per task with its seeds in order, as the organisers' bench runs them.

Same scoring as `python -m mlm3.skills`, with three differences that make it usable inside a factory loop:
each (task, seed) gets its own twin process, so episodes run in parallel and nothing carries over; the skill runs in
its own process (bench/skill_child.py) with a microscope proxy that has no `service`, while this process prepares,
times and checks it; and a crash keeps its traceback for the repair step. Skills are read by the static guard
(bench/eval_skill.static_check) before they run.

Run with EDMORE's Python:
    PYTHONPATH=bench/.pydeps "$EDMORE_PY" bench/run_official.py skills/official --tasks tem_autofocus --seeds 1-3 --out x.jsonl
"""
import argparse
import json
import os
import select
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bench"))
from eval_skill import static_check  # noqa: E402
from run_baseline import SETTINGS, TWIN, _wait_port, seeds_arg  # noqa: E402

MLM3 = Path(os.environ.get("MLM3", ROOT / "third_party" / "MLM3_Challenges"))
os.environ.setdefault("EDMORE", str(ROOT / "third_party" / "edmore_shim"))
TASKS = ["tem_autofocus", "eucentric_height", "center_c2_aperture", "find_particles", "raster_count"]


CHILD = ROOT / "bench" / "skill_child.py"
PYDEPS = ROOT / "bench" / ".pydeps"
TRUTH_KEYS = ("defocus_nm", "eucentricZ_um", "c2Aperture")
_CLOCK = time.perf_counter                              # bound at import: a skill cannot reach it (own process)


def _read_line(f, timeout):
    """One JSON line from the child's pipe, or None after `timeout` seconds or if the child closed the pipe."""
    if not select.select([f], [], [], max(timeout, 0))[0]:
        return None
    line = f.readline()
    return json.loads(line) if line.strip() else None


def _twin(port):
    sys.path.insert(0, str(MLM3))
    sys.path.insert(0, str(TWIN))
    from mlm3 import skills as bench
    tw = subprocess.Popen([sys.executable, "-m", "tem_twin3", "--settings", str(SETTINGS), "--engine", "python",
                           "--port", str(port), "--link-port", str(port + 1000), "--no-workbench", "--no-browser"],
                          cwd=TWIN, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return bench, tw


def _stop(tw):
    tw.terminate()
    try:
        tw.wait(10)
    except subprocess.TimeoutExpired:
        tw.kill()


def episode(skill_path, task, seed, port, wall_limit, trace_dir=None):
    """Fresh twin for one seed (independent episodes)."""
    return sequence(skill_path, task, [seed], port, wall_limit, trace_dir)[0]


def sequence(skill_path, task, seeds, port, wall_limit, trace_dir=None, before=()):
    """One twin for all `seeds`, in order and without a reset, as the organisers' bench runs them. Each seed's skill
    still runs in its own process. Returns one row per seed; a failure of one seed's setup is that seed's infra_error.
    before: [(skill_path, task, seed)] run first on the same twin and not scored: the organisers run a
    folder's tasks one after another on one twin, so a task starts from the state the earlier tasks' skills left."""
    bench, tw = _twin(port)
    rows = []
    try:
        _wait_port(port)
        time.sleep(4)
        m = bench.connect(port)
        warm = []
        for bp, bt, bs in before:
            try:
                w = _on_twin(bench, m, bp, bt, int(bs), port, wall_limit, None)
                warm.append({"task": bt, "seed": int(bs), "ok": w.get("ok"), "error": (w.get("error") or "")[:100]})
            except Exception as ex:                     # noqa: BLE001
                warm.append({"task": bt, "seed": int(bs), "infra_error": repr(ex)[:150]})
        for i, seed in enumerate(seeds):
            try:
                rows.append(_on_twin(bench, m, skill_path, task, seed, port, wall_limit, trace_dir))
            except Exception as ex:                     # noqa: BLE001
                rows.append({"task": task, "seed": seed, "infra_error": repr(ex)[:300]})
            rows[-1]["order_on_twin"] = i
            if warm:
                rows[-1]["after_tasks"] = warm
    finally:
        _stop(tw)
    return rows


def _on_twin(bench, m, skill_path, task, seed, port, wall_limit, trace_dir=None):
    """The skill runs in its own process (bench/skill_child.py) with its own connection, while this process
    prepares, times and checks with a second connection. Only the time between handing over the params and
    receiving the result counts, minus the tracer's own overhead."""
    child = None
    try:
        r_fd, w_fd = os.pipe()
        cfg = {"fd": w_fd, "port": port, "skill": str(skill_path), "task": task, "seed": seed,
               "trace_dir": str(Path(trace_dir).resolve()) if trace_dir else None,
               "paths": [str(PYDEPS), str(ROOT / "bench")]}
        child = subprocess.Popen([sys.executable, "-I", str(CHILD), json.dumps(cfg)], stdin=subprocess.PIPE,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, pass_fds=(w_fd,), text=True)
        os.close(w_fd)
        pipe = os.fdopen(r_fd)
        ready = _read_line(pipe, 300)
        params, truth = bench.prepare(m, task, seed)
        start = {k: v for k, v in bench.metrics(m).items() if k in TRUTH_KEYS}
        out, err, frames, dt = {}, None, 0, 0.0
        if not ready or not ready.get("ready"):
            err = (ready or {}).get("err", "skill process did not start")
        else:
            child.stdin.write(json.dumps({"params": params}) + "\n")
            child.stdin.flush()
            t0 = _CLOCK()
            msg = _read_line(pipe, wall_limit)
            dt = _CLOCK() - t0
            if msg is None and dt >= wall_limit - 1:
                child.kill()
                err, dt = "ran past its wall-time limit (%d s)" % wall_limit, float(wall_limit)
            elif msg is None:
                err = "skill process ended without a result (exit code %s)" % child.poll()
            else:
                out, err, frames = msg["out"], msg["err"], msg["frames"]
                dt = max(0.0, dt - float(msg.get("overhead") or 0.0))
        try:
            child.wait(120)                             # trace files are written after the result
        except subprocess.TimeoutExpired:
            child.kill()
        try:
            ok, det = bench.check(m, task, params, truth, out if isinstance(out, dict) else {})
        except Exception as ex:                         # noqa: BLE001
            ok, det = False, {"check_error": repr(ex)[:200]}
        row = {"task": task, "seed": seed, "ok": bool(ok), "seconds": round(dt, 1), "frames": frames,
               "error": err, "params": params, "start_truth": start,
               "check": json.loads(json.dumps(det, default=float)), "returned": out}
        if task == "find_particles":                    # for the factory's diagnosis only (v3.1); skills never see it
            try:
                row["truth_hint"] = _particle_hint(bench, params, truth, out if isinstance(out, dict) else {})
            except Exception as ex:                     # noqa: BLE001
                row["truth_hint"] = {"error": repr(ex)[:120]}
        return row
    finally:
        if child and child.poll() is None:
            child.kill()


def _particle_hint(bench, params, truth, out):
    """Where the true matching particles are, relative to the start position, and how far each returned position is
    from its nearest true one (median offset: a constant offset or a rotation shows up here)."""
    import math
    import statistics
    cx, cy = truth["centre_nm"]
    ps = [p for p in bench._particles("MgO_Au_ZnO_powder", cx - 3000, cy - 3000, cx + 3000, cy + 3000)
          if params["size_nm"][0] <= p["equivalent_diameter_nm"] <= params["size_nm"][1]
          and params["aspect"][0] <= bench._aspect(p) <= params["aspect"][1]]
    found = [tuple(v) for v in out.get("positions_nm", [])][:200]
    near = []
    for x, y in found:
        q = min(ps, key=lambda p: math.hypot(p["x_nm"] - x, p["y_nm"] - y)) if ps else None
        if q:
            near.append((q["x_nm"] - x, q["y_nm"] - y))
    return {"start_nm": [round(cx), round(cy)], "n_true": len(ps),
            "true_rel_start_nm": [[round(p["x_nm"] - cx), round(p["y_nm"] - cy), round(p["equivalent_diameter_nm"])]
                                  for p in sorted(ps, key=lambda p: math.hypot(p["x_nm"] - cx, p["y_nm"] - cy))[:8]],
            "found_rel_start_nm": [[round(x - cx), round(y - cy)] for x, y in found[:8]],
            "median_offset_to_nearest_true_nm": [round(statistics.median(d[0] for d in near)),
                                                 round(statistics.median(d[1] for d in near))] if near else None,
            "median_distance_to_nearest_true_nm": round(statistics.median(math.hypot(*d) for d in near)) if near else None}


def _port_busy(port):
    import socket
    with socket.socket() as so:
        so.settimeout(0.5)
        return so.connect_ex(("127.0.0.1", port)) == 0


def _job(args):
    """args: (skill_path, task, seeds, port, wall_limit, trace_dir, before); returns one row per seed."""
    skill_path, task, seeds = args[:3]
    try:
        rows = sequence(*args)
    except Exception as ex:                             # noqa: BLE001
        rows = [{"task": task, "seed": s, "infra_error": repr(ex)[:300]} for s in seeds]
    for r in rows:
        r["skill"] = skill_path
    return rows


def score(rows):
    """The official score of one task: success rate / (1 + mean seconds / 300). Infra failures are dropped."""
    rs = [r for r in rows if "infra_error" not in r]
    if not rs:
        return {"n": 0, "score": 0.0}
    rate = sum(r["ok"] for r in rs) / len(rs)
    mean_t = sum(r["seconds"] for r in rs) / len(rs)
    return {"n": len(rs), "success_rate": round(rate, 3), "mean_seconds": round(mean_t, 1),
            "score": round(rate / (1 + mean_t / 300.0), 3), "crashes": sum(1 for r in rs if r["error"])}


def run(jobs, out, workers=4, wall_limit=900, base_port=8400, trace_dir=None, sequential=False, before=()):
    """jobs: [(skill_path, task, seed)]; skills with forbidden words are rejected without running.
    sequential=False: a fresh twin per episode. sequential=True: one twin per (skill, task), its seeds in the order
    given, as the organisers' bench runs them (different skills and tasks still run in parallel)."""
    busy = [p for i in range(workers) for p in (base_port + 20 * i, base_port + 20 * i + 1000) if _port_busy(p)]
    if busy:
        sys.exit("ports %s are in use (another run?); pass a different base port" % busy)
    rows = []
    todo = []
    for path, task, seed in jobs:
        bad = static_check(Path(path).read_text())
        if bad:
            rows.append({"task": task, "seed": seed, "ok": False, "seconds": 0.0, "frames": 0,
                         "error": "rejected before running by the guard: %s" % "; ".join(bad), "check": {},
                         "skill": str(Path(path).resolve())})
        else:
            todo.append((str(Path(path).resolve()), task, seed))
    if sequential:
        chains = {}
        for p, t, s in todo:
            chains.setdefault((p, t), []).append(s)
        units = [(p, t, ss) for (p, t), ss in chains.items()]
    else:
        units = [(p, t, [s]) for p, t, s in todo]
    with ProcessPoolExecutor(workers) as pool:
        args = [(p, t, ss, base_port + 20 * (i % workers), wall_limit, trace_dir, tuple(before))
                for i, (p, t, ss) in enumerate(units)]
        for i in range(0, len(args), workers):
            for rs in pool.map(_job, args[i:i + workers]):
                rows += rs
    with open(out, "w") as f:
        for r in rows:
            f.write(json.dumps(r, default=float) + "\n")
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", help="skills folder (one <task>.py per task) or a single skill file")
    ap.add_argument("--tasks", nargs="*", default=TASKS, choices=TASKS)
    ap.add_argument("--seeds", type=seeds_arg, default=seeds_arg("1-3"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--wall-limit", type=int, default=900)
    ap.add_argument("--base-port", type=int, default=8400)
    ap.add_argument("--trace", help="folder for per-episode call traces, truth timelines and frame sheets")
    ap.add_argument("--sequential", action="store_true",
                    help="one twin per task, seeds in order without a reset, as the organisers' bench runs them")
    ap.add_argument("--before", nargs=3, action="append", default=[], metavar=("SKILL", "TASK", "SEED"),
                    help="run this skill on this task and seed on the same twin first, unscored (repeatable)")
    a = ap.parse_args()
    if any(s >= 1000 for s in a.seeds):
        sys.exit("seeds 1000+ are the organisers' held-out range; not used during development")
    p = Path(a.folder)
    files = {t: (p if p.is_file() else p / (t + ".py")) for t in a.tasks}
    jobs = [(str(files[t]), t, s) for t in a.tasks if files[t].exists() for s in a.seeds]
    rows = run(jobs, a.out, a.workers, a.wall_limit, a.base_port, a.trace, a.sequential,
               [(str(Path(b).resolve()), t, int(sd)) for b, t, sd in a.before])
    for t in a.tasks:
        rs = [r for r in rows if r["task"] == t]
        for r in rs:
            print("%-20s seed %-4d %s %6.1f s  %s %s" % (t, r["seed"], "ok  " if r.get("ok") else "FAIL",
                  r.get("seconds", 0), json.dumps(r.get("check", {}), default=float)[:120],
                  r.get("infra_error") or (r.get("error") or "")[:100]))
        print("%-20s %s" % (t, json.dumps(score(rs)) if rs else "no skill (score 0)"))


if __name__ == "__main__":
    main()
