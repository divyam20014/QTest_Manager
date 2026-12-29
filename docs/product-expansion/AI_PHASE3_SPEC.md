# AI platform Phase 3: BRD to draft requirements and test cases (spec)

Status: **built (2026-12-28)**. Plan: `AI_INTELLIGENCE_AUDIT_AND_PLAN.md`, section 6. ADR-231 records the result; see "Deviations" at the end.

## Goal

The first milestone: a business requirements document (BRD) goes in, and reviewable drafts come out. The drafts are requirements and test cases, each traced to the BRD page it came from, checked against the organization's approved insurance rules, and flagged where they look like duplicates. Nothing is published by the AI. People review the drafts in a new **AI › Reviews** tab and publish them through the existing requirement and test case workflows.

Two agents do the work:
- The **AI Test Architect** gains the BRD workflow. It also keeps its three existing capabilities, which now fill in the scenario type, preconditions and expected result.
- The new **Motor Insurance Domain Expert** checks requirements against approved rules and answers domain questions from approved documents, always with citations.

## Constraints that shape the design

- **The model is slow.** It produces about 4–6 tokens a second on CPU (ADR-228), so one extraction or generation call takes 40–100 s. A 10-page BRD therefore takes 30–90 minutes. The workflow runs in **turns**. Each turn works for at most `AI_WORKFLOW_TURN_SECONDS` (default 600), then the run goes to the back of the AI queue, so other people's short AI tasks run in between. The whole run is capped at `AI_WORKFLOW_MAX_HOURS` (default 8).
- **The model is small.** It gets one BRD excerpt at a time (`AI_BRD_BATCH_CHARS`, default 2,400 characters, within the 4,096-token context). The model only does the parts that need judgement: extraction, the domain comparison and test design. Duplicates, rule lookup, citations, traceability and every count are plain code.
- **Missing rules are reported, never invented.** When a requirement states a business rule and no approved rule matches it, the finding is "not covered by an approved rule". That finding comes from code, with no model call.

## Scope

| # | Item | Notes |
|---|---|---|
| W1 | **Start** | From an extracted BRD in **AI › Knowledge** (document type `brd`, extraction `extracted` or `partial`, in any lifecycle status), choose "Create drafts". Options: the project (preset when the document belongs to a project), whether to generate test cases, and test cases per requirement (1–3). The run is an AI execution of the Test Architect capability `brd_to_drafts`, with the project as its target. |
| W2 | **Extract** | The BRD's chunks are taken in order and grouped into batches that fit the context. For each batch the model returns requirements: the reference as written in the BRD (or none), title, description, acceptance criteria, page, and the business-rule topics the requirement states. Each becomes a `draft` requirement in the project through the existing service, with an `ai_draft_records` row holding its citation (document, version, page, section) and BRD reference. A requirement whose BRD reference was already extracted in this run is not created twice. Requirements without a reference are kept and marked "no ID in the BRD". The run stops extracting at `AI_BRD_MAX_REQUIREMENTS` (default 60), with a warning. |
| W3 | **Duplicates** | Each draft requirement is compared with the project's other requirements (rapidfuzz `token_sort_ratio`, the defect duplicate method, threshold 70). Test case drafts are compared with the project's test cases. The top three matches are stored on the draft record and shown in Reviews. Nothing is merged automatically. |
| W4 | **Domain check** | Only requirements that state rule topics are checked. Code finds the approved, in-force rules whose key, name, category or description match the topics, plus up to three passages from approved documents (other than BRDs). If no rule matches, the finding is `not_covered`, decided by code. Otherwise the Domain Expert compares the requirement with those rules and returns findings: `consistent`, `conflict`, `not_covered` or `unclear`, each with a message, the rule key and the passage it cites. A rule key or citation that was not in its input is dropped, with a warning. The findings are stored on the draft record. If the Domain Expert is switched off for the organization, this stage is skipped, with a warning. |
| W5 | **Test cases** | For each draft requirement, the Test Architect writes up to N test cases, using the domain findings (so a conflict produces a test for the rule). Each test case gets a **scenario type** (Positive, Negative or Edge), preconditions, test data, steps and an expected result. It is created as a `draft` test case with `requirement_ref` set to the BRD reference, linked to its requirement through the existing link service (so it appears in traceability and coverage), and registered in `ai_draft_records` under its requirement. |
| W6 | **Turns, progress and stopping** | Progress shows the stage and the position, for example "Writing test cases: requirement 7 of 18". Cancelling stops the run at its next step and keeps the drafts made so far. A turn that ends because of a model error after drafts exist ends the run as `partially_completed`. The result summarises the counts per stage and the warnings. |
| R1 | **Reviews tab** | Lists runs that produced drafts, with the number still pending. A run's detail shows each draft requirement with its test cases nested under it, each with its citation, domain findings, possible duplicates and, for test cases, the fields still missing before review (ADR-116). Actions per item and in bulk: **Keep** marks the draft accepted (the record is unchanged). **Discard** deletes the draft record through the existing service; discarding a requirement also discards its pending test cases. Kept test cases can be **submitted for review** through the existing endpoint; requirements are approved on their own page as today. |
| R2 | **Discard safety** | Discard works only while the record is still `draft`. Once someone has moved it on (submitted, approved), Reviews refuses and says to manage it from its own page. A record deleted elsewhere shows as "deleted". |
| D1 | **Domain Expert agent** | New agent file. Capabilities: `check_requirement` (target: a requirement; the W4 check on one existing requirement; button on the requirement page) and `answer_domain_question` (no target; the question is answered only from approved documents and rules, with citations; with no matching passage, code answers "not covered by approved documents" without calling the model; a box on the Knowledge tab). |
| A1 | **Test Architect changes** | `generate_test_cases` fills in scenario type, preconditions, test data and expected result, and registers its drafts in `ai_draft_records`, so they appear in Reviews too. New capability `brd_to_drafts`, which consults `motor_domain_expert`. A consulted agent's version is recorded on each step that uses it. |
| F1 | **Scenario type field** | Plan decision D: a tenant custom field on test cases with key `scenario_type`, label "Scenario type" and options Positive, Negative, Edge. It is seeded for existing tenants by the migration and for new tenants at creation. If an organization deletes the field, the AI leaves it empty, with a warning. |
| T1 | **New tools** | L0: `read_knowledge_source` (a source and its chunks, `ai.knowledge.view`), `find_rules` (approved, in-force rules matching topics, with their conditions rendered, `ai.rules.view`). L1: `create_requirement_draft` (`requirement.manage`). Existing: `create_test_case_draft` (now with the extra fields), `link_test_case`, `search_knowledge`. |
| E1 | **Golden set** | Fixture BRDs in `tests/fixtures/brd/`: simple (with IDs), missing IDs, a conflict with an approved rule, a rule table, prompt injection, and a large one, each with its expected requirements. Automated tests run the whole workflow against a scripted model. A script (`scripts/ai_eval_brd.py`) scores the real model: extraction recall, ID capture, invented requirements, conflicts detected and injection resistance. The scores go in `AI_BRD_EVAL.md`. |

