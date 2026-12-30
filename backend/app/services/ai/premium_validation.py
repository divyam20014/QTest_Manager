"""Insurance Premium Validation agent (ADR-232): reconciliation and insurer comparison.

Every number is code. The expected premium comes from the approved premium plan
(`premium.calculate`); actual amounts come from what the user gave for each stage, or from
a document read by label (`insurance_fields`). Statuses, the conclusion and the follow-up
checks are decided here. The model is asked only to explain a table that is already final,
and an explanation that mentions an amount not in that table is dropped.
"""

import re
from datetime import date
from decimal import Decimal
from typing import Any

from app.core.ai import prompts
from app.core.audit import record_audit_event
from app.core.errors import ConflictError
from app.services.ai import insurance_fields
from app.services.ai.model_choice import max_tokens_for
from app.services.ai.premium import COMPONENT_LABELS, money, to_decimal
from app.services.ai.runtime import RunContext

STAGE_ORDER = ("quotation", "proposal", "policy", "ledger")
STAGE_LABELS = {
    "quotation": "Quotation",
    "proposal": "Proposal",
    "policy": "Policy",
    "ledger": "Financial ledger",
}
LINE_COMPONENTS = ("od", "tp", "pa_cpa", "addon", "discount", "ncb", "gst", "other")
SUBTRACTED = ("discount", "ncb")  # shown as positive amounts, taken off the total
# Document fields that give a stage's premium lines (insurance_fields keys).
DOCUMENT_LINES = {
    "premium.od": "od",
    "premium.tp": "tp",
    "premium.pa_cpa": "pa_cpa",
    "premium.addons": "addon",
    "premium.discount": "discount",
    "premium.ncb": "ncb",
    "premium.gst": "gst",
}
PROBLEM_STATUSES = ("mismatch", "missing", "unexpected")


def _status(ctx: RunContext) -> str:
    return "completed_with_warnings" if ctx.warnings else "completed"


def _audit(ctx: RunContext, action: str, **meta: Any) -> None:
    ctx.tenant_context()
    record_audit_event(
        ctx.db,
        tenant_id=ctx.actor.tenant_id,
        user_id=ctx.actor.user_id,
        action=action,
        entity_type="user",
        entity_id=ctx.actor.user_id,
        metadata={**meta, "execution_id": str(ctx.execution.id)},
    )
    ctx.commit()


# --- stages --------------------------------------------------------------------------------


def _stage_from_document(ctx: RunContext, stage: dict) -> dict:
    """A stage's lines read from a document by label. An amount found twice with different
    values is left out, with a warning: never pick one."""
    doc = ctx.use_tool("read_document_fields", source_id=stage["source_id"])
    lines: list[dict] = []
    source = {"source_id": str(doc.source_id), "title": doc.title, "pages": {}}
    for key, component in DOCUMENT_LINES.items():
        values = [f for f in doc.found.get(key, []) if f.value is not None]
        distinct = {f.value for f in values}
        if len(distinct) > 1:
            ctx.warnings.append(
                f"{STAGE_LABELS[stage['stage']]}: {insurance_fields.BY_KEY[key].label} appears "
                f"with {len(distinct)} different amounts in '{doc.title}'; it was left out."
            )
            continue
        if values:
            lines.append(
                {
                    "component": component,
                    "label": insurance_fields.BY_KEY[key].label,
                    "amount": money(values[0].value),
                }
            )
            source["pages"][component] = values[0].page
    totals = {f.value for f in doc.found.get("premium.total", []) if f.value is not None}
    total = money(next(iter(totals))) if len(totals) == 1 else None
    if len(totals) > 1:
        ctx.warnings.append(
            f"{STAGE_LABELS[stage['stage']]}: the total premium appears with {len(totals)} "
            f"different amounts in '{doc.title}'; it was left out."
        )
    if doc.text.unreadable_pages:
        pages = ", ".join(map(str, doc.text.unreadable_pages))
        ctx.warnings.append(
            f"'{doc.title}' has unreadable pages ({pages}); amounts on them could not be read."
        )
    return {**stage, "lines": lines, "total": total, "document": source}


