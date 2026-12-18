# Video script (1 min 50 s)

One slide per block, read at about 140 words a minute (264 words). The same text is in the slide notes.

**Slide 1, 0:00 to 0:12**

We are Ankit Bansal and Prajakta Prabhune. For challenge 3.13 we built a factory in which Claude writes microscope skills, and plain code decides which ones to keep.

**Slide 2, 0:12 to 0:27**

There are five TEM tasks, from autofocus to counting particles. Each skill is one Python file with no LLM inside. All skills run on one microscope, one after another, and are scored on success and time.

**Slide 3, 0:27 to 0:55**

The factory is one loop, built as a Pydantic Graph. Claude writes a skill from a corpus of AutoScript and instrument notes. Code tests it at four gates on the twin, in the organisers' order. When a gate fails, a second Claude call explains why, in words only. The next attempt repairs the best one so far, and a lesson stays in the corpus only if it helped.

**Slide 4, 0:55 to 1:15**

Each part comes from proven work. Feedback in words follows Reflexion and Self-Refine. Keeping and repairing the best program follows FunSearch and AlphaEvolve, and so does testing cheaply first. Skills as code follow Voyager, and a leak check keeps every hidden value away from the writer.

**Slide 5, 1:15 to 1:40**

We hand in three skills: autofocus, eucentric height and raster count. Each passes at least 38 of 40 seeds that no run had used. With no hidden values in its prompts, the factory's first autofocus draft passed 60 of 60 unused seeds. And on 11 skills of known quality, the gates kept all three good ones and stopped every weak one.

**Slide 6, 1:40 to 1:50**

A new task needs only a problem page and one line in the gate table. The code and the skills are on GitHub. Thank you.
