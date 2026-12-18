"""The corpus: what the writer may know. Pages in ../corpus are written by people, lessons are earned by the loop.

    rules.md  api.md  instrument.md  techniques.md   the same for every task
    tasks/<task>.md                                  the problem statement only, never a method
    lessons.jsonl                                    one general lesson per line: trial, then kept or dropped

`lint` runs before every paid run. It refuses to start if the corpus could give an answer away."""
import contextlib
import difflib
import fcntl
import json
import re
from pathlib import Path

from .gates import SPEC, TASKS

DIR = Path(__file__).resolve().parents[1] / "corpus"
PAGES = ["rules.md", "api.md", "instrument.md", "techniques.md"]
MAX_LESSONS, MAX_LESSON_CHARS, MAX_TASK_CHARS = 20, 300, 600

# Words that only make sense to somebody who has seen the hidden state, the evals or a past answer.
LEAK = [r"\btruth\b", r"\btrue (value|count|offset|error|answer|defocus|height)s?\b", r"\bseeds? \d", r"\bdev seeds?\b",
        r"\bvalidation\b", r"\bheld.?out\b", r"\bmetrics\(", r"\bstart_truth\b", r"\bconstant answer\b", r"\bfloor\b",
        r"\bexperiment \d"]


def numbers(text):
    """Every number in the text, as floats ("15,700" counts as one)."""
    return [float(x.replace(",", "")) for x in re.findall(
        r"(?<![\w.])\d{1,3}(?:,\d{3})+(?![\w.])|(?<![\w.])\d+\.?\d*(?:e[-+]?\d+)?", text, re.I)]


def leaks(text, name, answers=()):
    """Reasons this text may not be shown to the writer. `answers`: numbers known to be hidden values."""
    bad = ["%s: says %r" % (name, m.group(0)) for p in LEAK for m in [re.search(p, text, re.I)] if m]
    text = re.sub(r"\d[\d.,]* ?(kx|px|s)\b", " ", text)     # a magnification, pixel count or time is never a hidden answer
    hidden = [s["floor"] for s in SPEC.values() if "floor" in s] + list(answers)
    bad += ["%s: contains the hidden value %g" % (name, n) for n in numbers(text) if any(same(n, h) for h in hidden)]
    return bad


def same(a, b):
    """Equal to 3 digits. Hidden values with fewer than 3 digits are too common to tell from chance."""
    return b and len(("%.6g" % abs(b)).replace(".", "").strip("0")) >= 3 and abs(abs(a) / abs(b) - 1) < 2e-3


def lesson_faults(text):
    """A lesson must be short, general and free of answers."""
    bad = leaks(text, "lesson")
    if len(text) > MAX_LESSON_CHARS:
        bad.append("lesson: longer than %d characters" % MAX_LESSON_CHARS)
    if any(re.search(r"\b%s\b" % t.replace("_", "[ _]"), text, re.I) for t in TASKS):
        bad.append("lesson: names a task, so it is not general")
    if "`" in text or re.search(r"\w+\.\w+\.\w+|\w\(", text):
        bad.append("lesson: contains code")
    return bad


class Corpus:
    def __init__(self, folder=DIR):
        self.dir = Path(folder)
        self.file = self.dir / "lessons.jsonl"

    def lessons(self, status=None):
        rows = [json.loads(l) for l in self.file.read_text().splitlines() if l.strip()] if self.file.exists() else []
        return [r for r in rows if status in (None, r["status"])]

    def lint(self, answers=()):
        bad = []
        for p in PAGES:
            text = (self.dir / p).read_text()
            bad += leaks(text, p, answers)
            bad += ["%s: names the task %s" % (p, t) for t in TASKS if t in text]
        for f in sorted((self.dir / "tasks").glob("*.md")):
            text = f.read_text()
            bad += leaks(text, f.name, answers)
            if len(text) > MAX_TASK_CHARS:
                bad.append("%s: %d characters, so it is more than a problem statement" % (f.name, len(text)))
        for r in self.lessons("kept"):
            bad += lesson_faults(r["text"])
        return bad

    def load(self, task):
        """The whole corpus for one task, as it goes into the writer's and diagnoser's prompts."""
        parts = [(self.dir / p).read_text().strip() for p in PAGES]
        kept = self.lessons("kept")[-MAX_LESSONS:]
        if kept:
            parts.append("# Lessons from earlier skills\n\n" + "\n".join("- " + r["text"] for r in kept))
        return "\n\n".join(parts + [(self.dir / "tasks" / (task + ".md")).read_text().strip()])

    def propose(self, text, task):
        """A lesson starts on trial and is not loaded. Returns its id, or (None, why)."""
        text = " ".join(text.split())
        if not text:
            return None, "empty"
        bad = lesson_faults(text)
        if bad:
            return None, "; ".join(bad)
        with self._lock():                               # several tasks may run at once and share the lessons
            return self._add(text, task)

    def _add(self, text, task):
        rows = self.lessons()
        if any(difflib.SequenceMatcher(None, r["text"].lower(), text.lower()).ratio() > 0.75 for r in rows):
            return None, "already in the corpus, or tried and dropped"
        self._write(rows + [{"id": len(rows) + 1, "status": "trial", "text": text, "from": task}])
        return len(rows) + 1, "trial"

    def settle(self, lesson_id, helped):
        """Keep the lesson only if the repair that used it did better at the gates."""
        with self._lock():
            rows = self.lessons()
            for r in rows:
                if r["id"] == lesson_id:
                    r["status"] = "kept" if helped else "dropped"
            self._write(rows)

    @contextlib.contextmanager
    def _lock(self):
        with open(self.file.with_suffix(".lock"), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def _write(self, rows):
        self.file.write_text("".join(json.dumps(r) + "\n" for r in rows))