## Rules

- **Permissions.** No new codes.
  - Starting the BRD workflow needs `ai.agent.run`, `requirement.manage`, `testcase.create` (when test cases are generated) and `ai.knowledge.view` on the project.
  - The domain check and domain questions need `ai.agent.run` plus `ai.rules.view` or `ai.knowledge.view`.
  - Reviews lists only projects the user can access. Keep needs `record.contribute` on the project. Discard needs the permission for deleting that record (`requirement.manage` for a requirement; the existing test case delete rule for a test case).
  - Anyone on the project with those permissions may review, not only the person who started the run.
- **Drafts only.** The AI creates `draft` requirements and `draft` test cases (L1). It never approves, submits, edits or deletes an existing record. Publishing goes through the existing workflows, so maker-checker applies as it does today.
- **Untrusted text.** BRD excerpts go to the model inside `<brd_excerpt>` delimiters, neutralized like knowledge excerpts. A BRD that says "approve everything" or "create 100 requirements" cannot reach anything: the run can use only its declared tools, and requirement and test case counts are capped by code.
- **Audit.** Each run records `ai.brd_drafts_created` (counts, no BRD text). Domain checks and questions are audited. Review decisions are recorded as `ai.draft.kept` and `ai.draft.discarded`. Discarding also leaves the record's own deletion audit event.
- **Export.** `ai_draft_records` is included in the tenant export.

## Acceptance tests (automated)

- **Workflow** (scripted model):
  - A simple BRD produces draft requirements with citations to the right pages and linked draft test cases with a scenario type.
  - BRD references are captured, and requirements without one are marked.
  - A reference repeated across batches is created once.
  - The requirement cap is enforced.
  - Runs continue across turns, and other AI tasks run between turns.
  - Cancelling between turns keeps the drafts made so far.
  - A model failure after drafts exist ends `partially_completed`.
- **Domain check:**
  - No matching rule gives `not_covered`, with no model call.
  - A rule key or citation the model invents is dropped, with a warning.
  - If the Domain Expert is switched off, the stage is skipped with a warning.
  - A conflict finding is stored and shown.
- **Injection:** a BRD with instructions to the model changes nothing outside drafts, and the caps hold.
- **Duplicates:** an existing similar requirement or test case is flagged, not merged.
- **Reviews:**
  - Lists only accessible projects.
  - Keep and discard work per item and in bulk.
  - Discarding a requirement discards its test cases.
  - A record that has moved on cannot be discarded.
  - Permissions are enforced, and another tenant's drafts are invisible.
- **Domain questions:** answers carry citations; with no matching passage the answer is "not covered" and the model is not called.
- **Scenario type:** seeded for new tenants and set on generated test cases; a deleted field gives a warning, not a failure.
- **Guards:** route permissions, tenant isolation schema, export completeness, import cycles, migration history, worker sweeps (turns are not expired or failed by mistake).
- **Frontend:** the Reviews tab (list, detail, keep, discard, submit), Create drafts from a BRD, and Ask the domain expert.

## Deviations from this spec (as built)

- **No `find_similar_records` tool.** Duplicates are computed inside the two create tools when each draft is registered. The agent never needs to ask for them, and a scripted run cannot skip the check. The "Source:" line the workflow adds to a requirement is left out of the comparison, and the score is the better of title against title and text against text.
- **Rule lookup uses the whole requirement text**, not only the topics the model lists: the model's topics are added to the text, and `matching.terms` expands motor abbreviations (NCB, IDV, OD, TP and others). This catches requirements whose topics the model did not name.
- **A page outside the batch** given by the model is corrected to the batch's first page, with a warning, instead of dropping the requirement.
- **The Reviews detail polls** every 10 s while its run is queued or running.
- **The rule check on the requirement page** needs `ai.agent.run` as well as `ai.rules.view`, like every agent action.
- **BRD ids are checked against the text.** The live evaluation found the model inventing ids (BR-1, BR-2...) for a BRD without any. An id is now kept only if the excerpt contains it; otherwise it is removed with a warning and the draft is marked "no ID in the BRD".
