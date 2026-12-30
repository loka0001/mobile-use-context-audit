# Cortex context fixes for mobile-use

[![ci](https://github.com/loka0001/mobile-use-context-audit/actions/workflows/ci.yml/badge.svg)](https://github.com/loka0001/mobile-use-context-audit/actions/workflows/ci.yml)

![Tests reproducing the bugs on the released package, then passing with the patch](docs/screenshot.png)

An independent audit of [minitap-ai/mobile-use](https://github.com/minitap-ai/mobile-use), not affiliated with Minitap.

Two bugs in what the Cortex agent sends to the model, and a lossless change that cuts the UI hierarchy it sends by 64%. Measured on 608 real screens from 89 Android apps.

Checked against `minitap-mobile-use` 4.0.0 from PyPI and `main` at `da43d20` (8 Dec 2026). The patch is three files, +42 / −13 lines.

| | Today | With the patch |
|---|---|---|
| Focused app in the Cortex prompt | never | always |
| App-lock check reads | the oldest 25 thoughts | the newest 25 |
| UI hierarchy tokens, median screen | 21,624 | 7,662 |
| UI hierarchy tokens, 90th percentile | 45,592 | 16,550 |
| Largest screen in the sample | 208,583 | 80,592 |
| mobile-use's own tests | 34 passed | 34 passed |

## 1. Cortex never sees the focused app

`agents/cortex/cortex.py` builds the device message with chained conditional expressions:

```python
content="Here are my device info:\n"
+ self.ctx.device.to_str()
+ f"Device date: {state.device_date}\n"
if state.device_date
else "" + f"Focused app info: {state.focused_app_info}\n"
if state.focused_app_info
else ""
```

A conditional expression binds more loosely than `+`, so Python reads this as `(info + date) if date else (app if app else "")`. The Contextor sets a device date on every step, so the focused-app line is always dropped. When no date is available, the device info disappears instead, and with neither value the model gets an empty message.

The foreground package is exactly what Cortex needs when the agent has drifted into the wrong app. `tests/test_cortex_context.py` runs the real `CortexNode` with a recording fake model and shows all three cases.

## 2. App-lock decisions read the oldest thoughts

`agents/contextor/contextor.py` passes `agents_thoughts[:MAX_AGENTS_THOUGHTS]` to the model when an app-lock violation is detected. That is the first 25 thoughts of the run. From step 26 onward, the decision to relaunch the locked app is made without any of the recent context. The fix is `[-MAX_AGENTS_THOUGHTS:]`.

## 3. The UI hierarchy is the largest part of every Cortex call

Cortex sends `json.dumps(hierarchy, indent=2)` on every step. Each element carries 22 attributes, and in this sample 56% of all attribute values are `"false"` or empty. Indentation and default values make up most of the tokens.

`tokens.py` runs each screen through mobile-use's own parser (`_parse_hierarchy_xml_to_elements`) and counts `o200k_base` tokens, the tokenizer of the default Cortex model (`gpt-5` in `llm-config.defaults.jsonc`):

| Serialization | Median | Mean | p90 | Total, 608 screens | Saving |
|---|---:|---:|---:|---:|---:|
| Current, `indent=2` | 21,624 | 24,961 | 45,592 | 15.18 M | |
| Compact JSON | 13,678 | 15,883 | 29,152 | 9.66 M | 36.4% |
| Compact, defaults omitted | 7,662 | 8,867 | 16,550 | 5.39 M | 64.5% |

Omitting defaults is lossless. Every screen is expanded back and compared with the original before it is counted, and the prompt tells the model that missing attributes are false or empty.

Large screens matter more than the median suggests. 36 of the 608 screens (6%) are over 50,000 tokens today and 1 is after the change. One Google Play Books screen is 208,583 tokens. That is more than a standard 200k context window, the size used by `claude-sonnet-4-6` in the Anthropic preset, so on that preset the call cannot succeed today. With the patch it is 80,592.

### What it is worth

These are estimates, and the assumptions are stated so they can be swapped for real traffic numbers.

- The mean saving is 16,093 input tokens per Cortex call.
- At $1.25 per million input tokens (gpt-5 list price), that is about **$20 per 1,000 Cortex calls**.
- AndroidControl episodes average 6.6 screens. With at least one Cortex call per screen, that is at least **$0.13 per task**, or about **$13,000 per 100,000 tasks**, before counting retries and replans.
- Fewer input tokens also means less prefill time on every step. That was not measured here.

## The patch

`fix.patch` applies to `main` with `git apply fix.patch`. It changes:

- `cortex.py`: builds the device message with plain `if` statements, and sends the hierarchy through `format_ui_hierarchy`.
- `contextor.py`: reads the newest 25 thoughts.
- `utils/ui_hierarchy.py`: adds `format_ui_hierarchy`, which writes compact JSON without default values.

mobile-use's test suite gives 34 passed, 1 skipped before and after the change. Four `idb` tests error in both cases because they need an iOS simulator.

## One more thing worth a look

Cortex appends every past thought to every call (`for thought in state.agents_thoughts`), and the list is never trimmed, so input grows linearly with the step count. The step-specific parts of the system prompt (subgoal plan, current subgoal, executor feedback) come before that history. That ordering stops provider prompt caching from covering the history, which is the part that grows. Moving the volatile block after the history, or summarizing older thoughts, would help long runs. This is not part of the patch, because it changes prompting and deserves an eval.

## Reproduce

Python 3.12. No device or API key is needed.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

# 1. Real screens: the first 300 MB of AndroidControl shard 0 (92 episodes, 608 screens)
curl -r 0-314572799 -o shard0.part \
  https://storage.googleapis.com/gresearch/android_control/android_control-00000-of-00020
python screens/fetch_protos.py proto/          # android_env accessibility protos + compile
python screens/convert.py shard0.part proto/ screens/xml

# 2. Token counts
python tokens.py screens/xml

# 3. The bugs, against the released package
pytest tests/test_cortex_context.py

# 4. The fix
git clone https://github.com/minitap-ai/mobile-use && (cd mobile-use && git apply ../fix.patch)
PYTHONPATH=mobile-use:tests pytest tests/test_fixed.py
```

`results/tokens.json` has the per-screen counts from the run above.

## About the data

AndroidControl is a Google Research dataset of real app sessions recorded as accessibility trees. `screens/convert.py` writes each tree in the XML format `uiautomator2.dump_hierarchy()` produces, which is built from the same accessibility nodes, and keeps only nodes visible to the user. A live dump also includes some off-screen nodes, so these counts are on the low side. `tests/fixtures/real_screen.xml` is one converted screen from the dataset.

## License

[MIT](LICENSE) for this repository. `fix.patch` changes mobile-use code, which is Apache-2.0. The AndroidControl sample screen keeps its dataset license.
