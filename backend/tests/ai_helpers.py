"""Shared helpers for the AI tests (ADR-229): a fake model and a way to run queued
AI executions inline, as the worker's AI lane would."""

import re

from fastapi.testclient import TestClient

from app.core.ai.base import AIModelMissingError, AIProviderError, AITruncatedError, JSONResult

# The fields every generated test case carries since ADR-231 (scenario type and the
# fields a test case needs before review).
CASE_FIELDS = {
    "scenario_type": "Positive",
    "preconditions": "A policy exists",
    "test_data": "Sample data",
    "expected_result": "It works",
}

DEFAULT_CASES = [
    {
        "title": "Verify ACV calculation on total loss",
        "description": "Checks the ACV formula against a seeded vehicle value",
        "scenario_type": "Positive",
        "preconditions": "A policy with a known vehicle value exists",
        "test_data": "Vehicle value 500000",
        "expected_result": "ACV is computed from the vehicle value",
        "steps": [{"action": "Submit a total loss claim", "expected": "ACV is computed"}],
    },
    {
        "title": "Verify ACV calculation handles zero salvage value",
        "description": "Edge case: salvage value is zero",
        "scenario_type": "Edge",
        "preconditions": "A total loss claim is open",
        "test_data": "Salvage value 0",
        "expected_result": "ACV equals the vehicle value",
        "steps": [{"action": "Submit claim with zero salvage", "expected": "ACV equals value"}],
    },
]

# A requirement in a fixture BRD: an id like BR-12 and its text, or a sentence starting
# "The system shall" with no id. PDF extraction joins a page's lines, so pieces are split
# on those starts rather than on line breaks.
_PIECE_START = re.compile(r"(?=\b[A-Z]{2,4}-\d+[:.]\s)|(?<!: )(?=The system shall)")
_WITH_ID = re.compile(r"^(?P<ref>[A-Z]{2,4}-\d+)[:.]\s+(?P<text>.+)$", re.S)
_RULE_WORDS = ("%", "bonus", "ncb", "discount", "loading", "years", "limit", "eligible", "age")


def simulate_extraction(prompt: str) -> list[dict]:
    """What a perfect model would extract from a fixture BRD excerpt: every requirement
    with an id, plus every 'The system shall' sentence, on the page its marker says."""
    excerpt = prompt.split("<brd_excerpt>", 1)[1].split("</brd_excerpt>", 1)[0]
    items = []
    parts = re.split(r"\[page (\d+)\]", excerpt)
    for i in range(1, len(parts) - 1, 2):
        page, body = int(parts[i]), parts[i + 1]
        for piece in _PIECE_START.split(" ".join(body.split())):
            piece = piece.split(" #")[0].strip()
            match = _WITH_ID.match(piece)
            if match:
                ref, text = match.group("ref"), match.group("text").strip()
            elif piece.startswith("The system shall"):
                ref, text = "", piece
            else:
                continue
            topics = [text] if any(w in text.lower() for w in _RULE_WORDS) else []
            items.append(
                {
                    "ref": ref,
                    "title": text[:90],
                    "description": text,
                    "acceptance_criteria": [],
                    "page": page,
                    "rule_topics": topics,
                }
            )
    return items


DEFAULT_SUGGESTIONS = [
    {"category": "clarity", "message": "Title could be more specific"},
    {"category": "missing_steps", "message": "No step covers the failure path"},
]
TOKENS = {
    "generate_test_cases": (42, 58),
    "review_test_case": (5, 15),
    "analyze_requirement_change": (10, 20),
    "assistant_query": (8, 12),
    "suggest_root_cause": (12, 18),
    "extract_requirements": (30, 40),
    "domain_check": (20, 10),
    "answer_domain_question": (25, 15),
    "explain_premium": (30, 20),
    "find_document_fields": (40, 15),
    "analyze_defect": (35, 25),
    "qa_status_report": (30, 30),
}

# ADR-233 defaults: a suggestion whose quotes come from the default defect title used by
# the Phase 5 tests, and a report that only uses figures any project has.
DEFAULT_DEFECT_ANALYSIS = {
    "severity": {"value": "Critical", "reason": "Every renewal fails.", "quote": "payment fails"},
    "priority": {"value": "High", "reason": "It blocks renewals.", "quote": ""},
    "cause": {"value": "code_defect", "reason": "A checkout branch errors.", "quote": ""},
    "next_steps": "Check the checkout service log for the failing call.",
}
DEFAULT_STATUS_REPORT = {
    "summary": "Testing has started; see the figures for where it stands.",
    "risks": ["Open defects need triage before release."],
    "actions": ["Review the open defects with the team."],
}


