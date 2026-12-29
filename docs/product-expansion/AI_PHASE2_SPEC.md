# AI platform Phase 2: documents, knowledge and insurance rules (spec)

Status: **built (2026-12-27)**, awaiting the owner's review. Plan: `AI_INTELLIGENCE_AUDIT_AND_PLAN.md`, section 6. ADR-230 records the result.

Differences from the draft below, decided during the build:
- The approve permissions go to roles holding `testcase.approve` (Admin, Manager, QA Lead), not `tenant.settings.manage`, which only Admins hold: maker-checker needs two real people.
- The upload limit is 15 MB, not 20 MB, so an upload fits under the proxies' 20 MB request limit.
- A project that has knowledge documents cannot be deleted (like one with test cases); archive it instead.
- Knowledge files count towards the plan's storage allowance, alongside attachments.
- Retrieval measured recall@5 1.00 and MRR 0.86 on the fixtures (`AI_RETRIEVAL_EVAL.md`); no pgvector.

## Goal

Agents need two things they cannot get from the model: the organization's own documents, and its approved insurance rules. Phase 2 builds both as plain, deterministic services: a **knowledge base** (upload, text extraction, chunking, full-text retrieval with citations, document versions) and an **insurance rule engine** (versioned condition rules with maker-checker approval and effective dates). Two new tabs, **AI › Knowledge** and **AI › Insurance rules**, manage them. Agents use them through two new read-only tools. No model call is involved in extraction, retrieval or rule evaluation.

## Scope