def _amounts(lines: list[dict]) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {}
    for line in lines:
        amount = to_decimal(line["amount"])
        assert amount is not None  # validated by the request schema
        out[line["component"]] = out.get(line["component"], Decimal(0)) + amount
    return out


def _sum_of_lines(amounts: dict[str, Decimal]) -> Decimal:
    return sum(
        (-v if c in SUBTRACTED else v for c, v in amounts.items()),
        Decimal(0),
    )


def _stage_issues(stage: dict, amounts: dict[str, Decimal], tolerance: Decimal) -> list[dict]:
    issues: list[dict] = []
    seen: dict[tuple[str, str], int] = {}
    for line in stage["lines"]:
        key = (line["component"], " ".join(line["label"].casefold().split()))
        seen[key] = seen.get(key, 0) + 1
    for (component, label), count in seen.items():
        if count > 1:
            issues.append(
                {
                    "kind": "duplicate_line",
                    "component": component,
                    "message": f"'{label}' is listed {count} times under "
                    f"{COMPONENT_LABELS[component]}.",
                }
            )
    stated = to_decimal(stage.get("total"))
    if stated is not None and amounts:
        computed = _sum_of_lines(amounts)
        diff = stated - computed
        if abs(diff) > tolerance:
            issues.append(
                {
                    "kind": "total_mismatch",
                    "component": "total",
                    "message": f"The stated total {money(stated)} is not the sum of the lines "
                    f"{money(computed)} (OD + TP + PA/CPA + add-ons + GST + other − discounts − "
                    f"NCB); difference {money(diff)}.",
                }
            )
    return issues


# --- comparison ----------------------------------------------------------------------------


def _compare(
    expected: Decimal | None,
    actual: Decimal | None,
    tolerance: Decimal,
    *,
    calculated: bool,
    applicable: bool,
) -> tuple[str, Decimal | None]:
    """(status, difference = actual − expected)."""
    if not calculated:
        return (
            ("unexpected", None) if actual not in (None, Decimal(0)) else ("not_applicable", None)
        )
    if expected is None:
        return "incomplete", None
    if actual is None:
        if expected == 0:
            return "not_applicable", None
        return "missing", None
    if not applicable and expected == 0 and actual != 0:
        return "unexpected", actual
    diff = actual - expected
    if diff == 0:
        return "match", diff
    if abs(diff) <= tolerance:
        return "rounding_difference", diff
    return "mismatch", diff


def _applicable(calc_json: dict) -> dict[str, bool]:
    out: dict[str, bool] = {}
    for step in calc_json["steps"]:
        component = step["component"]
        if component and component != "total":
            out[component] = out.get(component, False) or step["status"] != "not_applicable"
    return out


def expected_vs_actual(
    calc_json: dict, amounts: dict[str, Decimal], total: Decimal | None, tolerance: Decimal
) -> list[dict]:
    calculated = {k: to_decimal(v) for k, v in calc_json["components"].items()}
    applicable = _applicable(calc_json)
    rows = []
    # A stage that gives only a total (a ledger often does) is compared on the total alone.
    for component in LINE_COMPONENTS if amounts else ():
        if component not in calculated and component not in amounts:
            continue
        expected, actual = calculated.get(component), amounts.get(component)
        status, diff = _compare(
            expected,
            actual,
            tolerance,
            calculated=component in calculated,
            applicable=applicable.get(component, False),
        )
        rows.append(
            {
                "component": component,
                "label": COMPONENT_LABELS[component],
                "expected": money(expected),
                "actual": money(actual),
                "difference": money(diff),
                "status": status,
            }
        )
    expected_total = to_decimal(calc_json["total"])
    # No stated total: the lines are what the stage charges, so their sum is compared.
    total_label = COMPONENT_LABELS["total"]
    if total is None and amounts:
        total = _sum_of_lines(amounts)
        total_label += " (sum of the lines)"
    status, diff = _compare(
        expected_total,
        total,
        tolerance,
        calculated=True,
        applicable=True,
    )
    if status == "not_applicable":  # an expected total of 0 with none given
        status = "missing"
    rows.append(
        {
            "component": "total",
            "label": total_label,
            "expected": money(expected_total),
            "actual": money(total),
            "difference": money(diff),
            "status": status,
        }
    )
    return rows


