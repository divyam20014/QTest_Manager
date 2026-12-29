# AI platform Phase 4: insurance validation (spec)

Status: **built (2026-12-28)**; see "As built" at the end. Plan: `AI_INTELLIGENCE_AUDIT_AND_PLAN.md`, section 6. ADR-232 records the result.

## Goal

Two new agents check insurance figures and documents. Code does every calculation and every comparison; the model only explains a result or, as a last resort, finds a field that label matching missed.

- **Insurance Premium Validation** recalculates a premium from the organization's approved formulas and rates, then reconciles it with what each stage of the policy lifecycle shows: quotation, proposal, policy and financial ledger. It can also compare quotations from different insurers, component by component.
- **Policy Document Validation** extracts fields from generated documents (quotation, proposal, policy schedule, invoice, endorsement, cancellation) and compares them with the authorized data and with each other. Each field gets one of seven result types, with the page it came from.

## Constraints that shape the design

- **No invented numbers.** A premium is calculated only from an approved **premium plan** in force on the date asked about. A missing input, a rate the tables do not hold, or an ambiguous rate makes that step `incomplete`, and everything that depends on it too. With an incomplete total, no expected final premium is shown.
- **Money is `Decimal`.** Amounts are parsed from strings, never floats, and rounded only where the plan says, with the plan's rounding mode. Results are exact to the paisa.
- **Extraction failure is not absence.** A field that labels did not find on a document with unreadable pages is `unable to extract`, never `missing in document`.
- **A model finding never makes a mismatch alone.** A value found by the model is accepted only when the quote it gives appears in the page text. When it differs from the reference, the result is `requires manual review`, not `mismatch`.
- **The model is slow.** Calculations and comparisons run in well under a second. The optional explanation is one model call (40–140 s on CPU); document field search by the model is capped per run.

## Scope

