"""Run EDMORE's own alignment steps on fresh twin columns and score them against the twin's hidden truth.

Each seed gets a fresh twin process (Python engine, no browser), so every episode starts clean.
Run with EDMORE's Python (it has the AutoScript client and the twin):

    EDMORE_PY="$HOME/Library/Application Support/Microscopy Hackathon 3/runtime/<id>/venv/bin/python"
    "$EDMORE_PY" bench/run_baseline.py --condition poor_licenceless --seeds 0-19 --workers 4

Output: experiments/<run name>/episodes.jsonl, then `python3 bench/summarize.py experiments/<run name>`.
"""
import argparse
import glob
import json
import os
import socket
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = glob.glob(os.path.expanduser("~/Library/Application Support/Microscopy Hackathon 3/runtime/*/twin"))
TWIN = Path(os.environ.get("EDMORE_TWIN", RUNTIME[0] if RUNTIME else ""))
SETTINGS = ROOT / "bench" / "twin_settings_bench.yaml"

# level: twin misalignment and drift level ("full" = the seed's whole misalignment)
# licence: "real_talos" refuses the calls the unlicensed Talos refuses; "open" allows all
CONDITIONS = {
    "realistic_open":   dict(level="realistic", licence="open",       steps="beam,z,pivot,rot"),
    "poor_open":        dict(level="poor",      licence="open",       steps="beam,z,pivot,rot"),
    "poor_licenceless": dict(level="poor",      licence="real_talos", steps="beam,z,rot"),
    "full_open":        dict(level="full",      licence="open",       steps="beam,z,pivot,rot"),
}
TRUTH_KEYS = ["rotationCentre_mrad", "comaFree_mrad", "objStig_nm", "eucentricZ_um", "pivotX", "pivotY",
              "beamShift", "voltageCentre_mrad"]


def _wait_port(port, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        try:
            socket.create_connection(("127.0.0.1", port), 0.5).close()
            return
        except OSError:
            time.sleep(0.3)
    raise RuntimeError("twin did not start on port %d" % port)


def episode(seed, cond, port):
    """One fresh twin, one seed, EDMORE's steps, truth before and after."""
    sys.path.insert(0, str(TWIN))
    from autoscript_tem_microscope_client import TemMicroscopeClient
    from tem_twin3.autoalign import AutoAligner
    tw = subprocess.Popen([sys.executable, "-m", "tem_twin3", "--settings", str(SETTINGS), "--engine", "python",
                           "--port", str(port), "--link-port", str(port + 1000), "--no-workbench", "--no-browser"],
                          cwd=TWIN, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _wait_port(port)
        time.sleep(4)                                   # holder, vacuum and beam come up from the settings file
        m = TemMicroscopeClient()
        m.connect("127.0.0.1", port)
        cfg = m.service.autoscript.server.configuration
        truth = lambda: json.loads(cfg.get_value("twin.metrics"))
        cfg.get_value('twin.state={"licence": "%s"}' % cond["licence"])
        cfg.get_value("twin.randomize=%d" % seed)       # seed first, then the level (reproducible order)
        if cond["level"] != "full":
            cfg.get_value('twin.state={"level": "%s"}' % cond["level"])
        before, t0 = truth(), time.time()
        aligner = AutoAligner(m, log=lambda *a, **k: None)
        try:
            aligner.run(fix=True, steps=cond["steps"].split(","))
            err = None
        except Exception as ex:                         # noqa: BLE001
            err = repr(ex)[:300]
        status = lambda al: {k: (v[0] if isinstance(v, (list, tuple)) else str(v)) for k, v in getattr(al, "results", {}).items()}
        steps = status(aligner)
        # EDMORE's skills count a run complete only when a check measurement confirms it (verified: true):
        # re-measure the last step without correcting, as autoalign --check does
        checker = AutoAligner(m, log=lambda *a, **k: None)
        try:
            checker.run(fix=False, steps=cond["steps"].split(",")[-1:])
            verify = status(checker)
        except Exception as ex:                         # noqa: BLE001
            verify = {"error": repr(ex)[:200]}
        after = truth()
        return {"seed": seed, "wall_s": round(time.time() - t0, 1), "error": err, "steps": steps, "verify": verify,
                "before": {k: before.get(k) for k in TRUTH_KEYS}, "after": {k: after.get(k) for k in TRUTH_KEYS}}
    finally:
        tw.terminate()
        tw.wait(10)


def _job(args):
    seed, cond, port = args
    try:
        return episode(seed, cond, port)
    except Exception as ex:                             # noqa: BLE001  infrastructure failure, logged not scored
        return {"seed": seed, "infra_error": repr(ex)[:300]}


def seeds_arg(s):
    out = []
    for part in s.split(","):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b) + 1)) if b else [int(a)]
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--condition", choices=CONDITIONS, default="poor_licenceless")
    ap.add_argument("--seeds", type=seeds_arg, default=seeds_arg("0-19"), help="e.g. 0-19 or 1,5,9")
    ap.add_argument("--workers", type=int, default=4, help="twins run in parallel, one port block each")
    ap.add_argument("--name", help="run folder name under experiments/ (default: baseline_<condition>_<time>)")
    a = ap.parse_args()
    if not TWIN.is_dir():
        sys.exit("EDMORE twin not found; set EDMORE_TWIN to the runtime's twin folder")
    cond = CONDITIONS[a.condition]
    out = ROOT / "experiments" / (a.name or "baseline_%s_%s" % (a.condition, time.strftime("%Y%m%d_%H%M")))
    out.mkdir(parents=True, exist_ok=True)
    (out / "config.json").write_text(json.dumps({"condition": a.condition, **cond, "seeds": a.seeds,
                                                 "system": "EDMORE autoalign", "twin": str(TWIN)}, indent=1))
    jobs = [(s, cond, 7800 + 20 * (i % a.workers)) for i, s in enumerate(a.seeds)]
    print("%d episodes, %s, %d workers -> %s" % (len(jobs), a.condition, a.workers, out))
    with open(out / "episodes.jsonl", "w") as f, ProcessPoolExecutor(a.workers) as pool:
        # chunk so that no two concurrent jobs share a port
        for i in range(0, len(jobs), a.workers):
            for r in pool.map(_job, jobs[i:i + a.workers]):
                f.write(json.dumps(r) + "\n")
                f.flush()
                print(" seed %s: %s" % (r["seed"], r.get("infra_error") or
                      "rot %.2f -> %.2f mrad" % (r["before"]["rotationCentre_mrad"], r["after"]["rotationCentre_mrad"])))


if __name__ == "__main__":
    main()