def _lifecycle(stages: list[dict], tolerance: Decimal) -> list[dict]:
    out = []
    for before, after in zip(stages, stages[1:], strict=False):
        a_amounts, b_amounts = before["_amounts"], after["_amounts"]
        a_total, b_total = to_decimal(before.get("total")), to_decimal(after.get("total"))
        rows = []
        # Components are compared only when both stages give lines; totals always.
        both = bool(a_amounts) and bool(b_amounts)
        for component in (*LINE_COMPONENTS, "total") if both else ("total",):
            a = a_total if component == "total" else a_amounts.get(component)
            b = b_total if component == "total" else b_amounts.get(component)
            if a is None and b is None:
                continue
            if b is None:
                status, diff = "dropped", None
            elif a is None:
                status, diff = "added", None
            else:
                diff = b - a
                status = (
                    "unchanged"
                    if diff == 0
                    else "rounding_difference"
                    if abs(diff) <= tolerance
                    else "changed"
                )
            rows.append(
                {
                    "component": component,
                    "label": COMPONENT_LABELS[component],
                    "before": money(a),
                    "after": money(b),
                    "difference": money(diff),
                    "status": status,
                }
            )
        out.append({"from": before["stage"], "to": after["stage"], "rows": rows})
    return out


def _follow_ups(stages: list[dict], lifecycle: list[dict], missing_inputs: list[str]) -> list[str]:
    checks: list[str] = []
    if missing_inputs:
        checks.append(
            "Give the missing inputs (" + ", ".join(missing_inputs) + ") so the expected "
            "premium can be calculated."
        )
    for stage in stages:
        name = STAGE_LABELS[stage["stage"]]
        for row in stage["comparison"]:
            label = row["label"]
            if row["status"] == "mismatch":
                checks.append(
                    f"{name}: {label} is {row['actual']} but the approved plan gives "
                    f"{row['expected']} (difference {row['difference']}). Check the rate, "
                    "inputs and rounding the system used."
                )
            elif row["status"] == "missing":
                checks.append(f"{name}: {label} ({row['expected']} expected) is not shown.")
            elif row["status"] == "unexpected":
                checks.append(
                    f"{name}: {label} {row['actual']} is shown, but the plan does not charge "
                    "it for these inputs."
                )
        for issue in stage["issues"]:
            checks.append(f"{name}: {issue['message']}")
    for step in lifecycle:
        for row in step["rows"]:
            if row["status"] in ("changed", "dropped", "added"):
                checks.append(
                    f"{row['label']} {row['status']} between {STAGE_LABELS[step['from']]} and "
                    f"{STAGE_LABELS[step['to']]}"
                    + (f" (by {row['difference']})" if row["difference"] else "")
                    + ": confirm the change was intended."
                )
    return checks


def _table_text(plan: dict | None, stages: list[dict], lifecycle: list[dict]) -> str:
    lines = []
    if plan:
        lines.append(f"Plan: {plan['name']} version {plan['version']}")
    # Only what differs is listed: a shorter prompt is faster on CPU and leaves the model
    # fewer numbers to misuse. Matching components are named without their amounts.
    for stage in stages:
        lines.append(f"[{STAGE_LABELS[stage['stage']]}]")
        matching = []
        for row in stage["comparison"]:
            if row["status"] in ("match", "not_applicable"):
                matching.append(row["label"])
                continue
            lines.append(
                f"{row['label']}: expected {row['expected'] or '-'}, actual "
                f"{row['actual'] or '-'}, difference {row['difference'] or '-'}, {row['status']}"
            )
        if matching:
            lines.append("Matching: " + ", ".join(matching))
        for issue in stage["issues"]:
            lines.append(f"Issue: {issue['message']}")
    for step in lifecycle:
        lines.append(f"[{STAGE_LABELS[step['from']]} to {STAGE_LABELS[step['to']]}]")
        for row in step["rows"]:
            if row["status"] != "unchanged":
                lines.append(
                    f"{row['label']}: {row['before'] or '-'} to {row['after'] or '-'}, "
                    f"{row['status']}"
                )
    return "\n".join(lines)


