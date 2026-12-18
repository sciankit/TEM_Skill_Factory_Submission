# TEM Skill Factory

Microscopy Hackathon 3, Challenge 3.13 (AI Skill Factory). Ankit Bansal and Prajakta Prabhune, December 2026.

Claude writes each microscope skill as one short Python file, and plain code decides whether to keep it. The factory is
one evolutionary agent loop: Claude writes a skill, test gates run it on the digital twin of a Talos F200X in the order
the organisers run the tasks, a second Claude call explains each failure, and the next attempt repairs the best one so
far. The skills that come out contain no LLM and drive the microscope through AutoScript calls only.

![The factory loop](report/figures/fig_method.png)

## Results

| | Result |
|---|---|
| Hand-in folder (`skills/handin/`, three skills) | challenge score **0.529** from the task scores below; one run of the whole folder with the organisers' command on seeds 660–679 scored 0.289 |
| Two-skill version (`skills/handin_two_skill/`) | autofocus and eucentric height only; challenge score **0.341** with the organisers' command on seeds 320–339 |
| Autofocus, hand-in | 40 of 40 unused seeds; 5.0 s, task score 0.984; ends 6 nm from focus on average against a 50 nm limit |
| Eucentric height, hand-in | 38 of 40 unused seeds; 75.5 s, task score 0.719 |
| Raster count, hand-in (usable level) | 38 of 40 unused seeds after the other two skills; 18.7 s, task score 0.941 on its final 20 seeds |
| Autofocus written by this factory (`skills/generated/`) | first draft, no hidden values in its prompts; **60 of 60** unused seeds, 12.0 s, task score 0.961 |
| The gates, tested on 11 skills of known quality | accepted all 3 good ones, stopped all 8 weak or trivial ones |

"Unused" means no run had used the seed before. The two-page summary is `report/tem_skill_factory_report.pdf`, the
slides are `report/tem_skill_factory_slides.pptx` and the 1 min 50 s video script is `report/video_script.md`.

![Unused seeds passed, and the gate at which each of 11 known skills stopped](report/figures/fig_perf.png)

## Built from proven ideas

| Idea | Source | How we adapted it |
|---|---|---|
| Feedback in words | Reflexion (Shinn et al. 2023), Self-Refine (Madaan et al. 2023) | a diagnoser turns each failed gate into advice; code removes every number the skill could not measure |
| Evolutionary program search | FunSearch (Romera-Paredes et al. 2024), AlphaEvolve (Novikov et al. 2025) | keep the best attempt, repair it, start a fresh method after two stalls; we also ran four lineages with crossover |
| Evaluation cascade | AlphaEvolve | static check in under 1 s, then 20 seeds in the organisers' order, 20 unused, 20 more; each stops once 12 of 20 is out of reach |
| Skills as code | Voyager (Wang et al. 2023) | one Python file per task, no LLM inside, run one after another on one microscope |
| Memory of lessons | Reflexion, Voyager | a curated corpus of AutoScript and instrument notes; a new lesson stays only if the next repair got further |
| No leakage | Kapoor and Narayanan 2023 | a lint checks the corpus against 178 hidden twin values before every paid run; acceptance only on unused seeds |
| Cost counts | Kapoor et al. 2024, "AI agents that matter" | a dollar cap is checked before every Claude call |

## What is in this folder

```
README.md
report/
  tem_skill_factory_report.pdf     two-page summary (also .docx)
  tem_skill_factory_slides.pptx    six slides, with the video script in the notes
  video_script.md                  1 min 50 s video script, timed per slide
  youtube_description.md           title, description and chapters for the video
  figures/                         the two figures shown here
skills/
  handin/                          the skills to score: tem_autofocus.py, eucentric_height.py, raster_count.py
  handin_two_skill/                the earlier two-skill hand-in (0.341): tem_autofocus.py, eucentric_height.py
  generated/                       tem_autofocus.py, written by the factory below with no hidden values
factory/
  run.py                           command line: lint, check, build, diagram
  setup.sh, requirements.txt       one-time setup
  gated/                           the factory
    loop.py                        the loop as a Pydantic Graph (Begin, Write, Check, Diagnose, Done)
    roles.py                       the two Claude roles (writer, diagnoser) and the screen on the advice
    gates.py                       static, dev, confirm and final gates; seed ledger
    twin_run.py                    runs a skill on the twin under EDMORE's Python
    corpus.py                      loads the notes, checks them for leaks, keeps or drops lessons
    llm.py                         Claude calls through Pydantic AI, with a dollar cap checked before each call
  corpus/                          what the writer may read: AutoScript notes, instrument facts, techniques,
                                   one page per task, and the lessons that proved useful
  bench/                           runs a skill on the twin and scores it with the organisers' own prepare and check
  tests/test_factory.py            41 offline tests (no Claude call, no twin)
```

## How the factory works

```mermaid
stateDiagram-v2
  [*] --> Begin
  Begin --> Write: new skill
  Begin --> Check: existing skill
  Write --> Check: file
  Write --> Done: no money
  Check --> Diagnose: failed on the twin
  Check --> Write: refused before running
  Check --> Done: passed, or round limit
  Diagnose --> Write: screened advice
  Diagnose --> Done: no money
  Done --> [*]
```

