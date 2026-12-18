"""Trace of one skill episode, for the factory's reviewer and for us: every microscope call the skill makes, the
twin's hidden truth after each write (factory side only; the skill never sees it) and a thumbnail of every frame.

The skill gets `Traced(m, ...)`; it behaves like the microscope minus `service`, as bench/eval_skill.Guarded does."""
import time

import numpy as np

_PLAIN = (int, float, str, bool, bytes, type(None), list, tuple, dict, np.ndarray)


def _short(v):
    if isinstance(v, Traced):
        v = v._real
    if isinstance(v, float):
        return "%.4g" % v
    if isinstance(v, (int, str, bool, type(None))):
        return repr(v)[:60]
    fields = {k: getattr(v, k) for k in ("x", "y", "z", "a", "b") if isinstance(getattr(v, k, None), (int, float))}
    if fields:
        return type(v).__name__ + "(" + ", ".join("%s=%.4g" % kv for kv in fields.items()) + ")"
    return type(v).__name__


def _unwrap(v):
    return v._real if isinstance(v, Traced) else v


def _wrap_ok(v):
    """Wrap controller objects only; values (numbers, structures, enums) pass through untouched."""
    mod = type(v).__module__ or ""
    return (not isinstance(v, _PLAIN) and mod.startswith("autoscript")
            and "structures" not in mod and "enumerations" not in mod)


class Log:
    def __init__(self, truth_fn, t0=None):
        self.truth_fn, self.t0 = truth_fn, t0 or time.time()
        self.calls, self.frames = [], []
        self.overhead = 0.0                     # seconds spent on truth reads and thumbnails, not by the skill

    def add(self, kind, path, detail, write):
        row = {"t": round(time.time() - self.t0, 2), "kind": kind, "call": path, "detail": detail}
        if write and self.truth_fn:
            t = time.time()
            try:
                row["truth"] = self.truth_fn()
            except Exception as ex:             # noqa: BLE001  truth is a diagnostic extra, never fatal
                row["truth"] = {"error": repr(ex)[:80]}
            self.overhead += time.time() - t
        self.calls.append(row)

    def frame(self, img):
        t = time.time()
        try:
            a = np.asarray(img.data, dtype=float)
            k = max(1, a.shape[0] // 128)
            th = a[:a.shape[0] // k * k, :a.shape[1] // k * k].reshape(a.shape[0] // k, k, -1, k).mean((1, 3))
            lo, hi = np.percentile(th, [1, 99.5])
            self.frames.append(np.clip((th - lo) / max(hi - lo, 1e-9) * 255, 0, 255).astype(np.uint8))
            self.calls[-1]["detail"] += " -> frame %d: mean %.3g, lit %.2f, saturated %.3f" % (
                len(self.frames), a.mean(), float((a > 0.2 * np.percentile(a, 99.5)).mean()),
                float((a >= a.max()).mean()))
        except Exception:                       # noqa: BLE001
            pass
        self.overhead += time.time() - t


class Traced:
    def __init__(self, real, log, path="m", counter=None):
        object.__setattr__(self, "_real", real)
        object.__setattr__(self, "_log", log)
        object.__setattr__(self, "_path", path)
        object.__setattr__(self, "_n", counter)

    def __getattr__(self, name):
        if name == "service" and self._path == "m":
            raise PermissionError("skills may not read the twin's configuration")
        v = getattr(self._real, name)
        p = self._path + "." + name
        if callable(v) and not isinstance(v, type):
            return _Method(v, self._log, p, self._n)
        return Traced(v, self._log, p, self._n) if _wrap_ok(v) else v

    def __setattr__(self, name, value):
        setattr(self._real, name, _unwrap(value))
        self._log.add("set", self._path + "." + name, _short(value), True)

    def __iter__(self):
        return iter(self._real)

    def __len__(self):
        return len(self._real)

    def __getitem__(self, k):
        return self._real[k]

    def __eq__(self, other):
        return self._real == _unwrap(other)

    def __hash__(self):
        return hash(self._real)

    def __repr__(self):
        return repr(self._real)

    def __str__(self):
        return str(self._real)


class _Method:
    def __init__(self, fn, log, path, counter):
        self.fn, self.log, self.path, self.n = fn, log, path, counter

    def __call__(self, *a, **k):
        out = self.fn(*[_unwrap(x) for x in a], **{kk: _unwrap(v) for kk, v in k.items()})
        is_frame = self.path.endswith("acquire_camera_image")
        if is_frame and self.n is not None:
            self.n[0] += 1
        self.log.add("call", self.path, ", ".join([_short(x) for x in a] + ["%s=%s" % (kk, _short(v))
                     for kk, v in k.items()]), not is_frame and not self.path.endswith(("available_values",)))
        if is_frame:
            self.log.frame(out)
        return out


def contact_sheet(frames, path, n=12):
    """First n/2 and last n/2 frames side by side, one PNG (for the reviewer's eyes)."""
    from PIL import Image
    if not frames:
        return None
    pick = frames if len(frames) <= n else frames[:n // 2] + frames[-n // 2:]
    w = 128
    sheet = Image.new("L", (w * min(len(pick), 6), w * ((len(pick) + 5) // 6)), 0)
    for i, f in enumerate(pick):
        sheet.paste(Image.fromarray(f).resize((w, w)), ((i % 6) * w, (i // 6) * w))
    sheet.save(path)
    return path
