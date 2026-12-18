# The corpus

This is everything the skill writer knows about the microscope. It is about 10,000 characters, and every task gets the same
pages plus one short problem statement.

| File | Holds |
|---|---|
| rules.md | file format, what is refused, how a skill is scored and run |
| api.md | the AutoScript calls that work here, and what the vendor auto-functions do |
| instrument.md | what a skill can observe: fields of view, counts, beam, camera, stage, specimens |
| techniques.md | measurement methods that are useful for any task |
| tasks/*.md | start state, parameters and success limit of one task, in under 600 characters |
| lessons.jsonl | lessons earned by the loop (created by the first run) |

Rules for editing it:

1. A page may hold only what a skill could observe on the microscope itself. Anything learned from the hidden state stays
   out of the corpus, in notes for people that the loader never reads.
2. The four common pages never name a task. If a sentence is useful for one task only, it is a recipe and does not belong here.
3. A task page states the problem and never a method.
4. Lessons are not written by hand. The diagnoser proposes one, the next repair uses it, and it is kept only if that
   repair got further through the gates.

`run.py lint` checks rules 1 to 4 as far as code can, and `run.py build` refuses to start if it finds anything. This file is
not loaded.

For a new kind of skill, add `tasks/<name>.md`, one line in `SPEC` (gated/gates.py) and a check in the bench. Nothing
else changes.
