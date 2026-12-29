"""Premium engine (ADR-232): validation and deterministic calculation of a premium plan.

A plan definition is JSON, written by people and approved like an insurance rule:

    {
      "rounding": {"places": 2, "mode": "half_up"},
      "inputs":   [{"name": "vehicle.idv", "type": "money", "label": "IDV"}, ...],
      "tables":   [{"key": "od_rate", "columns": [{"input": "vehicle.zone", "match": "eq"},
                                                  {"input": "vehicle.cc", "match": "range"}],
                    "rows": [{"keys": ["A", ["0", "1000"]], "value": "3.127"}, ...]}],
      "steps":    [{"key": "od_basic", "label": "Basic OD", "component": "od",
                    "expr": {"mul": [{"input": "vehicle.idv"}, {"pct": {"table": "od_rate"}}]}},
                   ...]
    }

Expressions are JSON trees with one operator per node: `num`, `input`, `step`, `table`,
`add`, `sub`, `mul`, `div`, `neg`, `pct` (divide by 100), `min`, `max`, `round`
(`{"round": {"expr": e, "places": 0, "mode": "half_up"}}`) and `if`
(`{"if": {"when": condition, "then": e, "else": e}}`, the condition being an ADR-230 tree).
A condition sees the inputs by name and earlier steps as `step.<key>`.

Nothing is evaluated with `eval` and nothing is a float: amounts are `Decimal` from strings.
A step rounds where it says so; a step with a component and no rounding of its own uses the
plan's default (component amounts are money), other steps (rates, factors) are not rounded.

What cannot be known is never guessed. A missing input, a table with no matching row or
with several, or a division by zero makes the step `incomplete`, and every step that uses
it too. A step whose `when` is false is `not_applicable` and worth 0.
"""

import re
from dataclasses import dataclass, field
from decimal import (
    ROUND_CEILING,
    ROUND_DOWN,
    ROUND_FLOOR,
    ROUND_HALF_EVEN,
    ROUND_HALF_UP,
    ROUND_UP,
    Decimal,
    InvalidOperation,
)
from typing import Any

from app.services.ai import conditions

COMPONENTS = ("od", "tp", "pa_cpa", "addon", "discount", "ncb", "gst", "other", "total")
COMPONENT_LABELS = {
    "od": "Own damage (OD)",
    "tp": "Third party (TP)",
    "pa_cpa": "PA / CPA",
    "addon": "Add-ons",
    "discount": "Discounts",
    "ncb": "No claim bonus (NCB)",
    "gst": "GST",
    "other": "Other charges",
    "total": "Total premium",
}
ROUNDING_MODES = {
    "half_up": ROUND_HALF_UP,
    "half_even": ROUND_HALF_EVEN,
    "up": ROUND_UP,
    "down": ROUND_DOWN,
    "ceiling": ROUND_CEILING,
    "floor": ROUND_FLOOR,
}
INPUT_TYPES = ("money", "number", "string", "boolean", "date")
NUMERIC_TYPES = ("money", "number")
MATCHES = ("eq", "range")

KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
MAX_INPUTS = 60
MAX_TABLES = 30
MAX_COLUMNS = 6
MAX_ROWS = 2000
MAX_STEPS = 100
MAX_EXPR_NODES = 200
MAX_EXPR_DEPTH = 12
MAX_LABEL = 120
MAX_PLACES = 4

_LIST_OPS = ("add", "mul", "min", "max")
_PAIR_OPS = ("sub", "div")
_UNARY_OPS = ("neg", "pct")
_OPS = ("num", "input", "step", "table", *_LIST_OPS, *_PAIR_OPS, *_UNARY_OPS, "round", "if")


