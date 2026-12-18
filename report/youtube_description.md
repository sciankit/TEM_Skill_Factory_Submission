TEM Skill Factory: Claude writes microscope skills, and test gates keep only the ones that pass

Our entry to Microscopy Hackathon 3, challenge 3.13 (AI Skill Factory), by Ankit Bansal and Prajakta Prabhune.

Claude writes each skill for a transmission electron microscope as one short Python file. Plain code then tests it on the digital twin of a Talos F200X, in the order the organisers run the tasks. When a test fails, a second Claude call explains why in words, with every hidden number removed, and the next attempt repairs the best one so far. A lesson stays in the writer's notes only if it helped.

Autofocus and eucentric height pass 78 of 80 seeds that no run had used, and the two-skill folder scores 0.341 with the organisers' command. With no hidden values in its prompts, the factory's first autofocus draft passed 60 of 60 unused seeds.

Chapters
0:00 Who we are
0:12 The challenge
0:27 The factory loop
0:55 Ideas we built on
1:15 Results
1:40 What comes next

Code, skills and the two-page report
https://github.com/sciankit/TEM_Skill_Factory_Submission

Built on
Reflexion (Shinn et al. 2023), Self-Refine (Madaan et al. 2023), FunSearch (Romera-Paredes et al., Nature 2024), AlphaEvolve (Novikov et al. 2025), Voyager (Wang et al. 2023), and Kapoor and Narayanan (2023) on leakage. The twin and the scoring bench come from the hackathon organisers. Claude was called through Pydantic AI.
