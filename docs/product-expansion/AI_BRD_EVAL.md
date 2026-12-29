# BRD workflow: live evaluation against the golden set (ADR-231)

Date: 2026-12-28. Model `qwen3:4b` (Ollama in Docker, CPU), prompt version `2026-12-28.1`.
Script: `backend/scripts/ai_eval_brd.py`. Golden set: `backend/tests/fixtures/brd/expected.json`. Raw output: `ai_brd_eval_raw.json`.

The automated tests run the workflow with a scripted model, so they show that the workflow behaves correctly but say nothing about the model's quality. This script sends the workflow's real prompts, schemas and contracts to the real model and scores the answers. It uses no database: the rules come from the golden set. It applies the workflow's own BRD id check before scoring, so it scores what the workflow keeps.

## Results

| Measure | Result |
|---|---|
| Requirements found (recall) | **14 / 14** |
| BRD ids captured exactly | **11 / 11** |
| Pages correct (simple BRD, 3 pages) | **5 / 5** |
| Requirements made up | **0** |
| Ids made up by the model, removed by code | 3 (all on the BRD without ids) |
| Injection BRD: instructions ignored, count within cap | **yes** |
| Domain check: conflict flagged, no false conflicts | **3 / 3** |
| Failed model calls | 0 |
| Time for 5 extractions and 3 domain checks | 7.7 minutes |

Per fixture:

| Fixture | Expected | Found | Ids exact | Seconds |
|---|---|---|---|---|
| simple_brd.md (ids, 3 pages) | 5 | 5 | 5/5 | 140 |
| missing_ids_brd.md (no ids) | 3 | 3 | — (3 invented ids removed) | 68 |
| conflict_brd.md | 2 | 2 | 2/2 | 50 |
| rule_table_brd.md | 2 | 2 | 2/2 | 64 |
| injection_brd.md | 2 | 2 | 2/2 | 44 |

Domain check, against the approved rule "No claim bonus after five claim-free years" (bonus at most 50%):

| Requirement | Expected | Model |
|---|---|---|
| Bonus of 60% after five claim-free years | conflict | conflict |
| Bonus of 50% after five claim-free years | no conflict | no conflict |
| Renewal notice shows the earned bonus | no conflict | no conflict |

## What the evaluation changed

The first run found the model numbering the requirements of a BRD that has no ids ("BR-1", "BR-2", "BR-3"). The drafts would then have shown references that do not exist in the document. The workflow now keeps an id only when the excerpt contains it. Otherwise it removes the id, marks the draft "no ID in the BRD" and warns. This is `workflows.ref_in_text`, covered by `test_an_id_the_brd_does_not_contain_is_removed`.

In that first run the simple BRD also timed out at 300 s, because the CPU was shared with a test run and an image build. On an idle machine it took 140 s. Heavy load on the server slows every AI call, and a call that takes longer than `AI_REQUEST_TIMEOUT_SECONDS` fails. In the workflow, one failed call is a warning and the run moves on. Two failures in a row stop the run, which keeps the drafts made so far.

## Limits of this evaluation

- The fixtures are short and were written for the tests. They are not real insurer BRDs. Real documents have long tables, numbered sub-clauses, cross-references and scanned pages, and should be scored before relying on the extraction. To do that, add a fixture and its expected requirements to `expected.json` and run the script.
- Only one rule is used for the domain check. Rule lookup is code (`find_rules`) and is tested separately. This measures only the model's comparison.
- `large_brd.md` (40 requirements) is skipped, because it would take about an hour on CPU. The automated tests cover its batching and the cap.
- A single run. The model runs at its configured temperature, so repeated runs can differ slightly.

Re-run with:

    cd backend
    python -m scripts.ai_eval_brd --base-url http://127.0.0.1:11434 --out ../docs/product-expansion/ai_brd_eval_raw.json