class PlanError(ValueError):
    def __init__(self, path: str, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path
        self.message = message


# --- values ------------------------------------------------------------------------------


def to_decimal(value: Any) -> Decimal | None:
    """A Decimal from a number or numeric string; None for anything else (bools included).
    Commas and a rupee sign are tolerated in strings ("₹ 1,234.50")."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, int | float):
        text = str(value)
    elif isinstance(value, str):
        text = value.strip().replace(",", "").replace("₹", "").replace("Rs.", "").strip()
        if not text:
            return None
    else:
        return None
    try:
        number = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def money(value: Decimal | None) -> str | None:
    """The JSON form of an amount: a string, so no float ever carries it."""
    return None if value is None else format(value, "f")


def quantize(value: Decimal, places: int, mode: str) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUNDING_MODES[mode])


# --- validation --------------------------------------------------------------------------


def _rounding(path: str, value: Any) -> None:
    if not isinstance(value, dict) or set(value) - {"places", "mode"}:
        raise PlanError(path, 'rounding is {"places": 0-4, "mode": "half_up"}')
    places = value.get("places")
    if not isinstance(places, int) or isinstance(places, bool) or not 0 <= places <= MAX_PLACES:
        raise PlanError(f"{path}.places", f"places must be a whole number from 0 to {MAX_PLACES}")
    if value.get("mode") not in ROUNDING_MODES:
        raise PlanError(f"{path}.mode", "mode must be one of " + ", ".join(ROUNDING_MODES))


def _label(path: str, value: Any, *, required: bool) -> None:
    if value is None and not required:
        return
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_LABEL:
        raise PlanError(path, f"a label of 1 to {MAX_LABEL} characters is required")


def _scalar_key(path: str, value: Any) -> None:
    if isinstance(value, bool) or isinstance(value, str) and len(value) <= 200:
        return
    if isinstance(value, int | float) and to_decimal(value) is not None:
        return
    raise PlanError(path, "a match value must be text, a number or true/false")


def _range_key(path: str, value: Any) -> None:
    if not isinstance(value, list) or len(value) != 2:
        raise PlanError(path, "a range is [low, high]: low included, high excluded, null = open")
    low, high = (None if v is None else to_decimal(v) for v in value)
    for i, (raw, parsed) in enumerate(zip(value, (low, high), strict=True)):
        if raw is not None and parsed is None:
            raise PlanError(f"{path}[{i}]", "range ends must be numbers or null")
    if low is not None and high is not None and not low < high:
        raise PlanError(path, "the low end of a range must be below the high end")


def validate(definition: Any) -> None:
    """Raises PlanError naming the path of the first problem."""
    if not isinstance(definition, dict):
        raise PlanError("$", "the plan definition must be a JSON object")
    unknown = set(definition) - {"rounding", "inputs", "tables", "steps", "notes"}
    if unknown:
        raise PlanError("$", "unknown section: " + ", ".join(sorted(unknown)))
    if "rounding" not in definition:
        raise PlanError("$.rounding", "a default rounding rule is required")
    _rounding("$.rounding", definition["rounding"])

    inputs = definition.get("inputs") or []
    if not isinstance(inputs, list) or len(inputs) > MAX_INPUTS:
        raise PlanError("$.inputs", f"inputs is a list of at most {MAX_INPUTS}")
    input_types: dict[str, str] = {}
    for i, item in enumerate(inputs):
        path = f"$.inputs[{i}]"
        if not isinstance(item, dict) or set(item) - {"name", "type", "label"}:
            raise PlanError(path, 'an input is {"name", "type", "label"}')
        name = item.get("name")
        if not isinstance(name, str) or not conditions.FACT_NAME.match(name):
            raise PlanError(f"{path}.name", "a name like vehicle.idv (lower case, dotted)")
        if name.startswith("step."):
            raise PlanError(f"{path}.name", "names starting with step. are reserved for steps")
        if name in input_types:
            raise PlanError(f"{path}.name", f"'{name}' is declared twice")
        if item.get("type") not in INPUT_TYPES:
            raise PlanError(f"{path}.type", "type must be one of " + ", ".join(INPUT_TYPES))
        _label(f"{path}.label", item.get("label"), required=False)
        input_types[name] = item["type"]

    tables = definition.get("tables") or []
    if not isinstance(tables, list) or len(tables) > MAX_TABLES:
        raise PlanError("$.tables", f"tables is a list of at most {MAX_TABLES}")
    table_keys: set[str] = set()
    for i, table in enumerate(tables):
        path = f"$.tables[{i}]"
        if not isinstance(table, dict) or set(table) - {"key", "label", "columns", "rows"}:
            raise PlanError(path, 'a table is {"key", "label", "columns", "rows"}')
        key = table.get("key")
        if not isinstance(key, str) or not KEY.match(key):
            raise PlanError(f"{path}.key", "a key like od_rate (lower case, letters and _)")
        if key in table_keys:
            raise PlanError(f"{path}.key", f"table '{key}' is declared twice")
        _label(f"{path}.label", table.get("label"), required=False)
        columns = table.get("columns")
        if not isinstance(columns, list) or not 1 <= len(columns) <= MAX_COLUMNS:
            raise PlanError(f"{path}.columns", f"a table has 1 to {MAX_COLUMNS} columns")
        for c, column in enumerate(columns):
            cpath = f"{path}.columns[{c}]"
            if not isinstance(column, dict) or set(column) - {"input", "match"}:
                raise PlanError(cpath, 'a column is {"input", "match"}')
            if column.get("input") not in input_types:
                raise PlanError(f"{cpath}.input", "the column must name a declared input")
            if column.get("match") not in MATCHES:
                raise PlanError(f"{cpath}.match", "match is eq or range")
            if column["match"] == "range" and input_types[column["input"]] not in NUMERIC_TYPES:
                raise PlanError(f"{cpath}.match", "a range column needs a money or number input")
        rows = table.get("rows")
        if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
            raise PlanError(f"{path}.rows", f"a table has 1 to {MAX_ROWS} rows")
        for r, row in enumerate(rows):
            rpath = f"{path}.rows[{r}]"
            if not isinstance(row, dict) or set(row) != {"keys", "value"}:
                raise PlanError(rpath, 'a row is {"keys": [...], "value": "3.127"}')
            keys = row["keys"]
            if not isinstance(keys, list) or len(keys) != len(columns):
                raise PlanError(
                    f"{rpath}.keys", f"a row needs {len(columns)} key(s), one per column"
                )
            for c, (column, value) in enumerate(zip(columns, keys, strict=True)):
                check = _range_key if column["match"] == "range" else _scalar_key
                check(f"{rpath}.keys[{c}]", value)
            if to_decimal(row["value"]) is None:
                raise PlanError(f"{rpath}.value", "the value must be a number")
        table_keys.add(key)

    steps = definition.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise PlanError("$.steps", f"steps is a list of 1 to {MAX_STEPS}")
    seen: list[str] = []
    totals = 0
    for i, step in enumerate(steps):
        path = f"$.steps[{i}]"
        if not isinstance(step, dict) or set(step) - {
            "key",
            "label",
            "component",
            "expr",
            "when",
            "round",
        }:
            raise PlanError(
                path, 'a step is {"key", "label", "component", "expr", "when", "round"}'
            )
        key = step.get("key")
        if not isinstance(key, str) or not KEY.match(key):
            raise PlanError(f"{path}.key", "a key like od_basic (lower case, letters and _)")
        if key in seen:
            raise PlanError(f"{path}.key", f"step '{key}' is declared twice")
        _label(f"{path}.label", step.get("label"), required=True)
        component = step.get("component")
        if component is not None and component not in COMPONENTS:
            raise PlanError(
                f"{path}.component", "component must be one of " + ", ".join(COMPONENTS)
            )
        totals += component == "total"
        if "round" in step and step["round"] is not None:
            _rounding(f"{path}.round", step["round"])
        if step.get("when") is not None:
            _condition(f"{path}.when", step["when"], input_types, seen)
        if "expr" not in step:
            raise PlanError(f"{path}.expr", "an expression is required")
        _expr(f"{path}.expr", step["expr"], input_types, table_keys, seen, [0], 0)
        seen.append(key)
    if totals != 1:
        raise PlanError("$.steps", 'exactly one step must have the component "total"')


def _condition(path: str, tree: Any, input_types: dict[str, str], steps: list[str]) -> None:
    try:
        conditions.validate(tree)
    except conditions.ConditionError as exc:
        raise PlanError(f"{path}{exc.path.removeprefix('$')}", exc.message) from exc
    for fact in conditions.facts_used(tree):
        if fact in input_types:
            continue
        if fact.startswith("step.") and fact.removeprefix("step.") in steps:
            continue
        raise PlanError(path, f"'{fact}' is neither a declared input nor an earlier step.<key>")


def _expr(
    path: str,
    node: Any,
    input_types: dict[str, str],
    tables: set[str],
    steps: list[str],
    count: list[int],
    depth: int,
) -> None:
    count[0] += 1
    if count[0] > MAX_EXPR_NODES:
        raise PlanError(path, f"an expression is limited to {MAX_EXPR_NODES} parts")
    if depth > MAX_EXPR_DEPTH:
        raise PlanError(path, f"an expression is limited to {MAX_EXPR_DEPTH} levels")
    if not isinstance(node, dict) or len(node) != 1 or next(iter(node)) not in _OPS:
        raise PlanError(path, "each part has one operator: " + ", ".join(_OPS))
    op, arg = next(iter(node.items()))
    here = f"{path}.{op}"

    def sub(child_path: str, child: Any) -> None:
        _expr(child_path, child, input_types, tables, steps, count, depth + 1)

    if op == "num":
        if isinstance(arg, bool) or to_decimal(arg) is None:
            raise PlanError(here, "num takes a number, written as text for exactness")
    elif op == "input":
        if arg not in input_types:
            raise PlanError(here, f"'{arg}' is not a declared input")
        if input_types[arg] not in NUMERIC_TYPES:
            raise PlanError(
                here, f"'{arg}' is {input_types[arg]}; arithmetic needs money or number"
            )
    elif op == "step":
        if arg not in steps:
            raise PlanError(here, f"'{arg}' is not an earlier step")
    elif op == "table":
        if arg not in tables:
            raise PlanError(here, f"'{arg}' is not a declared table")
    elif op in _LIST_OPS:
        if not isinstance(arg, list) or not arg:
            raise PlanError(here, f"{op} takes a list of one or more parts")
        for i, child in enumerate(arg):
            sub(f"{here}[{i}]", child)
    elif op in _PAIR_OPS:
        if not isinstance(arg, list) or len(arg) != 2:
            raise PlanError(here, f"{op} takes exactly two parts")
        for i, child in enumerate(arg):
            sub(f"{here}[{i}]", child)
    elif op in _UNARY_OPS:
        sub(here, arg)
    elif op == "round":
        if not isinstance(arg, dict) or set(arg) != {"expr", "places", "mode"}:
            raise PlanError(here, 'round is {"expr", "places", "mode"}')
        _rounding(here, {"places": arg["places"], "mode": arg["mode"]})
        sub(f"{here}.expr", arg["expr"])
    elif op == "if":
        if not isinstance(arg, dict) or set(arg) != {"when", "then", "else"}:
            raise PlanError(here, 'if is {"when", "then", "else"}')
        _condition(f"{here}.when", arg["when"], input_types, steps)
        sub(f"{here}.then", arg["then"])
        sub(f"{here}.else", arg["else"])


def summary(definition: dict) -> dict[str, Any]:
    """Counts and the components a valid definition calculates, for lists and the editor."""
    steps = definition.get("steps") or []
    return {
        "inputs": [i["name"] for i in definition.get("inputs") or []],
        "tables": len(definition.get("tables") or []),
        "steps": len(steps),
        "components": list(dict.fromkeys(s["component"] for s in steps if s.get("component"))),
    }


# --- rendering ---------------------------------------------------------------------------


def render(node: Any) -> str:
    """A readable formula: vehicle.idv × od_rate %."""
    if not isinstance(node, dict) or len(node) != 1:
        return "?"
    op, arg = next(iter(node.items()))
    if op == "num":
        return str(arg)
    if op in ("input", "step"):
        return str(arg)
    if op == "table":
        return f"rate from {arg}"
    if op in ("add", "mul"):
        joiner = " + " if op == "add" else " × "
        inner = joiner.join(render(c) for c in arg)
        return f"({inner})" if len(arg) > 1 else inner
    if op in ("min", "max"):
        return f"{op}(" + ", ".join(render(c) for c in arg) + ")"
    if op == "sub":
        return f"({render(arg[0])} − {render(arg[1])})"
    if op == "div":
        return f"({render(arg[0])} ÷ {render(arg[1])})"
    if op == "neg":
        return f"−{render(arg)}"
    if op == "pct":
        return f"{render(arg)} %"
    if op == "round":
        return f"round({render(arg['expr'])}, {arg['places']} places, {arg['mode']})"
    if op == "if":
        return (
            f"(if {conditions.render(arg['when'])} then {render(arg['then'])} "
            f"else {render(arg['else'])})"
        )
    return "?"


# --- calculation -------------------------------------------------------------------------


class _Unknown(Exception):  # noqa: N818 -- control flow: the value cannot be known
    def __init__(self, note: str, missing: list[str] | None = None) -> None:
        super().__init__(note)
        self.note = note
        self.missing = missing or []


@dataclass
class StepResult:
    key: str
    label: str
    component: str | None
    value: Decimal | None
    status: str  # ok | not_applicable | incomplete
    formula: str
    used: dict[str, str] = field(default_factory=dict)
    note: str | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "component": self.component,
            "value": money(self.value),
            "status": self.status,
            "formula": self.formula,
            "used": self.used,
            "note": self.note,
        }


@dataclass
class Calculation:
    status: str  # complete | incomplete
    steps: list[StepResult]
    components: dict[str, Decimal | None]
    total: Decimal | None
    missing_inputs: list[str]
    invalid_inputs: list[str]
    problems: list[str]

    def as_json(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "steps": [s.as_json() for s in self.steps],
            "components": {k: money(v) for k, v in self.components.items()},
            "total": money(self.total),
            "missing_inputs": self.missing_inputs,
            "invalid_inputs": self.invalid_inputs,
            "problems": self.problems,
        }


def _coerce(kind: str, value: Any) -> Any:
    """The input as its declared type, or raises ValueError."""
    if kind in NUMERIC_TYPES:
        number = to_decimal(value)
        if number is None:
            raise ValueError
        return number
    if kind == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().lower() in ("true", "yes"):
            return True
        if isinstance(value, str) and value.strip().lower() in ("false", "no"):
            return False
        raise ValueError
    if kind == "date":
        return conditions._as("date", value).isoformat()
    if isinstance(value, str | int) and not isinstance(value, bool):
        return str(value).strip()
    raise ValueError


def _show(value: Any) -> str:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value)


class _Calculator:
    def __init__(self, definition: dict, raw: dict) -> None:
        self.definition = definition
        self.tables = {t["key"]: t for t in definition.get("tables") or []}
        self.values: dict[str, Any] = {}
        self.missing: list[str] = []
        self.invalid: list[str] = []
        for item in definition.get("inputs") or []:
            name = item["name"]
            given = conditions.lookup(raw, name)
            if given is None or given == "":
                continue
            try:
                self.values[name] = _coerce(item["type"], given)
            except ValueError:
                self.invalid.append(name)
        self.steps: dict[str, StepResult] = {}
        self.used: dict[str, str] = {}

    def facts(self) -> dict[str, Any]:
        out = dict(self.values)
        for key, step in self.steps.items():
            if step.value is not None:
                out[f"step.{key}"] = step.value
        return out

    def _need(self, name: str) -> Any:
        if name not in self.values:
            if name in self.invalid:
                raise _Unknown(f"{name} is not a valid value", [name])
            if name not in self.missing:
                self.missing.append(name)
            raise _Unknown(f"{name} is not given", [name])
        self.used[name] = _show(self.values[name])
        return self.values[name]

    def lookup(self, key: str) -> Decimal:
        table = self.tables[key]
        wanted = []
        for column in table["columns"]:
            value = self._need(column["input"])
            wanted.append((column, value))
        hits = []
        for row in table["rows"]:
            if all(
                _row_matches(col, val, k) for (col, val), k in zip(wanted, row["keys"], strict=True)
            ):
                hits.append(row)
        looked_up = ", ".join(f"{c['input']} = {_show(v)}" for c, v in wanted)
        label = table.get("label") or key
        if not hits:
            raise _Unknown(f"No rate in '{label}' for {looked_up}")
        if len(hits) > 1:
            raise _Unknown(
                f"{len(hits)} rows of '{label}' match {looked_up}; the table is ambiguous"
            )
        value = to_decimal(hits[0]["value"])
        assert value is not None  # validated
        self.used[f"{key}[{looked_up}]"] = _show(value)
        return value

    def condition(self, tree: dict) -> bool:
        result = conditions.evaluate(tree, self.facts())
        if result.value is None:
            for name in result.missing:
                if name not in self.missing and not name.startswith("step."):
                    self.missing.append(name)
            names = result.missing + result.invalid
            raise _Unknown("Cannot decide: " + ", ".join(names) + " not known", result.missing)
        return result.value

    def eval(self, node: dict) -> Decimal:
        op, arg = next(iter(node.items()))
        if op == "num":
            value = to_decimal(arg)
            assert value is not None
            return value
        if op == "input":
            return self._need(arg)
        if op == "step":
            step = self.steps[arg]
            if step.value is None:
                raise _Unknown(f"Depends on '{step.label}', which is incomplete")
            return step.value
        if op == "table":
            return self.lookup(arg)
        if op == "add":
            return sum((self.eval(c) for c in arg), Decimal(0))
        if op == "mul":
            result = Decimal(1)
            for child in arg:
                result *= self.eval(child)
            return result
        if op == "min":
            return min(self.eval(c) for c in arg)
        if op == "max":
            return max(self.eval(c) for c in arg)
        if op == "sub":
            return self.eval(arg[0]) - self.eval(arg[1])
        if op == "div":
            divisor = self.eval(arg[1])
            if divisor == 0:
                raise _Unknown("Division by zero")
            return self.eval(arg[0]) / divisor
        if op == "neg":
            return -self.eval(arg)
        if op == "pct":
            return self.eval(arg) / Decimal(100)
        if op == "round":
            return quantize(self.eval(arg["expr"]), arg["places"], arg["mode"])
        if op == "if":
            branch = arg["then"] if self.condition(arg["when"]) else arg["else"]
            return self.eval(branch)
        raise _Unknown(f"Unknown operator {op}")  # pragma: no cover -- validated


def _row_matches(column: dict, value: Any, key: Any) -> bool:
    if column["match"] == "range":
        low, high = (None if k is None else to_decimal(k) for k in key)
        return (low is None or value >= low) and (high is None or value < high)
    if isinstance(key, bool) or isinstance(value, bool):
        return key is value
    kind = "number" if isinstance(value, Decimal) else "string"
    try:
        return bool(conditions._as(kind, value) == conditions._as(kind, key))
    except ValueError:
        return False


def calculate(definition: dict, inputs: dict) -> Calculation:
    """The plan applied to `inputs` (flat dotted keys or nested objects). `definition` must
    have passed `validate`."""
    calc = _Calculator(definition, inputs if isinstance(inputs, dict) else {})
    default = definition["rounding"]
    problems: list[str] = []
    results: list[StepResult] = []
    for step in definition["steps"]:
        calc.used = {}
        formula = render(step["expr"])
        if step.get("when"):
            formula = f"{formula}, only when {conditions.render(step['when'])}"
        result = StepResult(
            key=step["key"],
            label=step["label"],
            component=step.get("component"),
            value=None,
            status="incomplete",
            formula=formula,
        )
        try:
            if step.get("when") and not calc.condition(step["when"]):
                result.value, result.status = Decimal(0), "not_applicable"
                result.note = "Does not apply: " + conditions.render(step["when"])
            else:
                value = calc.eval(step["expr"])
                rounding = step.get("round") or (default if step.get("component") else None)
                if rounding:
                    value = quantize(value, rounding["places"], rounding["mode"])
                result.value, result.status = value, "ok"
        except _Unknown as exc:
            result.note = exc.note
            problems.append(f"{step['label']}: {exc.note}")
        except (InvalidOperation, ArithmeticError):
            result.note = "The calculation overflowed"
            problems.append(f"{step['label']}: {result.note}")
        result.used = dict(calc.used)
        calc.steps[step["key"]] = result
        results.append(result)

    components: dict[str, Decimal | None] = {}
    for result in results:
        if not result.component or result.component == "total":
            continue
        current = components.get(result.component, Decimal(0))
        components[result.component] = (
            None if current is None or result.value is None else current + result.value
        )
    total_step = next(r for r in results if r.component == "total")
    complete = all(r.status != "incomplete" for r in results)
    return Calculation(
        status="complete" if complete else "incomplete",
        steps=results,
        components=components,
        total=total_step.value if complete else None,
        missing_inputs=calc.missing,
        invalid_inputs=calc.invalid,
        problems=problems,
    )