class FakeProvider:
    """Deterministic stand-in for the local model. Answers by task; `fail_times`
    makes the first N calls fail (to exercise the gateway's retry), `raises` makes
    every call fail, `malformed` returns an answer that breaks the contract."""

    name = "local"

    def __init__(
        self,
        *,
        cases: list[dict] | None = None,
        suggestions: list[dict] | None = None,
        findings: list[dict] | None = None,
        root_category: str = "code_defect",
        extractions: list[list[dict]] | None = None,
        domain_findings: list[dict] | None = None,
        domain_answer: dict | None = None,
        fail_tasks: set[str] | None = None,
        raises: bool = False,
        fail_times: int = 0,
        malformed: bool = False,
        missing_model: bool = False,
        missing_models: set[str] | None = None,
        truncate_tasks: set[str] | None = None,
        scripted: dict[str, list[dict]] | None = None,
    ):
        self.cases = DEFAULT_CASES if cases is None else cases
        self.suggestions = DEFAULT_SUGGESTIONS if suggestions is None else suggestions
        self.findings = findings
        self.root_category = root_category
        self.extractions = extractions
        self.domain_findings = domain_findings
        self.domain_answer = domain_answer
        self.fail_tasks = fail_tasks or set()
        self.raises = raises
        self.fail_times = fail_times
        self.malformed = malformed
        self.missing_model = missing_model
        self.missing_models = missing_models or set()
        # ADR-235: each listed task's first answer is cut off by its budget.
        self.truncate_tasks = set(truncate_tasks or ())
        # ADR-232 tasks: answers by task, used in order (the last one repeats).
        self.scripted = scripted or {}
        self.calls: list[dict] = []

    def calls_for(self, task: str) -> list[dict]:
        return [c for c in self.calls if c["task"] == task]

    def complete_json(
        self, *, task: str, prompt: str, schema: dict, max_tokens: int, model: str = ""
    ) -> JSONResult:
        self.calls.append(
            {
                "task": task,
                "prompt": prompt,
                "schema": schema,
                "max_tokens": max_tokens,
                "model": model,
            }
        )
        if self.missing_model:
            raise AIModelMissingError("The local AI model 'x' is not installed on the model server")
        if task in self.truncate_tasks:
            self.truncate_tasks.discard(task)
            raise AITruncatedError("The local AI model returned malformed output (cut off)")
        if model in self.missing_models:
            raise AIModelMissingError(
                f"The local AI model '{model}' is not installed on the model server"
            )
        if self.raises or self.fail_times > 0 or task in self.fail_tasks:
            self.fail_times -= 1
            raise AIProviderError("simulated provider failure")
        if self.malformed:
            return JSONResult(data={"unexpected": True}, prompt_tokens=3, completion_tokens=4)
        if task == "generate_test_cases":
            data: dict = {"items": self.cases}
        elif task == "review_test_case":
            data = {"items": self.suggestions}
        elif task == "analyze_requirement_change":
            data = {"items": self.findings or []}
        elif task == "assistant_query":
            data = {"answer": "There is one matching test case."}
        elif task == "suggest_root_cause":
            data = {
                "category": self.root_category,
                "reasoning": "The described behavior matches a logic error pattern.",
                "next_steps": "Review the payout calculation branch for an off-by-one error.",
            }
        elif task == "extract_requirements":
            if self.extractions is not None:
                data = {"items": self.extractions.pop(0) if self.extractions else []}
            else:
                data = {"items": simulate_extraction(prompt)}
        elif task == "domain_check":
            data = {"items": self.domain_findings or []}
        elif task == "answer_domain_question":
            data = self.domain_answer or {
                "answer": "Towing is covered up to the limit in the wording.",
                "covered": True,
                "refs": [1],
            }
        elif task in self.scripted:
            answers = self.scripted[task]
            data = answers.pop(0) if len(answers) > 1 else answers[0]
        elif task == "explain_premium":
            data = {"explanation": "The figures differ; check the GST rounding first."}
        elif task == "find_document_fields":
            data = {"items": []}
        elif task == "analyze_defect":
            data = DEFAULT_DEFECT_ANALYSIS
        elif task == "qa_status_report":
            data = DEFAULT_STATUS_REPORT
        else:  # pragma: no cover
            raise AssertionError(f"unexpected task {task}")
        tokens_in, tokens_out = TOKENS[task]
        return JSONResult(data=data, prompt_tokens=tokens_in, completion_tokens=tokens_out)


