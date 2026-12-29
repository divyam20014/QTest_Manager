"""Retrieval quality on fixtures (ADR-230, plan decision C).

Four motor-insurance documents written for this test (policy wording, add-on note,
underwriting guidelines, a renewal BRD; 33 sections) and 20 questions phrased as a user
would ask them, each with the section that answers it. The score is recall@5 (the right
section is among the first five passages) and MRR (mean of 1 / rank of the right section).
The baseline is recorded in docs/product-expansion/AI_RETRIEVAL_EVAL.md; a change to
chunking or ranking must not fall below it.
"""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from tests.ai_helpers import bootstrap_tenant, login_and_verify
from tests.test_ai_knowledge import drain_jobs

API = "/api/v1"
FIXTURES = Path(__file__).parent / "fixtures" / "knowledge"
BASELINE_RECALL_AT_5 = 0.90
BASELINE_MRR = 0.75


def measure(client: TestClient) -> tuple[float, float, list[tuple[str, int | None]]]:
    for path in sorted(FIXTURES.glob("*.md")):
        response = client.post(
            f"{API}/ai/knowledge/sources",
            files={"file": (path.name, path.read_bytes())},
            data={"doc_type": "other", "title": path.stem},
        )
        assert response.status_code == 201, response.text
    drain_jobs()
    sources = client.get(f"{API}/ai/knowledge/sources").json()["data"]["items"]
    for source in sources:
        assert source["extraction_status"] == "extracted", source
        assert client.post(f"{API}/ai/knowledge/sources/{source['id']}/approve").status_code == 200

    ranks: list[tuple[str, int | None]] = []
    for case in json.loads((FIXTURES / "questions.json").read_text(encoding="utf-8")):
        hits = client.get(
            f"{API}/ai/knowledge/search", params={"q": case["q"], "limit": 10}
        ).json()["data"]
        rank = next(
            (
                i
                for i, hit in enumerate(hits, start=1)
                if hit["citation"]["title"] == case["doc"]
                and hit["citation"]["section"] == case["section"]
            ),
            None,
        )
        ranks.append((case["q"], rank))
    recall = sum(1 for _, r in ranks if r is not None and r <= 5) / len(ranks)
    mrr = sum(1 / r for _, r in ranks if r is not None) / len(ranks)
    return recall, mrr, ranks


def test_full_text_retrieval_meets_the_recorded_baseline(
    client: TestClient, platform_admin: dict
) -> None:
    tenant_id = bootstrap_tenant(client, platform_admin)["tenant"]["id"]
    login_and_verify(client, tenant_id, "admin@horizon.com", "AdminPassw0rd!")
    recall, mrr, ranks = measure(client)
    report = "\n".join(f"  rank {r if r else '-':>2}  {q}" for q, r in ranks)
    print(f"\nrecall@5={recall:.2f} MRR={mrr:.2f}\n{report}")
    assert recall >= BASELINE_RECALL_AT_5, report
    assert mrr >= BASELINE_MRR, report