| # | Item | Notes |
|---|---|---|
| K1 | **Upload** | PDF, DOCX, TXT and MD, up to `AI_KNOWLEDGE_MAX_BYTES` (default 15 MB, below the proxies' 20 MB request limit). Same safety checks as attachments: extension allowlist, content signature, malware scan hook, storage quota. The file is stored through the existing storage backend. A source is tenant-wide, or belongs to one project. Metadata: title, document type, version label, effective dates. |
| K2 | **Extraction** | A background job (`knowledge_extract`, main worker lane, not the AI lane) extracts text **page by page** for PDF (`pypdf`), by paragraph and heading for DOCX (standard library zip + `defusedxml`, so no native XML library is added), and by paragraph for text. A PDF page without a text layer (a scan) is recorded as **unreadable**, never guessed: the source becomes `partial` and lists those pages. Encrypted PDFs, broken files, too many pages (`AI_KNOWLEDGE_MAX_PAGES`, default 500) or a DOCX that expands too far (zip-bomb guard) end as `failed` with a reason. |
| K3 | **Chunks** | Text is split into chunks of about 1,200 characters on paragraph boundaries, keeping the page number and the nearest heading. Each chunk has a Postgres `tsvector` (generated column, GIN index). |
| K4 | **Lifecycle** | `draft` → `approved` → `superseded` or `retired`. Only approved, in-date sources are retrieved. Uploading a **new version** of a source links it (`supersedes_id`); approving it marks the old one superseded. Approval follows maker-checker: nobody approves their own upload, Admin excepted (same rule as repository approvals, ADR-165). |
| K5 | **Retrieval** | `websearch_to_tsquery` ranked with `ts_rank_cd`. Filtered by tenant (RLS), status `approved`, effective date, document type, and project: a user sees tenant-wide sources plus sources of projects they can access. Every hit returns a **citation**: source id, title, version label, page, section, chunk id. |
| K6 | **Untrusted text** | Retrieved text is always passed to a model inside `<document_excerpt>` delimiters, with any delimiter-like text inside it neutralized. A document can say anything; it cannot reach a tool (Phase 1 tool boundary). |
| K7 | **Retrieval quality** | A fixture set (motor-insurance documents written for the tests, plus 20 questions with the chunk that answers each) measures recall@5 and MRR. The result is recorded in `AI_RETRIEVAL_EVAL.md` and decides whether pgvector is needed (plan decision C). |
| R1 | **Rules** | `insurance_rules` (key, name, category, description) and `insurance_rule_versions` (immutable once submitted). A version has an **applicability** condition (when the rule applies), a **requirement** condition (what must hold), an outcome when the requirement fails (`fail`, `refer` or `warn`) with a message, effective dates, and an optional citation to an approved knowledge source and page. |
| R2 | **Conditions** | JSON trees: `all`, `any`, `not`, and leaves `{fact, op, value}`. Operators: `eq`, `ne`, `lt`, `lte`, `gt`, `gte`, `in`, `not_in`, `between`, `exists`, `not_exists`, `contains`. Values are numbers (compared as `Decimal`), strings, booleans or ISO dates. Fact names are dotted keys (`vehicle.age_years`); a suggested motor-insurance fact list is shown in the editor but not enforced. Depth and size are capped. |
| R3 | **Evaluation** | Deterministic, three-valued. A missing fact makes the result **incomplete** and lists the missing facts; it never assumes a value. Per rule the result is `pass`, `fail`, `refer`, `warn`, `not_applicable`, `incomplete` or `no_approved_version`, with the rule key and version, the message, the citation and a trace of every leaf. Evaluation uses the version approved and in force on the `as_of` date (default today). |
| R4 | **Rule lifecycle** | `draft` → `pending_approval` → `approved` or `rejected`; an approved version can later be `retired`. Editing an approved rule means a new draft version. Maker-checker as for documents. Approving a version whose start date falls inside an open-ended approved version ends that version the day before; any other overlap is refused. A draft can be **tested** against sample facts before it is submitted. |
| T1 | **Agent tools** | Two L0 tools: `search_knowledge` (retrieval with citations, project-scoped to the run's target) and `evaluate_rules` (rule evaluation). Their steps record citation and rule-version ids. No agent declares them yet; Phase 3 agents will. |
| U1 | **Frontend** | **AI › Knowledge**: list with filters (status, type, project), upload, new version, detail (metadata, extraction result, unreadable pages, chunk preview), approve, retire, delete a draft, and a search box that shows hits with citations. **AI › Insurance rules**: list with filters, rule detail with versions, a JSON condition editor with live validation, a readable rendering and the suggested facts, a test panel, submit, approve, reject, retire. |

## Rules

- **Permissions** (organization-level, all new):
  - `ai.knowledge.view`: every role. Project sources still need access to the project.
  - `ai.knowledge.manage` (upload, edit drafts, new versions, delete drafts, retire): roles holding `requirement.manage`.
  - `ai.knowledge.approve`: roles holding `testcase.approve` (Admin, Manager, QA Lead), so maker-checker works between real people; `tenant.settings.manage` is Admin-only.
  - `ai.rules.view`: every role.
  - `ai.rules.manage` (create rules, draft and submit versions, test): roles holding `requirement.manage`.
  - `ai.rules.approve` (approve, reject, retire): roles holding `testcase.approve`.
- **Immutability.** A submitted rule version and an extracted chunk never change. Changes are new versions.
- **Audit.** Source uploaded, extracted, approved, superseded, retired and deleted; rule created; version submitted, approved, rejected and retired. No document text in audit metadata.
- **Privacy.** Documents are processed locally. Erasing a user keeps sources and rules (organization records) and shows the uploader as the erased user, as for attachments.
- **Export.** Sources (metadata), chunks, rules and rule versions are in the tenant export. Files are not, as for attachments.

## Acceptance tests (automated)

- **Upload:** allowed types are accepted, other types, signature mismatches, empty and oversize files are refused; quota and malware hooks apply.
- **Extraction:** PDF pages keep their numbers; a page without text is unreadable and the source is `partial`; DOCX headings become sections; encrypted, broken and zip-bomb files fail cleanly.
- **Retrieval:** only approved, in-date sources; project sources hidden from users without project access; another tenant's sources invisible; superseded sources excluded once the new version is approved; citations point to the right page.
- **Prompt injection:** instructions inside a document stay inside the delimiters; a crafted closing delimiter is neutralized.
- **Lifecycle and maker-checker:** own upload or own rule version cannot be approved (Admin excepted); approving a new version supersedes the old one.
- **Rule engine:** every operator; `all`/`any`/`not` with unknowns (three-valued logic); missing facts give `incomplete`; Decimal comparison (no float error); dates; applicability; effective dates and `as_of`; overlap handling on approval; invalid trees are refused with the path of the error; depth and size caps.
- **Tools:** `search_knowledge` and `evaluate_rules` run as the initiating user and record citations and rule versions on the step.
- **Retrieval quality:** recall@5 and MRR on the fixture set are at or above the recorded baseline.
- **Guards:** route permissions, tenant isolation schema, export completeness, import cycles, migration history.
- **Frontend:** Knowledge and Insurance rules tabs (list, upload, approve, condition validation, test panel).

## Not in Phase 2

- Agents that use the knowledge base and rules (Phase 3: Test Architect on BRDs, Motor Insurance Domain Expert).
- Rate tables and the premium engine (Phase 4).
- OCR of scanned pages. They are reported as unreadable.
- Semantic (vector) search, unless the K7 measurement shows full-text search is not good enough; that would need your approval because it changes the database image.