def patch_provider(monkeypatch, provider: FakeProvider) -> FakeProvider:
    monkeypatch.setattr("app.services.ai.executions.get_provider", lambda name: provider)
    return provider


def drain_ai_jobs() -> int:
    """Runs every queued AI job, as the worker's AI lane would. Returns how many ran."""
    from app.core.db import SessionLocal
    from app.services import job_service

    ran = 0
    db = SessionLocal()
    try:
        while job_service.run_once(db, only_types=job_service.AI_JOB_TYPES):
            ran += 1
    finally:
        db.close()
    return ran


def run_ai(client: TestClient, response, expect: int = 202) -> dict:
    """Asserts the AI request was accepted, runs it, and returns the finished execution."""
    assert response.status_code == expect, response.text
    execution = response.json()["data"]
    assert execution["status"] == "queued", execution
    drain_ai_jobs()
    detail = client.get(f"/api/v1/ai/executions/{execution['id']}")
    assert detail.status_code == 200, detail.text
    return detail.json()["data"]


def bootstrap_tenant(
    client: TestClient, platform_admin: dict, name: str = "Horizon Mutual"
) -> dict:
    response = client.post(
        "/api/v1/platform/tenants",
        headers=platform_admin["headers"],
        json={
            "tenant_name": name,
            "admin_name": "Admin A",
            "admin_email": "admin@horizon.com",
            "admin_password": "AdminPassw0rd!",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def login_and_verify(client: TestClient, tenant_id: str, email: str, password: str) -> None:
    login_response = client.post(
        "/api/v1/auth/login", json={"tenant_id": tenant_id, "email": email, "password": password}
    )
    assert login_response.status_code == 200, login_response.text
    code = login_response.json()["data"]["debug_code"]
    verify_response = client.post("/api/v1/auth/mfa/verify", json={"code": code})
    assert verify_response.status_code == 200, verify_response.text


def create_project(client: TestClient, name: str = "Apex Motor Claims") -> dict:
    response = client.post(
        "/api/v1/projects",
        json={
            "name": name,
            "domain": "Motor",
            "priority": "High",
            "manager_name": "Jane Manager",
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
            "budget": "450000.00",
            "region": "North America",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def create_test_case(client: TestClient, project_id: str, title: str) -> dict:
    response = client.post(
        f"/api/v1/projects/{project_id}/test-cases",
        json={
            "title": title,
            "priority": "High",
            "steps": [{"action": "Do X", "expected": "Y happens"}],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def setup_admin_project_and_requirement(
    client: TestClient, platform_admin: dict
) -> tuple[str, str, str]:
    bootstrap = bootstrap_tenant(client, platform_admin)
    tenant_id = bootstrap["tenant"]["id"]
    login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    project = create_project(client)
    requirement = client.post(
        f"/api/v1/projects/{project['id']}/requirements",
        json={"title": "System shall calculate ACV on total loss", "description": "Per BRD FR-7"},
    ).json()["data"]
    return tenant_id, project["id"], requirement["id"]


def enable_ai(client: TestClient) -> None:
    enabled = client.patch("/api/v1/settings", json={"ai_enabled": True})
    assert enabled.status_code == 200, enabled.text


def add_user(client: TestClient, email: str, role: str = "tester", name: str = "Tester One") -> str:
    """A user with a system role by code (any of them, e.g. viewer, qa_lead)."""
    roles = {r["code"] or r["name"]: r["id"] for r in client.get("/api/v1/roles").json()["data"]}
    response = client.post(
        "/api/v1/users",
        json={"email": email, "name": name, "role_id": roles[role], "password": "TesterPassw0rd!"},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["id"]


def tenant_data(prompt: str) -> str:
    """The retrieved-data block of an assistant prompt (the question is outside it)."""
    return prompt.split("<tenant_data>", 1)[1].split("</tenant_data>", 1)[0]


def client_for(client: TestClient, tenant_id: str, email: str) -> TestClient:
    other = TestClient(client.app)
    login_and_verify(other, tenant_id, email, "TesterPassw0rd!")
    return other


def create_defect(client: TestClient, project_id: str, title: str) -> dict:
    response = client.post(
        "/api/v1/defects",
        json={"project_id": project_id, "title": title, "severity": "High", "description": "x"},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]
