# What a skill is

One Python file, run without any LLM on seeds nobody has seen:

```python
SKILL = {"name": "<task>", "task": "<task>", "instrument": "TEM", "description": "...", "parameters": {...}}
def run(microscope, **params) -> dict: ...
```

- `microscope` is a connected AutoScript TemMicroscopeClient. Use vendor AutoScript calls and plain Python only.
- Imports allowed: math, time, numpy, scipy, `autoscript_tem_microscope_client.structures` and `.enumerations`.
- Refused before running: any other import, attributes or names starting with `_`, eval, exec, open, globals, getattr with
  a computed name, assigning to a module's attribute, and the names service, configuration, get_value, set_value,
  metrics, randomize.
- Never import another skill file. Copy the function you need.

# How it is scored

- Task score = success rate / (1 + mean seconds / 300). 30 s gives 0.91, 60 s 0.83, 120 s 0.71. A failed seed scores 0,
  so 10 s spent on a check that saves one seed in 20 pays for itself.
- All seeds of a task run on one microscope, one after another, with no reset, after the skills for earlier tasks.
  Between seeds only the specimen, stage x/y and magnification are set again. Intensity, beam shift and tilt,
  apertures, defocus and stage z stay as the last run left them.

# Rules for the method

- Measure the answer. A correction must also be measured at run time; a fixed factor or offset that happens to fit a few
  seeds is a bug.
- Set absolute values, never "a bit more than now", or put back what you changed.
- If a measurement is not valid (dark frame, flat curve, minimum at the edge), do not act on it. Leave the
  microscope where it was and raise an error: a wrong move also ruins every seed that follows.
- One method, as short as it can be. No logging, no retries around an unexplained failure.
