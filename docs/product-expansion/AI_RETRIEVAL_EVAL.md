# Knowledge retrieval: measurement (ADR-230)

Date: 2026-12-27. Test: `backend/tests/test_knowledge_retrieval_eval.py`. Fixtures: `backend/tests/fixtures/knowledge/`.

## Question

Is Postgres full-text search good enough for the knowledge base, or does it need semantic (vector) search with pgvector? pgvector would change the database image, which needs the owner's approval (plan decision C).

## Method

- Four motor-insurance documents, written for this test and not copied from any insurer, uploaded as Markdown and approved: a private car policy wording, an add-ons product note, underwriting guidelines and a renewal BRD. Together they have 33 sections and 33 chunks.
- 20 questions phrased the way a user would ask them, often with words the text does not use. For example, "Is drunk driving damage paid?" is answered by a section that says "driving under the influence of alcohol". Each question names the one section that answers it.
- Each question goes through `GET /ai/knowledge/search` (OR-ed terms, `ts_rank_cd`, headings weighted above body text), and the rank of the right section is recorded.
- **recall@5**: the share of questions whose section is among the first five passages. **MRR**: the mean of 1 / rank, counting 0 when the section is not found.

## Result

| Metric | Value |
|---|---|
| recall@5 | **1.00** (20 of 20) |
| MRR | **0.86** |
| Rank 1 | 15 questions |
| Rank 2 | 3 (drunk driving, zero depreciation age, consumables) |
| Rank 3 | 2 (claim documents, towing distance) |

## Decision

Full-text search is enough for now; pgvector is not needed. An agent receives about six passages per search, so a right answer at rank 2 or 3 still reaches it.

The test keeps a baseline of recall@5 ≥ 0.90 and MRR ≥ 0.75, so a change to chunking or ranking that makes retrieval worse fails the build.

## Limits of this measurement

- I wrote both the fixtures and the questions, so they share vocabulary more than real documents and real users will. The measurement shows the mechanism works. It does not show how it does on the organization's own documents.
- Abbreviations are the known weak spot. Stemming does not link "NCB" with "no claim bonus", or "IDV" with "insured declared value", unless the document uses both.
- **Next step**, once real documents are loaded: add 20–30 questions about them to the fixture set and measure again. If recall@5 drops below 0.9, first add a synonym dictionary for insurance abbreviations, a small Postgres text-search configuration change. Only then consider pgvector, with approval.
