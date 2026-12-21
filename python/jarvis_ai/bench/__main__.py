"""Run the token benchmark.

    python -m jarvis_ai.bench                         # both designs, all 20 cases, real models from .env
    python -m jarvis_ai.bench --stub                  # free dry run: stub model, estimated tokens
    python -m jarvis_ai.bench --only calculator,rem-set --modes tasks
    python -m jarvis_ai.bench --label baseline        # writes bench/results/<date>-baseline.json

Real runs spend tokens on LLM_MODEL (naive + planner) and LLM_SMALL_MODEL (task steps).
"""

import argparse
import asyncio
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from jarvis_ai.bench.harness import MODES, TIMEZONE, load_cases, report, run_case, summarize, table
from jarvis_ai.bench.stub import EstimatingStub
from jarvis_ai.config.settings import Settings
from jarvis_ai.llm.factory import create_llm_provider
from jarvis_ai.observability.usage_meter import InMemoryUsageMeter
from jarvis_ai.tasks import step_llm_for

RESULTS_DIR = Path(__file__).resolve().parents[2] / "bench" / "results"


def _git_sha() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return None


async def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m jarvis_ai.bench", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modes", default=",".join(MODES), help="naive,tasks (default both)")
    ap.add_argument("--only", default="", help="comma-separated case ids or groups")
    ap.add_argument("--label", default="", help="name for the results file, e.g. baseline")
    ap.add_argument("--out", default="", help="results path (default bench/results/<date>-<label>.json)")
    ap.add_argument("--stub", action="store_true", help="use a free stub model with estimated tokens")
    args = ap.parse_args(argv)

    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    bad = [m for m in modes if m not in MODES]
    if bad:
        ap.error(f"unknown mode(s): {', '.join(bad)}")
    cases = load_cases([x.strip() for x in args.only.split(",") if x.strip()] or None)
    if not cases:
        ap.error("no cases match --only")

    meter = InMemoryUsageMeter()
    if args.stub:
        big, small = EstimatingStub("stub-big"), EstimatingStub("stub-small")
        big.meter = small.meter = meter
        provider = "stub"
    else:
        settings = Settings()
        big = create_llm_provider(settings, meter)
        small = step_llm_for(settings, big, meter)
        provider = settings.llm_provider
        if provider == "stub":
            print("LLM_PROVIDER is stub. Use --stub for a dry run, or set a real provider in .env.", file=sys.stderr)

    started = datetime.now(timezone.utc)
    run_tag = started.strftime("%H%M%S")
    print(f"Running {len(cases)} cases x {', '.join(modes)} on {provider}: big={big.model} small={small.model}", flush=True)
    results = []
    for case in cases:
        for mode in modes:
            r = await run_case(case, mode, big, small, meter, run_tag)
            results.append(r)
            mark = "pass" if r.passed else "FAIL"
            print(f"  {mode:<6} {case['id']:<24} {r.tokens:>7} tokens  {mark}{'  ' + r.error if r.error else ''}", flush=True)

    meta = {
        "label": args.label or None,
        "started_at": started.isoformat(),
        "git_sha": _git_sha(),
        "provider": provider,
        "big_model": big.model,
        "small_model": small.model,
        "estimated_tokens": bool(args.stub),
        "timezone": TIMEZONE,
        "modes": modes,
        "case_ids": [c["id"] for c in cases],
    }
    data = report(results, meta)
    out = Path(args.out) if args.out else RESULTS_DIR / f"{started:%Y-%m-%d}-{args.label or ('stub' if args.stub else big.model)}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2, default=str) + "\n")

    print()
    print(table(results))
    print()
    print(json.dumps(summarize(results), indent=2))
    print(f"\nSaved {out}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