_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> set[Decimal]:
    out = set()
    for raw in _NUMBER.findall(text):
        value = to_decimal(raw)
        if value is not None:
            out.add(value.normalize())
    return out


def explain(ctx: RunContext, subject: str, table: str) -> str | None:
    """The model's explanation of a computed table, or None. An explanation that mentions an
    amount not in the table is dropped: the model may not introduce numbers."""
    ctx.progress("Writing the explanation")
    answer = ctx.call_model(
        task="explain_premium",
        prompt=prompts.build_explanation_prompt(subject, table),
        contract=prompts.ExplanationOut,
        schema=prompts.EXPLANATION_SCHEMA,
        max_tokens=max_tokens_for("explain_premium"),
    )
    text = " ".join(answer.explanation.split())[:1200]
    invented = _numbers(text) - _numbers(table)
    if invented:
        ctx.warnings.append(
            "The AI explanation mentioned amounts that are not in the calculation, so it was "
            "left out."
        )
        return None
    return text or None


# --- capabilities --------------------------------------------------------------------------


def _as_of(value: Any) -> date:
    return date.fromisoformat(value) if value else date.today()


def validate_premium(ctx: RunContext) -> tuple[str, dict]:
    data = ctx.execution.input
    as_of = _as_of(data.get("as_of"))
    facts = data.get("facts") or {}
    tolerance = to_decimal(data.get("tolerance", "1.00")) or Decimal("1.00")

    ctx.progress("Finding the approved premium plan")
    chosen = ctx.use_tool(
        "find_premium_plan", plan_key=data.get("plan_key"), as_of=as_of, facts=facts
    )
    plan = chosen.describe()
    ctx.progress("Calculating the expected premium")
    calc = ctx.use_tool("calculate_premium", definition=chosen.version.definition, facts=facts)
    calc_json = calc.as_json()

    stages: list[dict] = []
    given = sorted(data.get("stages") or [], key=lambda s: STAGE_ORDER.index(s["stage"]))
    for raw in given:
        stage = _stage_from_document(ctx, raw) if raw.get("source_id") else dict(raw)
        amounts = _amounts(stage["lines"])
        total = to_decimal(stage.get("total"))
        stage["_amounts"] = amounts
        stage["issues"] = _stage_issues(stage, amounts, tolerance)
        stage["comparison"] = expected_vs_actual(calc_json, amounts, total, tolerance)
        stages.append(stage)
    lifecycle = _lifecycle(stages, tolerance)

    statuses = [row["status"] for s in stages for row in s["comparison"]]
    problems = (
        any(st in PROBLEM_STATUSES for st in statuses)
        or any(s["issues"] for s in stages)
        or any(r["status"] in ("changed", "dropped", "added") for x in lifecycle for r in x["rows"])
    )
    if calc.status == "incomplete":
        conclusion = "incomplete"
    elif problems:
        conclusion = "discrepancies_found"
    else:
        conclusion = "reconciled"
    follow_ups = _follow_ups(stages, lifecycle, calc.missing_inputs + calc.invalid_inputs)
    for stage in stages:
        stage.pop("_amounts", None)

    explanation = None
    if data.get("explain", True) and stages and conclusion != "reconciled":
        explanation = explain(ctx, "premium reconciliation", _table_text(plan, stages, lifecycle))

    counts: dict[str, int] = {}
    for st in statuses:
        counts[st] = counts.get(st, 0) + 1
    _audit(
        ctx,
        "ai.premium_validated",
        plan=plan["key"],
        plan_version=plan["version"],
        conclusion=conclusion,
        stages=len(stages),
        **counts,
    )
    return _status(ctx), {
        "as_of": as_of.isoformat(),
        "plan": plan,
        "calculation": calc_json,
        "stages": stages,
        "lifecycle": lifecycle,
        "conclusion": conclusion,
        "summary": counts,
        "follow_ups": follow_ups,
        "explanation": explanation,
        "tolerance": money(tolerance),
        **ctx.token_fields(),
    }