| # | Item | Notes |
|---|---|---|
| P1 | **Premium plans** | A plan (key, name, insurer, product, description) holds versions. A version holds the plan definition (below), an optional applicability condition (the ADR-230 condition tree, for example `product eq private_car`), effective dates and an optional citation (a knowledge document and page, such as the insurer's rate card). Versions follow the insurance rule lifecycle exactly: draft, submitted, approved by someone other than the author (Admin excepted), rejected, retired; frozen once submitted (database trigger); one open version per plan; approving a version that starts inside an open-ended approved version ends that one the day before; other overlaps are refused. Permissions are the existing `ai.rules.view`, `ai.rules.manage` and `ai.rules.approve`. |
| P2 | **Plan definition** | JSON: `rounding` (default places and mode, required), `inputs` (dotted names with a type: money, number, string, boolean, date), `tables` (lookup tables: columns matched by equality or by half-open range, rows with a decimal value) and ordered `steps`. A step has a key, a label, an optional component (`od`, `tp`, `pa_cpa`, `addon`, `discount`, `ncb`, `gst`, `other`, `total`), an expression, an optional `when` condition and optional rounding. Expressions are JSON trees: `num`, `input`, `step`, `table`, `add`, `sub`, `mul`, `div`, `neg`, `pct`, `min`, `max`, `round`, `if`. Exactly one step is the `total`. Discounts and NCB are positive amounts that the total subtracts. Sizes, depth and references are checked on save, with the path of any error. |
| P3 | **Premium engine** | `calculate(definition, inputs)` returns each step's value, its formula in words, and status (`ok`, `not_applicable`, `incomplete`), the component amounts (the sum of their steps) and the missing inputs. No `eval`, no floats. A step whose `when` is false is `not_applicable` and worth 0; an unknown `when` is `incomplete`. A table with no matching row, or more than one, is `incomplete` with the values looked up. Division by zero is `incomplete`. |
| P4 | **Plan editor** | In **AI › Insurance rules**, a Premium plans section: the list, a plan's versions, a JSON editor with a live check and a readable view (tables as tables, steps as formulas), "Try" with sample inputs (the calculation shown step by step), submit, approve, reject, retire. |
| V1 | **Validate a premium** | Capability `validate_premium` (Premium Validation agent). Input: the facts, an optional plan key (otherwise the one approved plan whose applicability matches; none or several is refused with the candidates), the date (default today), a tolerance (default 1.00) and up to four stages. A stage has a name (`quotation`, `proposal`, `policy`, `ledger`), premium lines (component, label, amount) and an optional stated total, or a document from which its lines are extracted (D2). |
| V2 | **Component check** | Per stage: components the plan calculates that the stage lacks, components the stage has that the plan does not calculate, duplicate lines (same component and label), and a stated total that differs from the sum of the lines (as the plan's total formula combines them). |
| V3 | **Expected versus actual** | Per stage and component: expected (calculated), actual (the stage's lines), difference, status: `match`, `rounding_difference` (within the tolerance), `mismatch`, `missing`, `unexpected`, `incomplete` (no expected value), `not_applicable`. NCB and GST appear as their own components, with the formula and rate used. |
| V4 | **Lifecycle** | Each stage against the next one given (quotation → proposal → policy → ledger), per component: unchanged, changed (with the difference), dropped, added; a rounding difference is shown as such. |
| V5 | **Conclusion** | Decided by code: `reconciled`, `discrepancies_found` or `incomplete`, with the missing inputs and follow-up checks per discrepancy type. When `explain` is on and something differs, the model writes a short explanation from the computed table. An explanation that mentions an amount not in the table is dropped, with a warning. |
| V6 | **Compare insurer quotes** | Capability `compare_insurer_quotes`. Input: two to six quotes (insurer, lines, optional stated total, optional plan key). Output: a component × insurer table, the lowest and highest per component, the spread, each quote's internal total check, and, for quotes with a plan, expected versus actual. |
| D1 | **Documents to validate** | New knowledge document types: `quotation`, `proposal`, `policy_schedule`, `invoice`, `endorsement`, `cancellation`. They are uploaded and extracted like any knowledge document, but they are evidence, not knowledge: they cannot be approved, and search never returns them, so their personal data never reaches a domain answer. |
| D2 | **Field extraction** | A catalogue of motor insurance fields (insured, vehicle, policy, premium, nominee, appointee, CPA), each with a type, label variants and a value pattern. Labels are matched per page (`Label: value`, `Label value`, or the value on the next line); the value is parsed by type (registration number, VIN-style chassis number, amounts, dates in common Indian formats, policy period ranges, yes/no, lists of add-ons). Several different values for one field in one document is an ambiguity. |
| D3 | **Validate documents** | Capability `validate_policy_document`. Input: one to six documents with their role, the reference (authorized) values by field key, optionally the fields to check, the fields that do not apply, and whether the model may search for fields the labels missed (`use_model`, default on). Per field and document: the value found, page, evidence line, method (label or model), the reference value, the result type and the confidence or limitation. |
| D4 | **Result types** | `match`, `mismatch`, `missing_in_document`, `missing_in_source`, `unable_to_extract`, `not_applicable`, `requires_manual_review`. Comparison is by type: names ignore case, spacing, punctuation and honorifics, and a near match (≥ 90 similar) is `requires_manual_review`; identifiers ignore spaces and hyphens; amounts compare as decimals; dates as dates; lists as sets. Appointee fields are `not_applicable` when the reference nominee is 18 or older. A field a document role does not normally hold (a nominee on an invoice) is not reported missing. |
| D5 | **Cross-document check** | For each field found in two or more documents with different values: the values, documents and pages. |
| D6 | **Overall result** | `passed` (everything checked matches or does not apply), `failed` (any mismatch or missing in document), `needs_review` (otherwise). Lists of mismatches, missing fields, manual-review items and inconsistencies. |
| A1 | **Agents** | `premium_validation` (capabilities `validate_premium`, `compare_insurer_quotes`) and `policy_document_validation` (`validate_policy_document`). New L0 tools: `find_premium_plan`, `calculate_premium` (`ai.rules.view`), `read_document_fields` (`ai.knowledge.view`). No new permission codes. |
| U1 | **Checks tab** | New **AI › Checks** tab with three forms (premium, quote comparison, documents) and their reports. The forms accept pasted JSON for bulk input. Runs also appear in Tasks. |
| E1 | **Golden set** | Premium fixtures checked to the paisa (several plans and inputs, rounding modes, NCB eligibility, missing inputs, ambiguous tables). Document fixtures (text and PDF) with expected fields, formatting variants that must still match (false-mismatch checks), scanned pages (unable to extract), absent fields (missing in document) and prompt injection. A live script scores the model's explanation and field search; results in `AI_INSURANCE_EVAL.md`. |

## Rules

- **Permissions.** Premium plans: `ai.rules.view` to see and try, `ai.rules.manage` to write, `ai.rules.approve` to decide. Premium validation and quote comparison: `ai.agent.run` and `ai.rules.view`. Document validation: `ai.agent.run` and `ai.knowledge.view`, with the documents' own project visibility. Uploading documents to validate: `ai.knowledge.manage`, as for any knowledge document.
- **Audit.** Plan changes and decisions are audited like rule versions. Runs record counts and results only: no names, numbers or addresses in audit metadata or step details (G11). Extracted values live only in the run's result.
- **No writes.** Neither agent creates or changes any record. They are L0 only.

## Not in this phase

- Ledger or policy records inside QTestHub: the lifecycle data is supplied per run.
- OCR of scanned pages (they are reported as unable to extract).
- A grid editor for rate tables (JSON with a readable view instead).
- Report export (the run result is JSON and printable from the screen).

## As built

Built as specified, except:

- **One definition per plan version, no separate rate-table tables.** The plan definition holds its tables, so tables and formula are approved together. The lifecycle code that rules and plans share moved to `app/services/ai/versioning.py`.
- **Documents to validate reuse the knowledge upload.** There is no second upload path: a document with one of the six new types is stored and extracted like the others, but field extraction reads the stored file's own lines page by page (`insurance_fields.read_lines`), not the search chunks. Chunking joins short lines and lifts all-caps lines out as section headings, which loses `Label: value` pairs.
- **A stage with lines but no stated total** compares the sum of its lines with the expected total, labelled "Total premium (sum of the lines)". Reporting the total as missing turned every complete check into "discrepancies found".
- **The explanation prompt lists only what differs.** Matching components are named without amounts. This makes the prompt shorter and leaves the model fewer numbers to misuse. The invented-number guard checks against the text the model saw.
- **Overall document result.** `failed` also on a cross-document inconsistency; `unable_to_extract` gives `needs_review`; `missing_in_source` is informational.
- **U1.** The tab is **AI › Insurance checks**. Premium lines are entered as text, one `component, label, amount` per line, and authorized values as `field.key: value` lines or a JSON object. Inputs are JSON.
- **E1.** Premium fixture `tests/fixtures/premium/private_car_plan.json` with a hand-worked case: total 21361, and GST 3258.41 with half-up rounding or 3258.40 with half-even. Document fixtures are a two-page schedule (it includes an injection line and an unlabelled CPA sentence) and an invoice, read as text and drawn as PDF and DOCX in the tests. Live model scores: `AI_INSURANCE_EVAL.md`.

