"""Runs one skill in its own Python process, so the skill cannot reach the grader.

`run_official.episode` starts this file with EDMORE's Python in isolated mode (-I). The grader keeps its own
connection to the twin, its own clock, `prepare` and `check`; this process only holds a second connection and the
skill. Patching `check`, `metrics`, `json` or `time` here changes nothing in the grader, and the grader kills this
process at the wall-time limit, so the limit cannot be caught by the skill.

Protocol, one JSON line each way: this process writes {"ready": ...} on the pipe `fd` after importing the skill, reads
{"params": ...} from stdin, runs the skill, writes {"out", "err", "frames", "overhead"} on the pipe, then writes its
trace files. The skill's own prints go to /dev/null.
"""
import contextlib
import importlib.util
import io
import json
import os
import sys
import traceback
from pathlib import Path


def _plain(o):
    """JSON for whatever a skill returns (numpy scalars and arrays included)."""
    if hasattr(o, "tolist"):
        return o.tolist()
    if isinstance(o, (set, tuple)):
        return list(o)
    return repr(o)[:200]


def main():
    cfg = json.loads(sys.argv[1])
    pipe = os.fdopen(cfg["fd"], "w", buffering=1)
    for p in cfg["paths"]:                              # bench/ (tracer, guard) and bench/.pydeps (scikit-image)
        sys.path.insert(0, p)
    import skill_trace as tr
    from eval_skill import Guarded
    from autoscript_tem_microscope_client import TemMicroscopeClient

    m = TemMicroscopeClient()
    with contextlib.redirect_stdout(io.StringIO()):
        m.connect("127.0.0.1", cfg["port"])
    spec = importlib.util.spec_from_file_location("skill", cfg["skill"])
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)                    # import-time code runs before `prepare`, as in mlm3.skills
        pipe.write(json.dumps({"ready": True}) + "\n")
    except BaseException as ex:                         # noqa: BLE001
        pipe.write(json.dumps({"ready": False, "err": "import failed: " + repr(ex)[:300]}) + "\n")
        return
    go = json.loads(sys.stdin.readline())
    n_acq, log = [0], None
    if cfg.get("trace_dir"):
        keys = ("defocus_nm", "eucentricZ_um", "c2Aperture")
        get = m.service.autoscript.server.configuration.get_value        # harness side, never given to the skill
        log = tr.Log(lambda: {k: v for k, v in json.loads(get("twin.metrics")).items() if k in keys})
    out, err = {}, None
    try:
        out = mod.run(tr.Traced(m, log, counter=n_acq) if log else Guarded(m, n_acq), **go["params"])
    except BaseException as ex:                         # noqa: BLE001  a crash is a result
        tb = traceback.extract_tb(ex.__traceback__)
        err = "".join(traceback.format_exception_only(type(ex), ex)).strip()[:400] + " @ " + "; ".join(
            "%s:%d %s" % (Path(f.filename).name, f.lineno, (f.line or "")[:60]) for f in tb[-3:])
    pipe.write(json.dumps({"out": out if isinstance(out, dict) else {"raw": repr(out)[:200]}, "err": err,
                           "frames": n_acq[0], "overhead": log.overhead if log else 0.0}, default=_plain) + "\n")
    pipe.close()
    if log:
        d = Path(cfg["trace_dir"])
        d.mkdir(parents=True, exist_ok=True)
        stem = "%s_seed%d" % (cfg["task"], cfg["seed"])
        with open(d / (stem + ".jsonl"), "w") as f:
            for c in log.calls:
                f.write(json.dumps(c, default=float) + "\n")
        tr.contact_sheet(log.frames, d / (stem + ".png"))
        if os.environ.get("SKILL_TRACE_FRAMES") and log.frames:   # every 128 px thumbnail, in order (demonstration)
            import numpy as np
            np.savez_compressed(d / (stem + "_frames.npz"), frames=np.stack(log.frames))


if __name__ == "__main__":
    main()