def compare_insurer_quotes(ctx: RunContext) -> tuple[str, dict]:
    data = ctx.execution.input
    as_of = _as_of(data.get("as_of"))
    facts = data.get("facts") or {}
    tolerance = to_decimal(data.get("tolerance", "1.00")) or Decimal("1.00")
    quotes_out: list[dict] = []
    for quote in data["quotes"]:
        amounts = _amounts(quote["lines"])
        stated = to_decimal(quote.get("total"))
        computed = _sum_of_lines(amounts)
        entry: dict[str, Any] = {
            "insurer": quote["insurer"],
            "amounts": {c: money(v) for c, v in amounts.items()},
            "total": money(stated if stated is not None else computed),
            "total_basis": "stated" if stated is not None else "sum_of_lines",
            "issues": _stage_issues({**quote, "stage": "quotation"}, amounts, tolerance),
            "plan": None,
            "comparison": None,
        }
        if quote.get("plan_key"):
            try:
                chosen = ctx.use_tool(
                    "find_premium_plan", plan_key=quote["plan_key"], as_of=as_of, facts=facts
                )
            except ConflictError as exc:
                ctx.warnings.append(f"{quote['insurer']}: {exc.message}")
            else:
                calc = ctx.use_tool(
                    "calculate_premium", definition=chosen.version.definition, facts=facts
                )
                entry["plan"] = chosen.describe()
                entry["comparison"] = expected_vs_actual(calc.as_json(), amounts, stated, tolerance)
        quotes_out.append(entry)

    components = [c for c in LINE_COMPONENTS if any(c in q["amounts"] for q in quotes_out)]
    matrix: list[dict[str, Any]] = []
    for component in [*components, "total"]:
        values = {
            q["insurer"]: to_decimal(
                q["total"] if component == "total" else q["amounts"].get(component)
            )
            for q in quotes_out
        }
        present: dict[str, Decimal] = {k: v for k, v in values.items() if v is not None}
        low = min(present.values()) if present else None
        high = max(present.values()) if present else None
        matrix.append(
            {
                "component": component,
                "label": COMPONENT_LABELS[component],
                "values": {k: money(v) for k, v in values.items()},
                "lowest": [k for k, v in present.items() if v == low],
                "highest": [k for k, v in present.items() if v == high],
                "spread": money(high - low) if high is not None and low is not None else None,
                "missing_from": [k for k, v in values.items() if v is None],
            }
        )
    totals: dict[str, Decimal] = {}
    for q in quotes_out:
        value = to_decimal(q["total"])
        assert value is not None  # a stated total or the sum of the lines
        totals[q["insurer"]] = value
    cheapest = min(totals.values())
    summary = {
        "lowest_total": [k for k, v in totals.items() if v == cheapest],
        "quotes": len(quotes_out),
        "quotes_with_issues": sum(1 for q in quotes_out if q["issues"]),
    }

    explanation = None
    if data.get("explain", True):
        table = "\n".join(
            f"{row['label']}: "
            + ", ".join(f"{k} {v or '-'}" for k, v in row["values"].items())
            + f"; spread {row['spread'] or '-'}"
            for row in matrix
        )
        explanation = explain(ctx, "insurer quote comparison", table)
    _audit(ctx, "ai.insurer_quotes_compared", quotes=len(quotes_out))
    return _status(ctx), {
        "as_of": as_of.isoformat(),
        "quotes": quotes_out,
        "matrix": matrix,
        "summary": summary,
        "explanation": explanation,
        "tolerance": money(tolerance),
        **ctx.token_fields(),
    }