`run.py diagram` prints this diagram from the node types in `gated/loop.py`, so it always matches the code.

**Two Claude roles.** The writer (Claude Fable 5.2 or Opus 5.5) returns a plan and one Python file. The diagnoser reads
a failed skill, its call trace and the twin's hidden state, and returns the cause, a fix and one general lesson.

**Four gates, all plain code and free of API cost.**

| Gate | What runs | Stops when |
|---|---|---|
| static | no microscope: banned imports, AutoScript names checked against the installed client, the skill must take an image | any fault, in under 1 s |
| dev | 20 seeds in order on one twin, after the skills that run before this one on the organisers' bench | the ninth miss |
| confirm | 20 seeds that nobody has used, a new block each time | the ninth miss |
| final | 20 more unused seeds, only to report the rate | never |

A skill reaches one of two levels at dev and at confirm. **Accepted** needs 18 of 20, and a counting skill must also be
closer to the truth than the constant answer 225, because a constant passes the organisers' check on its own.
**Usable** needs 12 of 20, and a counting skill's answers must change from seed to seed, so it measures something. A
usable skill still raises the challenge score, and the factory saves it under its task name with its level in
`result.json`.

The hand-in skills also leave the microscope usable when they fail. Eucentric height puts the beam shift, intensity
and magnification back if it cannot find the beam, so one lost seed does not blind the tasks that run after it.

**No answer reaches the writer.** The writer never sees the twin's hidden state. Before each paid run a lint checks the
corpus for hidden values recorded by the gates and for words that point at answers. Code removes every number in the
diagnoser's advice that the skill could not have measured itself, so the writer learns each result in words ("far
outside the tolerance, and worse than where it began").

**It learns only what helps.** A repair starts from the best attempt so far, and two repairs without progress start a
different method. A lesson enters the corpus on trial and stays only if the repair that used it got further at the gates.

## Why the gates run in order

The organisers run all five skills on one microscope, one after another, so each skill starts where the one before it
stopped. A skill that passes on a fresh twin can still fail after the skills that run before it, for example when the
beam is left compact and the camera sees dark frames. The dev gate therefore runs every skill after the hand-in skills
that come before it, on 20 seeds in the organisers' order.

We tested the gates on 11 skills whose quality we already knew from unused seeds. They stopped both trivial answers
before they ran, stopped every weak skill at the dev gate, most after 2 to 4 seeds, and accepted the three skills that
pass 20 of 20 new seeds.

## What it can do for a new skill

Nothing in the loop is specific to one task. A new task needs a problem page in `factory/corpus/tasks/`, one line in the
gate table in `gated/gates.py` (its parameters and tolerance), and a prepare and check for it on the bench. The writer
then starts from the same notes on AutoScript and on measurement, and the same gates decide.

## Running it

Needs a Mac with the Microscopy Hackathon 3 desktop app installed (it provides EDMORE's twin and a Python with the
AutoScript client), Python 3.12, and for `build` an Anthropic API key in `ANTHROPIC_API_KEY` or in `factory/.env`.

```bash
factory/setup.sh                                   # links the twin, fetches the organisers' bench, makes .venv
factory/.venv/bin/python factory/tests/test_factory.py
factory/.venv/bin/python factory/run.py lint       # is the corpus free of leaks?

# free: put any skill through the gates on the twin (10 to 25 minutes)
factory/.venv/bin/python factory/run.py check skills/generated/tem_autofocus.py --task tem_autofocus

# paid: write a skill; stops at the cap, checked before every call
factory/.venv/bin/python factory/run.py build raster_count --model opus --effort high --max-rounds 4 --cap 5
```

`build` saves an accepted skill as `<out>/<task>/<task>.py` and anything else as `<task>__not_accepted.py`, so a failed
skill cannot be mistaken for a hand-in. A writer call costs about $0.15 to $0.45 with Opus 5.5 at high effort and about
$1.30 to $3.40 with Fable 5.2 at xhigh.

To score the hand-in with the organisers' own command, from their `MLM3_Challenges` checkout:
`python -m mlm3.skills <path to skills/handin> --seeds 20 --first-seed 320`, run with EDMORE's Python.

## Limits

- Autofocus and eucentric height come from an earlier version of this factory, whose prompts still held hidden values.
  We kept them because they pass seeds that no run had used. The factory in this folder builds without hidden values,
  and its autofocus skill is in `skills/generated/`. It is slower than the hand-in one, so it is not in the hand-in.
- Raster count is the counter the evolutionary search found, with frame averaging added by hand. It reaches the usable
  level: 18 or more of 20 seeds at every gate, with an error of 4 to 9%, about the error of always answering 225.
- Autofocus and eucentric height were scored with the organisers' command on seeds 320–339; raster count with the
  organisers' check on its final gate, after the other two skills. In the organisers' run on 660–679 it ran after all
  20 eucentric seeds and counted about twice the true number, so its gates should replay the whole earlier sequence.
- The eucentric height skill in `skills/handin/` restores the beam shift, intensity and magnification when it fails;
  the one in `skills/handin_two_skill/` does not. On seeds where it succeeds, the two behave the same.
- Passing 18 of 20 seeds does not prove a 90% success rate. Everything ran on the twin.
