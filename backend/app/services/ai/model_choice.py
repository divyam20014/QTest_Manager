"""Which model a capability's calls go to (ADR-235).

A capability marked `model_tier = "fast"` in its agent file runs on `local_ai_fast_model`
when one is configured; everything else, and everything when it is empty, runs on
`local_ai_model`. The gateway falls back to the standard model if the fast one is not
installed (app/services/ai/runtime.py)."""

from app.core.config import get_settings
from app.services.ai.registry import CapabilityDef

# Answer budget (Ollama num_predict) per model task, in tokens: the largest answer measured
# on the eval fixtures plus about 30%, rounded up to 50 (docs/product-expansion/
# AI_PERFORMANCE.md, Phase 7 baseline). A model stops when its answer is complete, so a
# budget does not slow normal answers; it stops runaway ones. An answer cut off by its budget
# is retried once with double the budget (runtime.call_model). Owner-approved 2026-12-29.
TASK_MAX_TOKENS: dict[str, int] = {
    # Up to 3 cases; 568 measured. Kept roomy: case count and step count vary.
    "generate_test_cases": 1000,
    "review_test_case": 200,
    # Per linked test case; the call adds 100 for the wrapper.
    "analyze_requirement_change": 60,
    "assistant_query": 300,
    "suggest_root_cause": 200,
    "analyze_defect": 300,
    "qa_status_report": 250,
    # Not measured separately yet (the eval does not record its tokens): today's value.
    "domain_check": 600,
    "answer_domain_question": 200,
    "find_document_fields": 450,
    "explain_premium": 200,
    # 699 measured with the lean prompts (394 before); real BRD batches can hold more.
    "extract_requirements": 950,
}


def max_tokens_for(task: str) -> int:
    """The answer budget for a model task. A task missing from the table is a bug."""
    return TASK_MAX_TOKENS[task]


def model_for(cap: CapabilityDef) -> str:
    settings = get_settings()
    if cap.model_tier == "fast" and settings.local_ai_fast_model:
        return settings.local_ai_fast_model
    return settings.local_ai_model
