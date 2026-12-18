# TEM Skill Factory

Microscopy Hackathon 3, Challenge 3.13 (AI Skill Factory). Ankit Bansal and Prajakta Prabhune, December 2026.

Claude writes each microscope skill as one short Python file. Plain code decides whether to keep it: every skill climbs
test gates on the digital twin of a Talos F200X, in the order the organisers run the tasks, and a second Claude call
explains each failure so the next version can fix it. The skills that come out contain no LLM and drive the microscope
through AutoScript calls only.

## Results

| | Result |
|---|---|
| Hand-in folder (`skills/handin/`) | challenge score **0.341** with the organisers' command (seeds 320–339) |
| Autofocus, hand-in | 20 of 20 seeds, 5.0 s, task score 0.984; ends 6 nm from focus on average against a 50 nm limit |
| Eucentric height, hand-in | 18 of 20 seeds, 75.5 s, task score 0.719; 20 of 20 on seeds 200–219 |
| Autofocus written by this factory (`skills/generated/`) | first draft, accepted; **60 of 60** seeds (40 never used before), 12.0 s on the last 20, task score 0.961 |
| The gates, tested on 11 skills of known quality | stopped all 8 weak or trivial skills, accepted all 3 good ones |
| Cost of a failed new attempt | stopped after its first 3 seeds, 2 to 5 minutes of twin time |

Seeds 200–219 and 320–339 were never used while the skills were developed. The full write-up is in
`report/tem_skill_factory_report.pdf` (two pages), with the slides in `report/tem_skill_factory_slides.pptx`.

## What is in this folder

```
README.md
report/
  tem_skill_factory_report.pdf     two-page report (also .docx)
  tem_skill_factory_slides.pptx    six slides with a speaker script in the notes
skills/
  handin/                          the skills to score: tem_autofocus.py, eucentric_height.py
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
| dev | 20 seeds in order on one twin, after the skills that run before this one on the organisers' bench | the third miss |
| confirm | 20 seeds that nobody has used, a new block each time | the third miss |
| final | 20 more unused seeds, only to report the rate | never |

A skill is accepted with at least 18 of 20 at dev and at confirm. A counting skill must also be closer to the truth than
the constant answer 225, because a constant passes the organisers' check on its own.

**No answer reaches the writer.** The writer never sees the twin's hidden state. Before each paid run a lint checks the
corpus for hidden values recorded by the gates and for words that point at answers. Code removes every number in the
diagnoser's advice that the skill could not have measured itself, so the writer learns each result in words ("far
outside the tolerance, and worse than where it began").

**It learns only what helps.** A repair starts from the best attempt so far, and two repairs without progress start a
different method. A lesson enters the corpus on trial and stays only if the repair that used it got further at the gates.

## Why the gates matter

The organisers run all five skills on one microscope, one after another, so each skill starts where the one before it
stopped. Two raster-count skills from our earlier factory passed 18 and 17 of 20 new seeds when run alone and 0 of 20
after the autofocus and eucentric skills. The eucentric skill leaves the beam compact, so the raster skill focused on
dark frames. The dev gate here runs every skill in that order, and it stopped both within their first four seeds.

We tested the gates on 11 skills whose quality we already knew from unused seeds. They stopped both trivial answers
before they ran, stopped the weak raster and eucentric skills at the dev gate, and accepted the three skills that pass
20 of 20 new seeds.

## What it can do for a new skill

Nothing in the loop is specific to one task. A new task needs a problem page in `factory/corpus/tasks/`, one line in the
gate table in `gated/gates.py` (its parameters and tolerance), and a prepare and check for it on the bench. The writer
then starts from the same notes on AutoScript and on measurement, and the same gates decide.

For two of the five tasks we found no route on this bench, and the factory refuses to spend money on them unless told
to. In C2 aperture centring the beam walks with intensity for two reasons that look the same in an image, so zeroing the
walk leaves 0.29 against the 0.01 required. In particle finding the stage readout lies 190 to 670 nm from the true
position, and a hit must land within 10 to 65 nm.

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

- The two hand-in skills come from an earlier version of this factory, whose prompts still held hidden values. We kept
  them because they pass seeds that no run had used. The factory in this folder builds without hidden values, and its
  autofocus skill is in `skills/generated/`. It is slower than the hand-in one, so it is not in the hand-in.
- Passing 18 of 20 seeds does not prove a 90% success rate.
- Everything ran on the twin. A run on a real Talos is the next step.
