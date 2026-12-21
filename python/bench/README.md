# Token benchmark

Proves (or disproves) the JARVIS Bot USP: **the same task for fewer tokens.** It runs 20 everyday requests through two designs and compares tokens, cost and whether the job actually got done.

| Mode | What it is |
|---|---|
| `naive` | One model (`LLM_MODEL`) with every tool in a single agent loop. The "one big model does everything" design. |
| `tasks` | The background task runner: the big model plans once; steps run on `LLM_SMALL_MODEL` or as a tool with no model. |

Each case runs against fresh in-memory notes, reminders and memory (no database needed). Approvals are granted automatically, since this measures tokens, not the approval flow. Tokens come from the same meter the product uses, so numbers match what `llm_usage` would record.

## Run it

```bash
cd python
python -m jarvis_ai.bench --stub                  # free dry run, estimated tokens
python -m jarvis_ai.bench --label baseline        # real run on the models in ../.env
python -m jarvis_ai.bench --only calculator,rem-set --modes tasks
```

Real runs spend tokens: about 20 naive runs plus 20 task runs. On gpt-4o-mini that's a few rupees.

Results are written to `bench/results/<date>-<label>.json` and printed as a table. Commit the ones you want to compare against (the plan asks for `baseline`, then one after each token-saving change).

## Reading a result

- `summary.<mode>`: totals across cases: `tokens`, `cost_usd`, `calls`, `passed` (of `cases`).
- `summary.tasks_vs_naive.token_change_pct`: negative means the task runner used fewer tokens.
- `cases[]`: per case and mode: tokens, cost, the answer, each check's result, and for `tasks` the steps it planned (`tier` is `big`, `small` or `none`).
- `meta`: git commit, models, date. `estimated_tokens: true` means a `--stub` run; ignore its numbers.

A saving only counts if `passed` holds up too: fewer tokens with fewer jobs done is not a win.

## Cases

`../jarvis_ai/bench/cases.json`. Don't change an existing case's request or checks once results exist; add a new case instead, or old results stop being comparable.
