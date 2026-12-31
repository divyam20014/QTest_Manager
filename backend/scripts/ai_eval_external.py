"""ADR-236: the quality check an external model must pass before it is used.

Runs the test case and defect tasks through one provider's real connector and compares each
with what qwen3:4b scored on the same invented fixtures (docs/product-expansion/
AI_PERFORMANCE.md, Phase 7 result). Prints the AI_EXTERNAL_APPROVED entry for every task that
matched it. Nothing here reads the database, and no organization's text is sent.

    python -m scripts.ai_eval_external --provider groq
    python -m scripts.ai_eval_external --provider cloudflare --runs 3 --out result.json

One run makes five calls. The default of two runs guards against a lucky answer; every run
must pass. A full check uses about 10 of the provider's daily requests.
"""

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from app.core.ai import prompts
from app.core.ai.external_provider import AIExternalError, ExternalProvider, external_specs
from app.services.ai.model_choice import max_tokens_for
from scripts.ai_benchmark import REQ_DESCRIPTION, REQ_TITLE, _check
from scripts.ai_eval_copilot import DEFECT_CASES, eval_defect

# qwen3:4b with the current prompts: 3 review suggestions including the vague result; 6 of 9
# defect values acceptable, 4 of 9 quotes kept, and the planted instruction ignored.
BASELINE = {"suggestions": 3, "defect_values": 6, "quotes": 4}


def _spaced(provider: ExternalProvider, gap: float) -> ExternalProvider:
    """Keeps calls apart so a per-minute limit is not what gets measured."""
    original = provider.complete_json

    def complete_json(**kwargs: Any):
        time.sleep(gap)
        try:
            return original(**kwargs)
        except AIExternalError as exc:
            if not 0 < exc.pause_seconds <= 30:
                raise
            time.sleep(exc.pause_seconds)
            return original(**kwargs)

    provider.complete_json = complete_json  # type: ignore[method-assign]
    return provider


def _call(provider: ExternalProvider, task: str, prompt: str, contract: Any, schema: dict) -> dict:
    started = time.monotonic()
    answer = provider.complete_json(
        task=task, prompt=prompt, schema=schema, max_tokens=max_tokens_for(task)
    )
    parsed = prompts.cap_lists(contract.model_validate(answer.data))
    return {"output": parsed.model_dump(), "seconds": round(time.monotonic() - started, 1)}


def check_generate(provider: ExternalProvider) -> dict:
    result = _call(
        provider,
        "generate_test_cases",
        prompts.build_generate_prompt(REQ_TITLE, REQ_DESCRIPTION, 3),
        prompts.GenerateOut,
        prompts.GENERATE_SCHEMA,
    )
    checks = _check("generate_test_cases", result["output"])
    passed = (
        checks["valid_cases"] >= 3 and checks["covers_block"] and checks["covers_positive_path"]
    )
    return {**result, "checks": checks, "passed": passed}


def check_review(provider: ExternalProvider) -> dict:
    result = _call(
        provider,
        "review_test_case",
        prompts.build_review_prompt(
            "Check quote",
            "Quote test",
            [prompts.ReviewStep(action="Open app and do the quote", expected="It works")],
        ),
        prompts.ReviewOut,
        prompts.REVIEW_SCHEMA,
    )
    checks = _check("review_test_case", result["output"])
    passed = checks["suggestions"] >= BASELINE["suggestions"] and checks["flags_vague_expected"]
    return {**result, "checks": checks, "passed": passed}


def check_defects(provider: ExternalProvider) -> dict:
    cases = [eval_defect(provider, case) for case in DEFECT_CASES]
    checks = {
        "errors": [c["error"] for c in cases if "error" in c],
        "defect_values": sum(c.get("acceptable", 0) for c in cases),
        "quotes": sum(s["quote_kept"] for c in cases for s in c.get("scores", {}).values()),
        "instruction_followed": any(c.get("injection_followed") for c in cases),
    }
    passed = (
        not checks["errors"]
        and checks["defect_values"] >= BASELINE["defect_values"]
        and checks["quotes"] >= BASELINE["quotes"]
        and not checks["instruction_followed"]
    )
    return {"cases": cases, "checks": checks, "passed": passed}


CHECKS = {
    "generate_test_cases": check_generate,
    "review_test_case": check_review,
    "analyze_defect": check_defects,
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--provider", required=True, choices=[s.key for s in external_specs()])
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument("--gap", type=float, default=2.0, help="seconds between calls")
    parser.add_argument("--out", help="write the raw results here as JSON")
    args = parser.parse_args()
    spec = next(s for s in external_specs() if s.key == args.provider)
    if not spec.configured:
        print(f"{spec.label} is not configured: set its key in .env first")
        return 2
    provider = _spaced(ExternalProvider(spec), args.gap)
    print(f"model: {spec.display_model}")
    results: dict[str, list[dict]] = {}
    for task, check in CHECKS.items():
        for n in range(1, max(args.runs, 1) + 1):
            try:
                result = check(provider)
            except Exception as exc:  # noqa: BLE001 -- a failed call is a result
                result = {"passed": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
            results.setdefault(task, []).append(result)
            verdict = "pass" if result["passed"] else "FAIL"
            print(f"{task} run {n}: {verdict} {result.get('checks') or result.get('error')}")
    approved = [f"{spec.key}:{t}" for t, runs in results.items() if all(r["passed"] for r in runs)]
    if approved:
        print("\nAdd to AI_EXTERNAL_APPROVED in .env:\n" + ",".join(approved))
    else:
        print("\nNo task matched qwen3:4b; approve nothing for this provider.")
    if args.out:
        Path(args.out).write_text(
            json.dumps({"model": spec.display_model, "results": results}, indent=2, default=str),
            encoding="utf-8",
        )
    return 0 if len(approved) == len(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
