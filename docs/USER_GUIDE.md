# Q-Vera — User Guide

Written for the people who use Q-Vera day to day inside a customer
organization. The guide is split by role. In the app (**User Guide** in the
sidebar) you only see the parts that match what your role allows: everyone sees
**Getting started** and **For Testers**; people who manage projects and runs
also see **For Managers**; Admins also see **For Admins**.

## Getting started

### Signing in

If you were invited, you receive an invite link (by email, or directly from
your Admin in non-production test environments). Open it and set your own
password to activate your account; there is nothing to sign in with until you
do. Otherwise sign in with the email and password your Admin gave you. Your email and
password are on the same screen; if the same details work in more than one
organization you then choose which one.

**Forgot your password?** On the sign-in screen choose *Forgot your password?*,
enter your email and open the link we send (it works once and expires in 30
minutes). The page answers the same whether or not the address has an account.
If an Admin reset your password for you, you are asked to choose your own
before you can do anything else. Creating an organization asks only for its name, your name, your work email and a password; the
main line of insurance is set later under **Settings**, and the first Admin confirms their
email by opening the link sent at signup before the first sign-in. Until you create your first
project, the Dashboard shows one **Create your first project** button and the getting-started
checklist instead of empty figures.

If your organization requires MFA, you are asked for a one-time code after your
password (delivered by email, or shown on screen in non-production test
environments).

Your role (Tester, Manager, Admin, or a custom role) decides what you can see
and do. It is set by your Admin and is not something you change yourself.

### Finding your way around

Everything starts from the **sidebar** on the left (a bottom bar with a **More**
menu on a phone). It has three parts:

- **Dashboard** and **My Work**.
- **The project you chose at the top**: its Overview, Work items, Test Cases, Test
  Runs, Defects, Reports, Releases and Team. With **All projects** chosen, this part
  has the lists that cover every project: Test Cases, Test Runs, Defects and Reports.
- **Your organization**: Projects, Test Library, AI and Admin.

**User Guide** and **Profile** sit at the bottom. Entries your role cannot open are
not shown. This is the **Single sidebar** layout, the default. Your Admin can choose
another one (see "Layout" under Admin), where the sidebar is grouped under headings
such as **Test Management** and each project has a row of tabs instead. Where this
guide says a project's **tab**, look for the same name in the sidebar; **Plan** is
called **Releases** there.

 The queue of cases waiting to be executed is the
**Active executions** view of **Test Runs** (opened from **Test Runs** or **My
Work**; Test Runs stays highlighted while you are in it), and the compliance
report is the **Compliance** tab of **Reports**. Search (Ctrl/Cmd+K) finds both.
The old `/execution` address still works and lands on Active executions. The small number beside **Defects** is your open defects and the one
beside **My Work** is what is waiting on you (see below); both come from live
data and are announced to screen readers when they change.

A quick map of where things live:

- **What is waiting on me?** My Work, or the Dashboard's attention list.
- **One project's numbers, plans, people and settings?** Projects, then the
  project. Its header has a **project switcher** (search by name; your recent
  projects come first and you stay on the same tab where the other project has
  it), and the sidebar lists its pages: the Overview dashboard, Work items (with the
  requirements, backlog and sprints), Test Cases (with suites), Test Runs (with test
  plans), Defects, Reports (with traceability), Releases and Team. Activity and
  project Settings open from the two icons in the header.
- **The same records as a board or a calendar?** The **List / Board / Calendar**
  switch above Defects, Test Cases and Test Runs (see "Views" below).
- **Something I use often?** Star it (Favourites) or find it under Recent.
- **Anything at all?** Ctrl/Cmd+K, the command palette.
- **Changing the menus for everyone?** Admin > Layout (admins only).

In the layouts with headings, select a heading (for example **Test Management**) to
collapse or expand that part of the menu. The page you are on stays visible, and a
collapsed heading shows the count of anything waiting inside it. **Reports** and **Admin**
also have an arrow on the right that opens a submenu of their pages. The sidebar
remembers what you left open.

Use the arrow button at the left of the header to shrink the sidebar to an icon
rail. In the rail every entry has a tooltip. On a phone the sidebar becomes a
bottom bar with **Dashboard**, **My Work**, **Projects**, **Test Runs** and
**More**; Test Cases, Defects (with their open count), Reports and Admin are under **More**. When a row
of tabs is wider than the screen, an arrow at its edge shows there is more to
swipe to.

**Working in one project.** The top of the sidebar shows **All projects** or the
project you are working in. Choose a project there (or just open one) and the
sidebar's **Dashboard**, **Test Cases**, **Test Runs**, **Defects** and **Reports**
show that project; the page you are on switches to it too, exactly as with the
switcher in the project header. The number beside **Defects** counts the open
defects of the chosen project. Choose **All projects** to see everything again.
The choice is remembered on this device for you; it only changes what the pages
show, never what you are allowed to see. In the narrow icon-only sidebar it is
the folder button at the top, and on a phone it is at the top of **More**.

The header is one calm row: the sidebar button and the breadcrumb on the left
(only the current page on a phone), one search field in the middle, **+ New** (a
test case, run, defect, requirement, task, sprint, test suite, release or project, as your role allows; inside a project the task, requirement, sprint, suite and release go to that project, and the Plan page focuses or opens the form for the one you chose), the
notification bell and your account menu on the right. The search field (or
Ctrl/Cmd+K) opens the command palette: type to find test cases, defects,
requirements, projects and test runs, to start something new, or to jump to any
screen you can open, including Dashboards and Metrics and, inside a project, its
Plan, Backlog, Sprints, Traceability matrix and Team. **Keyboard shortcuts**
is in your account menu as well as on **?**. **Metrics** is also a tab of Reports.

### Where records open

A requirement, test case, test run or defect opens **inside its project**: the
project name stays above it, and the page it belongs to is marked as the current one
in the sidebar (or in the project's tabs). Links you saved or were sent before (a bookmark, a favourite, a
notification) still work; they take you to the same record in its project. The
lists that span every project (Defects, Test Runs, Test Cases in the sidebar) are
unchanged.

### My Work

If your role is Tester, the first time you open the home page in a browser
session you land on **My Work** instead of the Dashboard. The Dashboard is still
one click away (the **Dashboard** link or the logo), and managers and admins
always land on it.

**My Work** is one page of what is waiting on you, with a tab each for **Run
cases** (assigned to you and not finished, grouped as In progress, Failed -
retest, Blocked and Not run; each one opens the Execution Console), **Work items**
(tasks and sub-tasks assigned to you, from every project you can open, until
they are done; overdue ones first, then by due date),
**Defects** (open defects assigned to you or reported by you) and **Reviews**
(test cases submitted for review with you named as the reviewer). It only reads
data; nothing is stored for it. You see only what your role and project access
already allow.

### Favourites and Recent

Select the star beside the title of a project, test case, test run, defect or
requirement to add it to **Favourites** in the sidebar; select it again to
remove it. **Recent** lists the last eight of those pages you opened. Both are
yours alone and follow you to other browsers and computers when you sign in: they
are saved to your account a moment after you change them. The first time a browser
syncs, what it already held is merged in, so nothing you pinned earlier is lost;
after that the saved list is the one that counts, so removing a favourite on one
computer removes it everywhere. If you change them on two computers at once, the
last change saved wins. If the server cannot be reached, the lists still work in
that browser and catch up later. If a saved record has since been deleted, its
link will say it is not found; use the small x beside it in the sidebar to remove
it.

### Appearance

Open your account menu (your initials at the right of the header, or More on a
phone) and select **Appearance** to
pick System, Light, Dark, Cobalt & Sunshine, Sage & Tangerine, Indigo & Aqua
or Custom. The change applies at once, including the sign-in page. Custom opens
"Create your theme": pick a light or dark base, a primary and an accent colour
and an optional surface tint. The theme is adjusted automatically to meet WCAG
AA and you are told when a colour had to change. You can keep up to three named
custom themes. The choice is remembered in this browser only, not in your
account. The same menu has **My Account**, **Ask AI** and **Sign out**.

### Notifications

The header bell shows unread notifications, among them: someone @-mentioned
you in a comment, a test case or run case was assigned to you, a defect you
reported was **fixed** (so you can retest it without waiting) or closed, a
**task was assigned to you**, and, for the project's manager, a **release was
signed off**. You are never notified about your own action. The bell updates by
itself, so you do not need to refresh. Clicking a notification marks it read
and opens the record, including a task or release inside its project.

### Your account

Open **Profile** to see your own details, your own audit history (every change
recorded against your account) and to change your password. Your Admin can
deactivate your account. When you leave the organization, they can pseudonymize
your personal details while keeping the historical record: your past edits and
audit entries remain, attributed to an anonymized placeholder instead of your
name and email.

### AI agents and tasks

If your organization has AI switched on, AI helps in a few places:
- **Generate with AI** on a requirement writes draft test cases, each with a
  scenario type (Positive, Negative or Edge).
- **Check against insurance rules** on a requirement compares it with your
  organization's approved rules.
- **Create drafts** on a BRD turns it into draft requirements and test cases.
- **Review with AI** on a test case suggests improvements.
- **Analyze change** on a requirement flags linked test cases to re-check.
- **Analyse with AI** on a defect checks what it is missing, finds possible
  duplicates and the test cases to rerun, and suggests a severity, priority and
  possible cause.
- **Ask AI** in the top bar answers questions about your data.
- **Write report** on the **AI** page, under **Activity > Reports**, writes a status
  report for a project.

Everything AI produces is a suggestion or a draft for you to check.

If your admin has switched on **Allow external AI**, writing and reviewing test
cases and analysing defects may use an outside AI model, which is faster. The task's
steps show which model answered. All other AI tasks stay on your own server.

The AI model runs on your organization's own server, so a request usually takes
1–2 minutes. While it works, the dialog shows what it is doing. You can close the
dialog: the work carries on, and you find it on the **AI** page under
**Activity > Tasks**, with its result, the steps it took, and a **Cancel task**
button while it runs.

The **AI** page has up to four tabs, depending on your role. A tab with several views
has a switch for them at the top:
- **Agents**: **All agents**, and **Analytics** if you manage AI agents.
- **Activity**: **Reviews**, **Reports** and **Tasks**.
- **Knowledge**: the documents agents may quote.
- **Insurance**: **Checks**, **Rules** and **Premium plans**.

The **Agents** tab lists each AI agent, what it can do, and its limits. At the
top it shows the last 30 days: how many AI tasks ran, how long they usually take,
how many drafts wait for review and how many suggested changes wait. If you manage
AI agents you see the whole organization; otherwise you see your own work.

Under a finished AI result (in a task, a defect analysis or a status report),
**Was this helpful?** lets you rate it **Helpful** or **Not helpful**. Not helpful
saves at once and then lets you pick what was wrong (wrong, incomplete, made
something up, too slow, other) and add a comment. Select the same button again
to take your rating back. Your organization sees how many people found each AI
task helpful, never who rated what.

#### Knowledge documents

The **Knowledge** tab on the **AI** page holds documents that AI agents may quote:
policy wordings, product notes, BRDs, rate cards and regulations. Anyone can
search the approved ones. Each result shows the document, its version, the page
and the heading it comes from.

To add a document (your role needs permission to upload knowledge documents):
1. Select **Add document** and choose a PDF, Word (.docx), text or Markdown file
   of up to 15 MB.
2. Give it a type, and optionally a title, a version (for example 2026) and the
   dates it is in force. Choose a project if only that project's members should
   see it.
3. The text is read in the background. Pages that are scanned images have no
   text to read. They are listed as unreadable, and agents will not see them.
4. Someone other than you, whose role may approve knowledge documents, approves it. Until then it
   is a draft and is not searched.

For a new edition, open the approved document and select **Upload new version**.
When the new version is approved, the old one is marked superseded and drops out
of search. **Retire** takes a document out of search without replacing it.

#### Insurance rules

**Insurance > Rules** on the **AI** page holds your organization's rules, for example "an
individual owner-driver needs a valid licence and personal accident cover". The
check is exact, with no AI involved. Agents and people can check a set of facts
against the approved rules. A rule that does not apply says so. If a fact it
needs is missing, the result is **Incomplete**, with the missing facts listed:
the rule never assumes a value.

Writing a rule (your role needs permission to create insurance rules):
1. Select **New rule**. Give it a name, a key such as `cpa.owner_driver` and a
   category.
2. Write the first version:
   - **Applies when**: optional; leave it empty if the rule always applies.
   - **Requires**: what must hold.
   - **When it does not hold**: fail, refer to underwriter or warning, with a
     message.
   - The dates it is in force, and optionally the approved document and page it
     comes from.

   Conditions are JSON, and the editor shows how yours reads as you type, for
   example `vehicle.age_years ≤ 15`.
3. Use **Try with facts** to check it, then **Submit for approval**.
4. Someone other than the author, whose role may approve rule versions, approves or rejects it,
   giving a reason for a rejection.

A submitted version cannot be changed. To change a rule, write a new version.
When a new version is approved, the previous one ends the day before the new one
starts.

#### Premium plans

On the **AI** page, open **Insurance > Premium plans**. A premium plan holds
one insurer product's rate tables, formula steps and rounding, written as JSON.
The editor checks it as you type and shows each step as a formula, for example
`vehicle.idv × 3.1%`. **Try with inputs** shows the calculation step by step.
Plans are submitted and approved like rules. Premium checks use only approved
plans: when an input or a rate is missing, the result says **Incomplete** and
lists what is missing instead of estimating.

#### Insurance checks

**Insurance > Checks** on the **AI** page has three checks; choose one under **What to
check**. The system
does all the arithmetic and comparison; the AI only adds an optional
explanation, marked as such.
- **Premium**: give the inputs (for example IDV and engine capacity) and the
  amounts on one or more stages (quotation, proposal, policy, ledger), one line
  each as `od, Basic OD premium, 16415.00`, or pick an uploaded document. Each
  component shows expected, actual, difference and a status; changes between
  stages are listed, with follow-up checks. Differences up to the tolerance
  (default 1.00) are rounding differences.
- **Insurer quotes**: two to six quotes side by side, with the lowest and the
  spread per component, and each quote's own total checked.
- **Documents**: upload the documents on the **Knowledge** tab with a "to
  validate" type, then pick them here and give the authorized values, one per
  line as `insured.name: Ramesh Kumar Sharma` (the field keys are listed under
  the box). Each field shows what was found, on which page, and one of: match,
  mismatch, missing in document, missing in source, unable to extract, not
  applicable, requires manual review. A value only the AI found is used when its
  quote is on the page, and a difference it finds goes to manual review, never
  straight to mismatch.

#### Drafts from a BRD

Upload the BRD in the **Knowledge** tab with the type **BRD**. Once its text is
read, open it and select **Create drafts** (your role needs permission to manage
requirements). Choose the project if the BRD is for the whole organization,
whether to draft test cases too, and how many per requirement (1–3).

The AI Test Architect then works in the background:
1. It reads the BRD a few pages at a time and creates each requirement it finds
   as a **draft**. The description ends with the page it came from and the BRD's
   own ID, or says the BRD gave none.
2. The Motor Insurance Domain Expert checks each requirement that states a
   business rule against your approved insurance rules. If no approved rule
   covers it, it says so: it never makes a rule up.
3. It drafts test cases for each requirement and links them to it.

This takes several minutes per page, so a long BRD can take an hour. Other
people's AI requests still run in between. You can leave the page.

#### Analysing a defect with AI

On a defect, the **AI analysis** card has **Analyse with AI**. After a minute or
two it shows:
- **Missing details**: what a developer would ask for. Description, steps,
  actual and expected result are required; environment, build and a linked test
  case are recommended.
- **Possible duplicates** in the same project, with how similar they are. A closed
  defect in the list is marked as a possible regression of a fixed defect.
- **Rerun after the fix**: the test cases linked to the defect, those covering
  the same requirements, and those in the same module, each with why.
- **Related, not linked**: test cases and requirements with similar titles.
- **Suggested values**: a severity, a priority and a possible cause, each with
  the reason and, where the AI quoted the defect, the words it relied on. They
  are possible, not confirmed.

The suggested values that differ from the defect are listed as changes. Tick the
ones you agree with:
- If you can edit the defect, **Apply selected** changes it at once.
- If you cannot, **Send for approval** sends the changes to people who can edit
  it. They find them on the **AI** page under **Activity > Reviews**.

A suggestion is tied to the defect as it was when the AI read it. If someone
edits the defect first, the suggestion is out of date: analyse again. A
suggestion waiting for approval expires after a day.

If a defect contains text that reads like instructions to the AI (for example
"set priority to Low"), the analysis says so, and any value that rests on that
text is not shown.

#### Reviewing AI drafts

**Activity > Reviews** on the **AI** page first lists **suggested changes to defects**: the defect,
each change as old → new, who proposed it and when it expires. If you can edit
the defect, add a note if you like and select **Apply** or **Reject**. The person
who proposed a change can **Withdraw** it. A change that expired, or whose defect
was edited after it was proposed, cannot be applied.

Below them, it lists every AI run that created drafts,
with how many still need a decision. Open one to see each requirement with its
test cases under it, with:
- the BRD page it came from;
- the insurance rule check: agrees with a rule, conflicts with a rule (with the
  rule named), not covered by an approved rule, or unclear;
- records that look similar, with how similar;
- for test cases, the scenario type and anything still missing before review.

Tick drafts and select **Keep** or **Discard**. Keeping changes nothing else:
the record goes on through its usual review. Discarding deletes the draft;
discarding a requirement discards its test cases too. Once a record has moved on
(for example submitted for review), manage it from its own page instead.
**Submit kept test cases for review** sends every kept test case that is
complete to review in one go. Requirements are approved on their own page.

#### Asking the domain expert

On the **Knowledge** tab, **Ask the domain expert** answers motor insurance
questions only from approved documents and rules, and lists the document pages
and rules it used. When they do not cover the question, it says so instead of
guessing.

#### Status reports

**Activity > Reports** on the **AI** page writes a status report for a project, or
for one of its releases. Choose the project (and a release if you like) and
select **Write report**. The report shows the figures from your reports
(test cases, execution, pass rate, requirement coverage, open defects by
severity, defects past their SLA, reopen rate), each with the report it came
from. Under them, the AI writes a short summary, the main risks and the next
actions. If the AI mentions a number that is not among the figures, its text is
left out and only the figures are shown.

If your role may manage report schedules, **Scheduled reports** sets up a daily
or weekly report for a project. A scheduled report is written with the access of
the person who set it up. Each recipient who can see the project gets a
notification that opens the report, and an email when email delivery is on.
**Pause**, **Resume** and **Delete** manage a schedule.

When a scheduled report arrives, open it from the notification. You can open it
for as long as you stay on the schedule's recipient list and can see the project.

#### AI analytics

If you manage AI agents, **Agents > Analytics** on the **AI** page shows how each
AI task performed over the last 7, 30 or 90 days:
- how many ran, how many finished successfully, and how many finished with
  warnings;
- how long they usually take, and how long the slowest tenth take;
- how many ratings they got, the share rated helpful and the most common reasons
  for not helpful;
- for drafts, the share kept; for suggested defect changes, the share applied;
- **Measured score**: how the task scored the last time it was tested on sample
  files, with the date and the model.

**By agent version** lets you compare a new version of an agent with the one
before it. Analytics shows counts and times only, never the content of a task or
a comment.

### Release freezes

If your organization has set a release freeze, a banner shows the reason and
when it ends. While it is active, changes covered by the freeze (for example
editing test cases or recording results) are refused with the same reason. You
can still view everything and run reports. Admins are not affected.

## For Testers

Testers find, run and report on tests. This part explains each module, how to
use it, and what is limited for you.

### Dashboard

Your landing page. It shows project status and domain rollups, four clickable
cards (Pass rate, Active runs, Open defects, Test cases) with the change since
30 days ago, the execution trend, what needs attention and your recent
activity. The **View** switcher at the top moves between the built-in
**Overview** and any dashboards you or your team have made. A Tester can open
the team default dashboard and read it, but cannot create or edit dashboards of
their own unless a custom role allows it. Widgets show only data you could see
elsewhere; a project you cannot access shows "No access to this project".

### Projects

A project is the container for test cases, defects and requirements. You see
the projects you are assigned to. Opening one shows its **Overview** (summary
tiles, release readiness, trends and risk widgets, read only). The buttons on
the Overview (**New test run**, **New test case**, **Report defect**) take you
straight there for this project. You only see the buttons your role allows.
Creating and configuring projects is a Manager task.

#### The project workspace

Every page of a project shares one header. Its pages are in the sidebar, or in a row
of tabs under the header on a phone and in the other sidebar layouts. The header shows
the project name, its status and priority, the owner, how many of its test cases
are approved (a bar and the real counts; "0 test cases" when there are
none), a star to add the project to your Favourites, and (if you can edit the
project) a gear that opens its Settings. The small up-down button beside the name
is the **project switcher**: type to search, recent projects come first, and
choosing one keeps you on the same tab when the other project has it, otherwise
it opens that project's Overview.

In the **Single sidebar** layout (the default) the pages are **Overview**, **Work
items** (with the requirements, backlog and sprints), **Test Cases** (with a **Suites**
tab), **Test Runs** (with a **Test plans** tab), **Defects**, **Reports** (with
**Traceability**), **Releases** (releases, builds, milestones and workload) and
**Team**. An old link to a section of Plan opens its new home.

In the other layouts the tabs are **Overview**, **Work items** (tasks, sub-tasks and the requirements in
them), **Test Cases**, **Test Runs**, **Defects**, **Reports**, **Plan** and
**Team** (members and project roles). **Plan** (it was called Planning) holds
everything that plans the work as sub-tabs: **Suites & plans**, **Sprints**,
**Backlog**, **Requirements**, **Milestones**, **Workload** and **Releases &
builds** (managers can edit a release's name, target date, status and notes).
Sprints, Backlog and Requirements are the same views as on the Work items tab, with
the same rights; they are here so planning is in one place. A link such as
`.../test-plans?section=sprints` opens a sub-tab; the address `/test-plans` is
unchanged, so old links still work. Two icons in the project
header open the rest: **Project activity** (what changed recently, plus the
newest test cases and defects) and, for people who can edit the project,
**Project settings** (project details, tabs and deleting the project). Small
numbers beside Test Cases, Test Runs and Defects are the real counts (defects are
the open ones). Defects and Reports open the usual Defects and Reports pages for
this project, with the project header and tabs above them. When the tabs do not
fit (a phone, a narrow window) the last ones move into a **More** menu; the tab
you are on always stays visible. An old link to **Releases** opens that section
of Plan. The old **Details** page (`/projects/{id}/details`) no longer exists
as a page, and an old link or bookmark to it opens the project's Overview.

**Choosing the tabs.** In **Project settings > Project navigation**, a manager can
move tabs up or down with the arrow buttons (they work from the keyboard, and the
change is announced) and untick **Show** for Work items, Releases (**Plan** in the
layouts with project tabs) or Team. Overview,
Test Cases, Test Runs, Defects and Reports are always shown (they can be moved).
**Save tabs** stores it for everyone on that project; **Reset to defaults** puts
the standard order back. A hidden tab is only left out of the tab row: its page
still opens from a direct link, with a short note saying the tab is hidden (and a
link to settings if you can edit), and nobody gains or loses access to any data.

### The project header on other pages

Only the Overview shows the full header. On the project's other pages it is one
line, so lists start higher: the bar and counts appear on wide windows and the
owner on very wide ones. Lists keep each title on one line; point at a shortened
title to read all of it, or drag the edge of its column to make it wider.

Dates look the same everywhere: the month is a word (`Mar 4, 2026` or
`4 Mar 2026`, depending on your browser's language), so day and month cannot be
mixed up. The audit logs also show seconds.

On the page of a single record (a task, test case, run, defect or requirement)
the project header shrinks to the project's name, the project switcher and the
Activity and Settings icons. On a phone every project page except the Overview
does the same, and the lists leave out their introduction, so records start
higher.

On a phone each record in a list is a small card: the title, then its status and
main details on one or two lines. A detail without a value is left out, and a
defect card leaves out the reporter; open the record to see everything.

### Test Cases

Test Cases (in the sidebar) is where tests are written and kept. The sidebar page
covers every project, and each project also has a **Test Cases** tab. Both are
the same list: a **Project** column and a **Project** filter appear on the sidebar
page, and choosing one project there switches to that project's list, with its
modules, templates, shared steps, import, export and Board. The list is paged
(25 to a page, with the total shown), and ticking rows opens one bar for changing
priority, assignee, module or status (Submit for review, Approve, Deprecate) and,
on the sidebar page only, deleting. On the sidebar page, **Views** saves your
filters under a name (they are kept apart from a project tab's views). The old
grouped-by-project layout, "Load more" and the right-click row menu are gone; the
row's actions menu holds the same actions. Filters you saved
on this page before it had Views are copied into Views the first time you open
it in that browser; the copy in the browser is left as it was. Each test case
has a generated ID (`TC_000001`), is versioned (editing the steps or content
creates a new version and the earlier ones stay viewable) and moves through a
**Review Status**: Draft, Ready for Review, Approved or Deprecated. How a case
last *ran* is a separate thing, its **Execution Status** (Pass, Fail, Blocked,
N/A or Not Run), taken from the most recent run. A result always keeps the
text it was run against. For that reason the steps and content of a
**Deprecated** test case cannot be changed.

If someone else saves a test case or defect while you are editing it, your save
is refused so that you do not undo their change. The edit form keeps what you
typed, brings in what they changed, and names any field you both changed; check
it and save again. **Approve**, **Request changes**, status changes and
assignment are refused in the same way if the record changed after you opened
it, so look at it again before you decide. You can still change details such as
priority and module; to change the content, duplicate the test case.

Writing a test case:

1. Open **Test Cases** and choose **New Test Case** (pick a project if asked).
   It opens as a pop-up over the list; close it with the X, Escape or **Cancel**
   (you are asked first if you have entered something). The form has six sections you can collapse; fields marked * are required and
   are checked when you leave them. A section with a problem shows how many
   fields to fix, and your entries are kept if saving fails.
   - **Basic Information**: the Test Case ID (read-only, with a copy button),
     Requirement / User Story ID (type a requirement's ID such as REQ_000012 and the
     case is linked to that requirement automatically; other text is kept as a note), the Module, then optional Sub-module and
     Feature, the Title (5 to 255 characters) and a Description in Markdown with
     a Preview tab. Nothing is stored as HTML.
   - **Classification**: Test Type, Priority, Severity, Automation Status
     (Manual, Automated or Candidate for Automation) and Environment.
   - **Test Preparation**: Preconditions and Test Data. For JSON test data the
     form tells you whether it is valid and can pretty-print it; tick **Must be
     valid JSON** to refuse malformed text.
   - **Test Execution Instructions**: the step builder (below), the overall
     Expected Result and optional Postconditions.
   - **Execution Details**: read-only. It shows the latest execution (status,
     actual result, who, when, linked defects) and links to the execution
     history. Executing happens in a test run, so the definition is never
     overwritten by a result.
   - **Additional Information**: author, assignee, comments and attachments
     (available once the case is saved).
2. **Save as Draft** creates the case in Draft, and **only the title is needed**.
   **Save & Submit for Review** also sends it for review; for that, the module,
   preconditions, test data, steps and expected result (the fields marked *)
   must be filled in. A draft you saved without them can be completed later, and
   **Submit for Review** names anything still missing; if that is only the module,
   you choose it in the same dialog. **Cancel** asks first if you
   have unsaved changes. The Test Case ID appears once the case is saved. The
   Requirement / User Story ID links the case to the requirement with that ID.
3. **Quick add** (in the more-actions menu) saves a draft from a title, a
   priority and, if you wish, a module. **Add details (optional)** opens
   preconditions, test data, expected result and up to three steps.
   **Create and add another** keeps the module, priority and setup text for a
   batch; **More options** opens the full form with what you typed.

The step builder: each step has an automatic number, an **Action**, optional
**Test data** and a required **Expected result**. **Add step** appends a row;
edit any row in place; the bin removes a step and a toast offers **Undo**. To
reorder, drag a row by its handle, or use the **Move up** / **Move down**
buttons (or the Arrow keys on the handle) if you cannot drag. Steps renumber
automatically, up to 200 per case. Pasting several lines into an Action creates
one step per line.

Step by step on an existing case:

1. Filter or search (by Test Case ID, title, requirement or module) and open the
   case. Its tabs are **Details**, **Steps**, **Executions**, **Versions**,
   **Comments & Attachments** and **History**.
2. **Executions** lists every run of the case: the run, date, who ran it, the
   status, the actual result, the version run and any defects raised. **History**
   shows what changed, with the old and new value of each field.
3. **Edit** opens the form, **Duplicate** copies the case into a new Draft (new
   ID, title ending "(Copy)", no results, comments or defects), and **Delete**
   removes it from lists and reports after a confirmation. Runs, defects and
   history already recorded are kept.
4. On a case you can attach files, add comments (@-mention a teammate to notify
   them), fill in any custom fields your organization defined, and use the
   **Linked Requirements** card to link or unlink a requirement.
5. **Compare Versions** shows a summary such as "1 step changed, 1 added", then
   each changed field and step labelled Added, Removed or Changed.
6. **Templates** imports ready-made Insurance QA Pack cases (Claims,
   Underwriting, Policy Admin) as a starting set you can edit.
7. If AI features are enabled for your organization, you can ask the AI
   reviewer for suggestions on a case. Suggestions only: nothing changes
   automatically.

Columns and views. The list opens with nine columns: Test Case ID, Title,
Module, Test Type, Priority, Automation Status, Execution Status, Executed By
and Last Execution Date. The **Columns** menu has three modes: **Default** (those
nine), **All fields** (all 22 fields of the test case standard) and **Custom**
(tick the ones you want; Review Status and Assignee are extra optional
columns). Click a sortable header to sort. **Filters** cover test type, priority,
severity, automation status, environment, execution status, executed by, module,
review status and assignee; the tabs above the table filter by Review Status.
Choose a row to open a quick-view drawer; the row menu has Open, Edit, Duplicate
and Delete.

The **Views** menu saves your filters, sort **and columns** under a name, so a
custom column set comes back with the view. Pick a view to apply it, use the
star to make it your default, the pencil to rename and the bin to delete. Views
are private to you, up to 25 per list. The **Export** menu downloads Excel or
CSV, either with **all fields** or with the **selected columns**, and contains
only the rows that match the current filters.

What is limited: the buttons you can use follow your permissions (create, edit,
delete, export); a disabled button says which permission is missing. Bulk edit,
import and quarantining a flaky test are Manager tools; priorities, test
types and severities use the sets your organization configured, so you may see
different options from the defaults.

### Test Runs and the Execution Console

A test run is a set of test cases to execute. A run does not record which build
or environment was tested; if that matters, put it in the run's name. A defect
has its own Environment and Build / Version Found fields. **Test Runs** lists
the runs: the sidebar page and a project's **Test Runs** tab are the same list
(paged, with a type filter, saved views, Board and Calendar, and **New Test Run**
when you are inside a project). **Execution Console** (or **Execute** on a run)
is where you work through one. To see every case waiting to be executed, choose
**Active executions** at the top of **Test Runs** (it is a view of that page, at
`/test-runs?tab=executions`), or **Open active executions** on **My Work**.

1. Open a run assigned to you and open the first case. In the console, mark each
   step **Pass**, **Fail**, **Blocked** or **Ignore**, add notes, and attach
   evidence (screenshots, logs) or a comment directly to the step. The **Actual
   result** box above the buttons is required to fail a step (the console asks
   inline) and optional for Pass; it appears in the case's Executions tab.
2. When a step fails, link it to a new or existing defect without leaving the
   console. A blocked case asks for the reason.
3. Move to the next case. A run finishes by itself once every case is complete:
   blocked, or every step recorded with no failure. A case with a failed step
   keeps the run open on purpose, so you can re-run the failed step after the fix
   and mark it Pass; the run page says which cases are holding it open.
4. **Cockpit mode** in the console header switches to a dark, denser layout with
   larger result buttons and the step timer pinned at the top. It only affects
   the console, ignores the app theme and is remembered in this browser.
   Printing always uses the light look.

The run page header shows one main button for the state the run is in:
**Finish Run** while it is running, **Resume Run** while it is paused, and
**Rerun failed** (or **Reopen Run** when nothing failed) once it is finished.
Everything else (Edit Run, Add Test Cases, Pause Run, Reopen Run and so on) is in
the **...** menu beside it, with **Delete Run** last and in red; it still asks you
to confirm.

What is limited: Testers execute runs; creating, finishing, reopening and
deleting runs, and **Rerun failed**, are for people who can create runs
(normally Managers). A finished run is locked.

**Choosing columns.** Every list uses the same **Columns** button. Its three modes
are **Default** (the columns the list ships with), **All fields** and **Custom**
(tick the ones you want); ticking a box switches to Custom. **Row density**
(comfortable or compact) is in the same menu on a desktop. Your choice is kept in
this browser.

**Sections of the long forms.** The Test Case form and the form for editing a defect are
made of numbered sections. The ones with required fields start open; the optional ones (Ownership &
Tracking and Traceability on a defect, Additional Information on a test case) start
closed and open by themselves when the record already has something in them. The
browser remembers which of the optional sections you leave open. **Expand all** and
**Collapse all** are not remembered, and saving with errors opens the sections that
need fixing. The New Defect form has one optional part, **More details**, which works
the same way.

**Filtering defects.** **Filters** on the Defects list opens with Project, Status,
Severity, Priority and Assignee. Reporter, Module, Task, Labels, Linked test case,
Reported date, Fix version, Environment and Resolution are under **More filters**,
which shows how many of them are set and is already open when one is.

**Saved views.** **Views** on the Projects, Test Cases, Test Runs and Defects lists
saves the current filters under a name, for you only. Pick a name from the menu to
apply it again, and use the star to make one the view that list opens with. On
Projects a view holds the search, the status tab, Domain, Priority, My projects,
Archived and the sort order.

### Views: List, Board and Calendar

Defects, test cases and test runs can be shown in more than one way. The
**View** switch in the toolbar (List, Board, Calendar) changes only the layout:
the records, your filters and your permissions stay the same. The choice is in
the address (`?view=board`), so you can share it, and your browser remembers it
for each list.

**Board.** Defects are grouped by status, test runs by In progress, Paused and
Finished, and test cases by their latest execution result. Each column shows its
total and the first 20 cards; **Load more** adds 20 more, so a big project never
loads at once. A card shows the ID, title, severity or priority, assignee and
due date where there is one, and opens the record when you click the title.

- **Moving a defect.** Drag its card to another column, or use the **Move to...**
  button on the card (keyboard, touch and screen readers use this; the result is
  announced). Only statuses the workflow allows from the current one are offered,
  and Closed and Reopened need permission to close defects. Moves that need more
  information open the same dialog as **Change status** (a resolution, the
  confirmation that it was verified) or **Start retest**. If the server refuses
  the move you see why and the card stays where it was.
- **Moving a run.** In progress, Paused and Finished map to the run's own
  Pause, Resume, Finish and Reopen actions, available to the people who can use
  them on the run page.
- **Test cases are read-only on a board.** A case's execution status (Pass,
  Fail, Blocked, N/A, Not Run) comes from its latest result, so it changes
  when you run the case, not by dragging. The review status stays a filter.
- If you cannot change statuses, cards have no drag handle and no Move to menu.

**Calendar (test runs).** A month view of runs (the day each started and the day
it finished), run cases by **due date** (one entry per day and run; red when
overdue) and releases by release date. Click an entry to open the run or the
project's releases. With the keyboard use the arrow keys to move between days,
PageUp and PageDown to change month, and Tab to reach the day's entries;
**Today** returns to the current month and **Overdue only** keeps just the late
run cases. On a phone the month is a list of the days that have something
scheduled. Test runs have no planned dates of their own, so runs appear on the
dates they actually started and finished.

**Saved views** remember the view you were in (List, Board or Calendar) along
with the filters; views saved before this keep working and leave your current
view alone.

### Defects

**Defects** lists the issues found in testing, for every project or, from a
project's **Defects** tab, for that project. Each defect has a generated Defect ID
(`BUG_000001`) that never changes.

Reporting a defect:

1. Choose **New Defect** (on a test case's **Defects** tab it opens with that case
   already linked). It opens as a pop-up over the list; close it with the X,
   Escape or **Cancel** (you are asked first if you have entered something). The
   form first asks for what a defect needs, plus evidence: Project, Title, Description,
   Steps to Reproduce, Expected and Actual Result, Environment, Severity, Priority and
   attachments. Everything else is optional and is under **More details**: the Assignee,
   Module, task, Build, Fix Version, Preconditions, linked test cases, labels and root
   cause. It opens by itself when something in it is already filled in. Fields marked *
   are required and are checked when you leave them. If saving finds a problem, the form
   goes to the first field to fix, and your entries are kept.

   When you **edit** a defect, the same fields are in six sections you can collapse:
   - **Defect Overview**: the Project, the Title (5 to 255 characters), a
     Description in Markdown with a Preview tab, the Module, and the Defect ID
     (read-only, with a copy button).
   - **Reproduction Details**: Preconditions, the **Steps to Reproduce** (the same
     step builder as test cases: numbered by position, reorder by dragging or with
     the Move up / Move down buttons, paste several lines to create a step per
     line), the Expected Result and the Actual Result. Both results can be
     corrected after saving.
   - **Environment & Evidence**: attachments (screenshots, logs: the allowed types
     and the 10 MB limit are checked as you add a file, and files are uploaded when
     you save), the Environment and the Build / Version Found.
   - **Classification**: Severity, Priority and Status. A new defect is New, or
     Assigned once you choose an assignee. When you edit, only the statuses the
     defect may move to are listed. A **Resolution** is asked for only where the
     rules need one, with the reason beside the field.
   - **Ownership & Tracking**: Root Cause and notes, the Assignee (only if you may assign defects) and the
     Fix Version / Target Milestone (pick a release or type a version).
   - **Traceability**: **Linked Test Cases** (search by Test Case ID or title; each
     link is a chip you can unlink) and **Labels / Tags** (up to 20 labels of 40
     characters, lower-cased).
2. Required on create: Title, Description, at least one step, Expected Result,
   Actual Result, Environment, Severity and Priority. **Create defect** saves;
   **Cancel** asks before discarding entries.

From a failed step in the Execution Console, **Report Defect** opens already filled
from the failure: a title with the Test Case ID, the module, the steps up to and
including the failing one (marked "Failed here"), the expected and actual result,
the environment and the evidence attached to the step. Choose a severity, check
the other fields and save: the defect is linked to the test case and the run case,
and its Defect ID appears in the console's Defects panel. **Link Existing Defect**
attaches a defect that already exists instead of creating another.

The list: the default columns are Defect ID, Title, Module, Severity, Priority, Status,
Reporter, Assignee, Date Reported and Fix Version. **Columns** switches between
**Default**, **All fields** (all 22) and **Custom**, and **Views** saves the filters,
sort and columns together. The tabs group the statuses: **Open** is everything not yet
Closed or Rejected (the number on the sidebar and the dashboard's Open defects), then
Fixed, Retest, Reopened, Deferred (parked, still open) and **Closed** (Closed and
Rejected). **Filters** covers status (several at once), severity, priority, assignee,
reporter, module, labels, linked test case, date range, fix version, environment and
resolution; the search box finds a Defect ID, title, description or label. Click a row for
a quick view, or use its menu: Open, Edit, Assign, Change status, Delete (each only
when your role allows it). **Export** (when you may export) gives Excel or CSV with **all
fields** or the **shown columns**; with rows ticked, the same four choices cover
just those rows and say how many ("2 selected"). The file headers keep the
names the import expects (Bug ID, Component / Module), so an export can be
imported again. The Reporter and Date Reported are not asked for on the form;
they are set automatically and shown on the defect's page.

A defect's page has the tabs **Details**, **Steps**, **Linked Test Cases** (the latest
execution of each, with the run; link another or unlink), **Retests**, **Comments &
Attachments** and **History** (every change with its old and new value).

Status rules: a defect normally moves New, Assigned, In Progress, Fixed, Retest,
Closed. A Fixed, Retest, Closed or Rejected defect can be Reopened. New, Assigned
and In Progress defects can be Rejected or Deferred, and a Deferred one can go back
to Assigned or New. **Change status** lists only the allowed next statuses. A move that
needs nothing more (for example In Progress) is applied straight from the menu;
one that needs a **resolution** or a confirmation opens a dialog: Rejected needs one of Duplicate, Won't Fix,
Cannot Reproduce, By Design or Not Applicable; Closed needs one of those or Fixed (it
defaults to Fixed after a retest); open statuses carry none. Closing needs you to
confirm the defect was verified, and closing or reopening needs the close permission.

Retesting a fix: when a defect is **Fixed**, **Start retest** creates a Retest run with
its linked test cases, assigned to the reporter or a tester you pick, and moves the
defect to Retest. Execute that run as usual. When it has been executed, the defect
shows **Retest passed: Close** (or **Verify**, if you may not close) and **Retest
failed: Reopen**. Nothing is overwritten: each retest is its own run case, listed on
the **Retests** tab, and the earlier failure stays in the history.

Severity, priority and status names are your organization's own sets.

### Work items (view and update)

A project's **Work items** tab lists the pieces of work the requirements, test cases and
defects belong to. A task can have sub-tasks; the list shows them indented under
their parent, and you can switch to a flat list or a board. Open a task to see
what is in it and how it is going: progress, requirement coverage, pass rate,
open defects and test runs, then a tab for each. You can change the **status** of
a task assigned to you, from the task page or by moving its card on the board;
you cannot create, edit or delete tasks. A task cannot be completed while one of
its sub-tasks is still open; the message says how many.

### Requirements (view)

Requirements, what the product must do, live inside the **tasks** they belong to:
open a task and choose its **Requirements** tab, or open a test case and follow its
**Linked Requirements** card. As a Tester you read requirements and see their linked
test cases and coverage; use it to understand why a case exists. Creating or
versioning requirements is a Manager task. The **Traceability Matrix** (a button on
the Work items tab, also under Reports) shows coverage per requirement.

### What a Tester sees when visibility is limited

Your Admin can limit what Testers see. If **assigned cases only** is on, you see
only test cases assigned to you, or in a test run assigned to you or started by
you; everything else is simply not listed, and opening one by link shows "not
found". If **Reports are hidden**, the Reports menu is gone and report pages show
a no-access message, but your Dashboard still shows your projects, defects and
activity. Ask your Manager or Admin to assign you a case if one you need is
missing.

## For Managers

Managers plan the testing, watch progress and decide when work is ready. You
can do everything a Tester can, plus the following. These tools appear for
anyone whose role can view all projects, including custom roles.

### Setting up projects

**Projects** lists every active project. **New Project** needs only a name.
The form asks for the **Name**, the **Domain** and, if other projects exist,
**Copy setup from**; **More details (optional)** holds the priority (Medium
unless you change it), status, manager, dates, budget and region; leave out what
you do not use. **Copy setup from** starts the new project with another project's visible
tabs and module folders, and nothing else. In a project you manage members on the
**Team** tab; builds, releases, suites and plans on **Plan** (a suite's **Create Run** opens the New Test Run form prefilled with the suite's name and date, where you can change the name and type and set an environment, build and due date; it then opens the new run); and the
project's own details, visible tabs and deletion in **Project settings** (the
gear in the project header). Keep releases, builds and environments current:
defects refer to them. Test runs do not record a build or an environment yet
(environments are maintained under Admin, see "For Admins").

**Archiving.** **Archive Project** in Project settings retires a project without
deleting anything. It becomes read-only and its header says so, it leaves the
project list, project pickers and My Work, and its records stay in reports and
in lists that cover all projects. To find it, choose **Show: Archived projects**
in the Projects filters; **Restore Project** makes it editable again. Only a
project with no test cases, runs, defects, requirements or tasks can be deleted.

**Adding a team.** On a project's **Team** tab, **Add a team** adds everyone
active in that team who is not on the project yet, each with their own role. It
adds the people who are in the team at that moment: changing the team later does
not change the project.

### Work items and sub-tasks

The Work items tab has two switches. **Section** chooses what you are looking at: **Work items**,
**Backlog**, **Sprints** or **Requirements**. **Layout** (only inside Work items) chooses how
the tasks are laid out: **Hierarchy** (tasks with their sub-tasks), **Flat list** or
**Board**. Going to the Backlog and back returns you to the layout you were using.
**Filters** narrows the tasks by status or, if you may manage tasks, by assignee; each
filter in use shows as a chip under the search box, and its **x** removes it.
A list of more than 25 tasks (or requirements) has the same footer as the other
lists: "Showing 1-25 of 60", the page number and **Previous** / **Next**.

**New task** asks for four things: **Title**, **Description**, **Assignee** and
**Due date**. **More details** holds the Parent task, Priority, Type, Estimate,
Release, Milestone and Start date; it opens by itself for a sub-task, for a task
that already has something in it, and when the server names one of its fields.
A new task starts at the default priority and type.

A task has a **Type** (Task, Story or Chore, or the types your organization
lists under Settings > Fields) and an optional **Estimate** in hours. The
**Backlog** view of the Work items tab lists the project's open tasks in one order
that everyone shares. If you may manage tasks, move one to the top, up or down
with the buttons beside it.

**Milestones** are dated goals for a project, under **Plan > Milestones**.
Each shows how many of its tasks are done and how many estimated hours. Choose a
task's **Milestone** when you create or edit it; **View tasks** lists them.
Creating, completing, editing and deleting milestones needs the planning
permission, which Admins, Managers, QA Leads and custom roles that could already
manage tasks have. A completed milestone takes no new tasks until it is
reopened. Deleting a milestone keeps its tasks.

**Sprints** are short, dated sets of tasks, in the **Sprints** view of the Tasks
tab. With the planning permission:

1. **New sprint**: give it a name, dates and, if you like, a goal.
2. In the **Backlog** view, use **Add to sprint** beside a task. Only unfinished
   tasks can be added.
3. **Start sprint.** A project has one active sprint at a time. **Open board**
   shows the sprint's tasks by status. You can still add and remove tasks, and
   the sprint remembers which were added or removed after it started.
4. **Close sprint.** Choose whether unfinished tasks go to the backlog or to a
   planned sprint.

A closed sprint keeps what was planned, added, removed and done, with the hours
estimated at the time. Later changes to a task do not change those totals. It
cannot be reopened, changed or deleted; a sprint that never started can be
deleted.

**Dependencies.** On a task's page, under **Dependencies**, search for a task
that must finish first and choose **Add**. While it is unfinished the page shows
a warning, and lists, the backlog and the board show **Waiting on** with the
number of such tasks. It is a reminder only: you can still start or finish the
waiting task. Q-Vera refuses links that would go round in a circle, and links
between a task and its own sub-tasks. Adding and removing dependencies needs
permission to manage tasks.

Use a project's **Work items** tab to group the work. **New Task** creates a task;
open a task and choose **Add sub-task** to break it down (up to five levels).
Give a task an assignee, a priority, a release and start and due dates. A
sub-task's due date cannot be later than its parent's.

- **Statuses** are your organisation's own (an Admin sets them up, see Task
  Statuses). A task is complete when it is in a status of the "Done" kind, which
  needs every sub-task done first. A finished parent cannot take a new open
  sub-task, and a sub-task of a finished parent cannot be reopened: reopen the
  parent first.
- **Moving** a task: edit it and choose another **Parent task** (or none, for the
  top level). Its sub-tasks move with it. A task cannot be moved under itself or
  under one of its own sub-tasks.
- **Deleting** a task that has sub-tasks asks you to confirm that they go too.
  Requirements and defects that were in a deleted task are kept, without a task.
- **Putting things in a task**: add a requirement on the task's **Requirements**
  tab (it can be moved to another task from the requirement page, which does not
  create a new version), and choose the **Task** when you create or edit a defect. Link test cases on the task's **Test Cases** tab; the
  test cases of its requirements count too.
- The **task page** shows progress (sub-tasks done), requirement coverage, pass
  rate, open defects and test runs for the task and its sub-tasks (clear
  "Include sub-tasks" to see the task alone), with a tab for requirements, test
  cases, defects, runs, discussion and activity. A badge says how it is going:
  *At risk* when a critical defect is open or a linked test case last failed,
  *Needs attention* for overdue work, open defects, blocked cases or requirements
  without a test case, otherwise *On track*.
- The **board** has a column per status. Drag a card, or use its **Move to** menu;
  if a rule stops the move, the reason is shown and the card stays.

### Task reports

The project **Overview** has a **Task progress** widget (shown by default; under
Customise if your saved layout predates it): tasks done, a bar per status, and overdue, due-in-7-days
and unassigned counts. The **Requirements Traceability Matrix** can be narrowed to
one task, with or without its sub-tasks, and its CSV and Excel downloads follow;
its coverage figure follows the task filter. The **Report
builder** has a **Work items** source (status, kind of status, level, parent, assignee,
release, dates, overdue, and counts of sub-tasks, requirements, test cases and
defects) and a **Task** field on defects. Search (and the command palette) finds
tasks by title or by their TASK_ id.

### Requirements and coverage

Requirements live in tasks. Open a task, choose its **Requirements** tab and
**New requirement** to add one; it is created in that task. You can also use
**+ New** in the top bar and choose **Requirement**, or **New Requirement** on the
Work items tab: pick the task, or leave it empty to file the requirement under the
project's **Unassigned requirements** task (see below). Open a requirement to edit it
(each edit is a new version, the earlier wording is kept), move it to another task,
and link the test cases that cover it. The **Traceability Matrix** (the button on the
Work items tab) shows coverage gaps: requirements with no linked test case yet. If AI
features are enabled you can generate draft test cases from a requirement's text.
The result is always a draft: a person reviews and accepts it before it becomes a
real test case.

**Details.** Each requirement has a number such as `REQ_000001`, a **Type**
and a **Priority** (your organisation's lists, under Settings > Fields), a
**Status** and, if you choose, an **Owner** from the project's members. The
statuses are **Draft**, **Approved** and **Retired**. Changing the wording of an
approved requirement returns it to Draft; approve it again once the new wording
is agreed. If someone else saved the requirement while you were editing, nothing
of yours is lost: the form shows their changes with your entries, and you save
again.

**Deleting** a requirement removes it from lists, coverage and traceability. Its
history is kept, but you cannot restore it. To keep a requirement visible when it
no longer applies, set it to **Retired**.

**Acceptance criteria** are the ways to tell a requirement is met. Add them one
by one when you create or edit it, and move them into order. They are saved with
the version, so the version history shows what they were.

**All of a project's requirements** are in the **Requirements** view of the Tasks
tab. Search by title or number, and filter by status, type, priority, owner, or
by test cases: with, without, or needing review.

**Tests to review.** Each linked test case shows which version of the
requirement it covers. When the title, description or acceptance criteria
change, the link is marked **Needs review** (also in lists, the traceability
matrix and on the test case). Check the test case; if it is still right, choose
**Still covers it**, otherwise update the case first or unlink it. Links made
before this feature say **Version not recorded**. Retired requirements are not
counted in coverage and ask for no review.

**Importing requirements.** In the **Requirements** view choose **Import
requirements**. Download the template, fill one row per requirement (put
acceptance criteria one per line in their cell) and upload it as .xlsx or .csv.
You see a preview before anything is saved, and can import all rows or only the
valid ones. Importing only creates requirements: an ID that is already used gets a
new one, and existing requirements are never changed. Rows without a task go to
**Unassigned requirements**. Word and PDF documents are not read; attach them to a
requirement instead.

**Unassigned requirements.** Every requirement belongs to a task. A requirement
created without one, or whose task is deleted, goes to the project's **Unassigned
requirements** task, marked *Default for requirements* in the Tasks list. It is a
holding place: open each requirement in it and move it to the task it belongs to. That
task cannot be deleted or moved and takes no sub-tasks; you can still give it an
assignee and dates.

### Planning and assigning runs

1. In **Test Runs** choose **New test run**, pick the project, name the run, and
   choose the cases: search by title, use **Load more** for projects with over 100
   approved cases, and your ticks are kept while you search (tick **Skip quarantined
   cases** to leave out flaky ones). A
   run does not record a build or an environment, so name it so that people can
   tell what was tested.
2. Assign testers to the run. **Create and start** opens the Execution Console on
   the first case right away.
3. Watch progress on the run page. **Finish Run** closes a run when some cases
   stay failed on purpose; a finished run is locked and **Reopen Run** (in the
   **...** menu once the run has failed cases to rerun) makes it active again
   without changing any result.
4. **Rerun failed** on a run with failed or blocked cases makes a new run named
   "<name> (rerun)" holding only those cases with the same assignees. Passed
   and ignored cases are left out and the original run is unchanged. If a
   release freeze is active the button shows the reason instead of creating the
   run.
5. Give a run case a **due date**: set one for the whole run when you create
   it (**Due date (optional)**), or change it per case in the **Due** column of
   the run page (changing the date leaves the assignee alone; clear the field to
   remove it). A case that is still Pending or In Progress after its date is
   **overdue**: it shows an Overdue badge, in **My Work** and the Execution
   Console, and in the project Overview's **Overdue test cases** widget.

### Test case management

From the Test Cases list, tick rows (up to 100) and use the bar to **bulk edit**:
assign, change priority, move to a module or quarantine. Inside a project, with
permission to create runs, the bar also has **Create run** (approved cases only; the
others are named and left out) and **Add to suite** (the suite keeps its existing
cases). **Import** takes Excel or
CSV through a wizard that checks the file first (see *Importing and exporting* below).
**Export** offers Excel or CSV with all 22 fields or only the
columns you selected, for the rows matching the current filters. A case's
**Review Status** (Draft, Ready for Review, Approved, Deprecated) is where you
approve or send changes back; its **Execution Status** only reflects the latest
run. Save a column set together with your filters as a **view** from the Views
menu to reuse it. You can submit cases for review where your workflow requires
it.

**Quarantine** a flaky test from its page or from the Flaky Tests card, giving a
reason. A Quarantined badge shows on the case. Quarantine never deletes
anything: history and verdicts in existing runs still count, and release
readiness and the leakage card always show the quarantined count separately, so
a quarantined case cannot hide a failure. Use **Remove quarantine** when it is
stable again.

#### Importing and exporting test cases and defects

Both the **Test Cases** and the **Defects** list have an import wizard (**More actions**,
then **Import test cases** or **Import defects**) and an **Export** menu. Importing needs
the permission to create (or import) test cases or defects; Testers can import into the
projects they are assigned to.

1. **Choose the file.** Download the Excel or CSV template first. It has all 22 fields
   with the same headers as the list, an example row, an Instructions sheet and dropdown
   lists of the allowed values (amber headers are mandatory). Fill one row per test case or
   defect and upload the file as `.xlsx` or `.csv` (up to 10 MB and 20,000 rows; formulas
   and macros are not accepted). On the defect list pick the project first.
2. **Write the steps in one cell**, one step per line, as
   `1. Open the page | url=/login | The page opens`: action, test data and expected result
   separated by bars (keep the bars when a part is empty). The Module column is a path such
   as `Claims/Total Loss/Settlement`; missing modules are created. Leave the ID column empty
   to get the next ids; an id such as `TC_000250` is kept when it is not used yet.
3. **Review.** The wizard checks every row without importing anything and shows how many
   rows are valid, have warnings or have errors, each problem with the row number and the
   column, the modules that would be created and, with **Show errors and warnings only**,
   just the rows that need attention. **Download error report (CSV)** gives the list to
   fix the file with. Warnings (a title that already exists, an id that is already used and
   will be replaced by a new one) never block the import.
4. **Confirm.** Choose **All or nothing** (the default: nothing is imported unless every
   row is valid) or **Skip invalid rows** (the valid rows are imported). Large files (more
   than 2,000 rows) are imported in the background and the wizard shows the progress. The
   result lists the counts and the skipped rows, and **View imported** opens the list.

Defect imports follow the status rules: any status is accepted when its resolution fits
(Fixed, Rejected and Closed need one), the reporter is you and the date is the import time.
Linked test cases are given by their ids (`TC_000012; TC_000013`) and must exist in the
project. Assignees are given by email and must be project members; assigning needs the
assign permission, and importing a defect as Closed or Rejected needs the close permission.

The last column, **Task**, is optional. Give a defect the id of one task in the project
(`TASK_000012`). A test case can be linked to several (`TASK_000012; TASK_000013`), which
needs the permission to manage tasks. An id that is not a task of the chosen project makes
the row an error, so clear or replace the column when you move a file between projects.
The older column-mapping import does not read this column.

**Export** offers Excel or CSV with all fields, the columns shown in the list, or only the
rows you selected. The exported file uses the template's headers, so it can be imported
again as it is (the columns that only describe results, such as Execution Status or
Reporter, are ignored on import). An export holds at most 50,000 rows; narrow the filters if
you see the "truncated" notice.

### Defect triage

On **Defects**, review new defects (the **Open** tab, or tick several statuses in
**Filters**), set severity and priority, assign them, change their status and close
them. **Assign** and **Change status** are in each row's menu and on the defect's
page; a New defect can be set to Assigned in the same step. Moving a defect to
Rejected or Closed asks for a resolution, and closing needs the verification
confirmation. Reopening and closing need the close permission, which Managers and
Admins have; you can also confirm a retest result with **Retest passed: Close** or
reopen the defect with **Retest failed: Reopen**. A defect you reported being
closed notifies the reporter, and assigning or reopening one notifies the assignee.
Use saved **Views** (for example "Open and critical", with the columns you want)
to keep a triage list one click away, and **Export** to hand a filtered list, or
only the rows you ticked, to someone else as Excel or CSV. Deleting a defect hides
it from lists and reports; its history is kept.

### Reports

**Reports** has the tabs **Execution**, **Defects**, **Quality**,
**Compliance** and **Report builder**. The first three are split by subject (the
address carries `?view=`), so each one loads only its own data: **Execution**
(domain distribution and the execution trend), **Defects** (defect trend, aging
and SLA, and the leakage card) and **Quality** (quality metrics and the QA
Manager Intelligence card).
Together they hold execution summaries, defect trends and aging, requirement
coverage, release readiness and workload. **Release
readiness in Reports covers the whole project** unless a release is chosen in the
API; a single release's readiness is on the release page itself (Plan >
Releases & builds), and both use the same figures. Filter by project and date. The **Defect Leakage & Test Effectiveness** card shows how many
defects reached users. A defect has *escaped* when it is linked to a release
whose release date has passed, or when its environment is named Production or
Prod. *Leakage* is escaped defects divided by all defects, and *detection
effectiveness* is the rest; both read "No defects" when there is nothing to
measure. The card lists open escaped defects by age and severity, a per-release
table and a monthly trend, and exports to Excel.

**Compliance** (a tab of **Reports**, shown only if your role may export it) opens print-ready
compliance exports, available to roles that hold the compliance export
permission.

### Report builder

**Report builder** has two modes. **Chart** draws a count (test run results,
test case priority or status, defect severity, status or root cause) grouped by
project, domain or assignee, as a bar, pie or line chart, with its own filters
and an Excel export. It was previously the **Aggregate** tab; old links open it.
**Table** opens on a short list of **ready-made reports** (Defects by severity, Defects by status, Defects by release, Run summary, Test cases by priority); one click runs it. To make your own, press **Advanced: build your own** and pick a source (test cases, test runs or defects), tick
the fields to show and reorder them with the arrow buttons, add filters (field,
operator, value), optionally group by up to two fields to get a count per group,
choose a sort and press **Run**. Results are paged. Type a name and press
**Save** (or **Save as** for a copy); tick **Share with workspace** to let
colleagues run and export it read only. Saved reports appear under My reports
and Shared reports. **Export CSV** and **Export Excel** download the saved
version (up to 5000 rows). You only ever see data you could already see
elsewhere. It is not available when Reports are hidden from Testers and you hold
a Tester-level role.

### Custom dashboards

Use the **View** switcher on the Dashboard to move between **Overview**, your
own dashboards and the **Team default**. **Customize** opens the list where you
create, rename and delete them.

1. Choose **New dashboard**, name it (up to 60 characters; 10 dashboards per
   person) and open it.
2. Choose **Edit layout**, then **Add widget**. Pick a type, set its project or
   other options and a size: Small, Medium or Large (1, 2 or 3 of 3 columns;
   everything stacks on a phone).
3. Use the arrow buttons to reorder, the size menu to resize, the gear for
   settings and the bin to remove (12 widgets per dashboard). **Save** keeps the
   whole layout at once; **Cancel** discards your edits.

Dashboards are private to you. Only an Admin can mark one **Team default**.

### Project Overview dashboard

Every project opens on its own **Overview**. It shows **this project only**; the
Dashboard at the top of the sidebar is the separate page for **all projects**
(use **See all projects** on the Overview to go there).

The row of **Key numbers** shows Total test cases, Executed, Passed, Failed,
Blocked, Not run, Open defects and Critical defects. Each tile opens the list it
counts (for example **Failed** opens the project's test cases filtered to a
failed latest result), and the number on the tile equals the total shown there.
A tile shows a change against 30 days ago only for the figures that have real
history (total test cases and open defects). A test case counts by its **latest
executed result**; a case that has never been executed is Not run, and deleted
test cases are not counted. The progress bar in the project header shows the
same executed share and pass rate.

Below it, a project that nobody has customised shows six widgets that answer
"is this project healthy?": Pass / fail distribution, Defect severity,
Requirement traceability, Task progress and Upcoming milestones (with the Key
numbers above). The others are one tick away under **Customise**: Test execution
trend, Module-wise coverage, Tester performance, Tester workload, Release
readiness, My pending activities, Overdue test cases, Recent activity, Recently
reported defects, and the sprint, release scope, workload and fix loop widgets.
A layout you or your project already saved is not changed. Each has a
**View** link to the records behind it, a table view and a CSV download on the
charts, and its own Retry if it cannot load. A widget your role may not see (for
example the Tester comparisons when Reports are hidden from Testers) says so
instead of showing numbers. If you are a Tester whose workspace limits you to
your assigned test cases, every figure counts only those cases.

**Customise** (top right of the Overview) lets you choose which widgets show and
their order: tick or untick a widget and use the arrow buttons to move it (sizes
are fixed). **Save** keeps the layout for you only, in this project;
**Reset to default** returns to the project default, or to the built-in layout
(the six above) when there is none. People who can edit the project (an Admin, or a Manager
assigned to it) also see **Save as project default** and **Remove project
default**: the default is what everyone sees until they save their own layout.
Hiding every widget is allowed.

**Upcoming milestones** lists dated releases that are Planned, In Progress or
have no status yet, and the next due date of each open run. **Overdue test
cases** lists run cases past their due date and not yet executed; **View** opens
Test Runs > Active executions narrowed to this project and to overdue cases.

### Release freezes (view)

Managers see the freeze banner and the reason, and are blocked by an active
freeze for the changes it covers. Freezes are created by Admins under Access
Control; ask an Admin if one needs to start, end or change.

## For Admins

Admins run the organization's workspace. You can do everything Managers can. This
part covers the **Admin** area and day-to-day administration. Open **Admin** in
the sidebar. A menu on the left lists **Users & Roles**, **Access Control**,
**Environments**, **Settings** and **Audit Logs**; on a phone it becomes a
**Section** drop-down. You only see the sections your role allows (Managers, for
example, see only Environments).

### Users and roles

**Users & Roles** lists everyone in the organization. Search, filter by role or
status (Active, Deactivated) and sort. From here you can:

- **Add user** (one button, with a menu):
  - **Invite by email**: enter name, email and role, and tick the projects they
    join. The person gets an invite link to set their own password and is added to
    those projects when they accept. Without a project they see none until someone
    adds them (Project > Team). This is the normal way to add people.
  - **Invite from CSV**: invite many people from a file. An optional `projects` column
    lists project names separated by semicolons; each person joins those projects when
    they accept.
  - **Create with a password**: create someone directly with a temporary password.
- Change a user's role from the **Role** column.
- Use the **...** menu on a row (**Actions for <name>**) to **Reset password**,
  **Deactivate** or **Activate** the account, and, when someone leaves,
  **Erase personal data** (last in the menu, in red; you need the erase right and
  cannot erase yourself). A preview lists what is removed and what is kept; history
  stays attributed to an anonymized placeholder. An erased account has no menu.
- **Several people at once**: tick the boxes in the first column (the box in the
  header ticks everyone shown). A bar appears with **Deactivate selected**,
  **Activate selected** and **Change role to...** with **Apply role**. Each person
  is changed one at a time with the same rules as the single action, so you are
  skipped for deactivating or changing your own role, and so are people who are
  already in the state you ask for and erased accounts. Deactivating asks you to
  confirm first. When it finishes, one message says how many were changed, who was
  skipped and why, and who failed and why (for example the last administrator
  cannot be deactivated), and the others are still done.

### Access Control

**Access Control** has two tabs.

- **Roles & Permissions** shows the permission matrix for each role, grouped
  under plain names such as Test Library, Defects and Users; each row says what
  the permission lets someone do, with its code beneath. To start a custom role from an
  existing one, choose **Copy permissions from** a role and **to** a custom role; the
  copy is an unsaved change until you save it. Admin,
  Manager and Tester are the standard roles. **New role** creates a custom role
  with exactly the permissions you tick; a custom role that can view all
  projects is treated as Manager-level in the app. Edit a role, review the
  change and save; unsaved changes are flagged.
- **Access rules** (release freezes and restricted environments). **New rule**
  blocks selected actions (test cases, test runs, recording results, defects,
  requirements) for chosen roles, either always or in a time window, optionally
  for one environment. A rule shows whether it is Active now, Scheduled, Ended
  or Disabled. Admins are always exempt. While a freeze is active, everyone else
  sees its reason on the page.

### Environments

**Environments** lists the environments test runs can target. Choose **Add
Environment** to add one, and edit or retire existing ones. Managers can also
maintain this list.

### Task Statuses

**Task Statuses** (under Admin) lists the statuses tasks and sub-tasks move
through. Rename a status, give it a colour, or add your own with **New Status**.
Every status belongs to one of three kinds that the product relies on: *To do*,
*In progress* or *Done*. A task counts as finished only in a *Done* status, which
is also what progress and "overdue" are measured against. Rules:

- exactly one status is the **default** for new tasks, and it is a *To do* status;
- there is always at least one *To do* and one *Done* status;
- a status that tasks use (even deleted ones) cannot be deleted and keeps its
  kind; move the tasks to another status first.

The people who may create and edit tasks, change a task's status, and edit these
statuses are set under **Roles & Permissions** (Tasks: manage, change status,
manage statuses). A release freeze can include task changes: choose the action
`task` when you create the freeze.

### Settings

**Settings** has five tabs, and each opens with a line saying what it is for:

- **General**: organization-wide configuration, and **Branding** (display name,
  primary colour and logo) below it. The display name can only be changed when a
  platform administrator has allowed renaming for your organization; otherwise the
  application is named Q-Vera and the field is read-only.
- **Fields**: the organization's own option sets and fields, in three sections:
  value lists (defect severities and priorities, test case priorities, project
  domains), status labels (a defect has eleven statuses; their workflow and
  resolution rules are fixed, only the names you show are yours), and custom
  fields for test cases, defects and requirements. Users see these automatically
  on the matching screens. The permissions that control defects are Create, Edit,
  Assign, Change status, Close, Delete and Export (under **Access Control**); the
  built-in Tester role cannot assign, close or export.
- **Rules**: **Tester visibility** (limit Testers to assigned cases, hide Reports
  from Testers), the test run rules, the defect rules and the weekly capacity.
- **Integrations**: service tokens for connecting other systems, and the AI
  features switch.
- **Plan & data**: your subscription and seat usage, the data export and scheduled
  reports. The data export is a zip of your organization's records, including
  settings and the audit log. It leaves out passwords, keys and sign-in tokens, and
  lists attachments without the files themselves.

The rest of this list covers roles, teams and project domains:

- **Roles.** Admin, Manager, Tester, **QA Lead** (works on every project:
  requirements, tests, approvals and defects, without creating, editing or
  staffing projects), **Developer** (their projects: works on tasks and updates
  defects; cannot run tests, mark a defect Verified or close it) and **Viewer** (their projects:
  reads only), plus your own custom roles. Give a custom role
  **record.contribute** if its people should comment and attach files.
- **Project roles.** On a project's **Team** tab you can give a member a
  different role on that project. It applies to everything in that project, both
  to allow and to limit; organization settings and an Admin are not affected.
  You cannot change your own project role (an Admin can), give a role with
  permissions you do not have there, or use Admin as a project role. The test
  run, test case, Plan, Settings and Team pages show the buttons your role
  on that project allows; a few other places (comments, the defect form) still
  follow your organization role. The server applies the project role in every
  case.
- **Teams** (Admin > Teams): named groups, with an optional lead, that can be
  added to a project in one step. A team gives no access by itself.
- **Project domains** (in Settings): the choices for a project's Domain, one per
  line. Until you change it, it is the built-in insurance list. Leave it empty if
  you do not use domains. Projects keep a domain you remove.

### Layout

**Navigation & layout** (Admin > Navigation & layout, formerly Layout and, before that, Workspace; needs the Settings permission) sets the defaults
for how everyone in your organization sees the application. It has four parts
and one **Save changes** button. Hiding only removes something from a menu: the
page still opens from a direct link, and nobody gains or loses access to any
data. People who may not open an area never see it, whatever you choose here.

- **Sidebar layout**: how the sidebar shows the same pages. **Single sidebar** (the
  default) is one menu that follows the project chosen at the top: its Overview,
  Work items, Test Cases, Test Runs, Defects, Reports, Releases and Team, with the
  organisation's pages below. It replaces the row of project tabs, which phones
  keep. In this layout test suites are a tab of Test Cases, test plans a tab of
  Test Runs, traceability a tab of Reports, and Plan is called Releases. Old links
  still work, and you can switch at any time.
  **By area** groups the pages as Project Management, Test Management, Defect
  Management and Reports & Analytics, and projects have a row of tabs. It was the
  default before. **By lifecycle** uses Plan, Design, Run, Fix and Report:
  Projects under Plan, Test Cases and Test Library under Design, Test Runs under
  Run, Defects under Fix, Reports under Report. When a project is chosen in the
  sidebar's project switcher, that project's **Plan** and **Work items** pages also
  appear under Plan. The phone menu and command palette use the same grouping.
  Nothing is added or removed and the choice applies to everyone in the
  organization.
- **Sidebar**: the entries of the left sidebar, the phone menu and the command
  palette. Untick **Show** to hide an entry (Test Cases, Test Runs, Defects,
  Reports) and use the up and down buttons to put them in order. The group
  headings follow the layout above, so an entry moves only within its own group. Dashboard, Projects, My Work and Admin are always shown. Each person
  keeps their own favourites and recent items.
- **Project tabs**: the default tabs of a project (Work items, Releases and Team can
  be hidden; Overview, Test Cases, Test Runs, Defects and Reports are always
  there), and their order. A project that was given its own tabs in Project
  settings keeps them; every other project follows this default.
- **List views**: whether the Board (Defects, Test cases, Test runs) and the
  Calendar (Test runs) are offered. The list view is always available; a list
  with only the list view shows no view switch.

**Reset to defaults** brings back every entry, tab and view in the original
order (projects with their own tabs keep them). Every change is recorded in the
Audit Logs.

### Audit Logs

**Audit Logs** records who changed what and when across the organization. **Details**
on an entry shows its IDs, hashes and metadata, and **Columns** chooses which columns
the table shows. Filter
to investigate a change or prepare for a review. Each person can also see their
own history under Profile.

### Onboarding a team

1. In **Settings**, set the organization details and, if needed, turn on MFA.
2. Under **Fields**, adjust severities, priorities, status labels and custom
   fields to match how your teams work.
3. Under **Environments**, add the environments your testers run against.
4. In **Users & Roles**, **Add user > Invite by email** for each person with the right role
   (create a custom role first under Access Control if the standard ones do not
   fit).
5. Create the first project, add members and, optionally, set the team default
   dashboard (on one of your dashboards choose **Set as team default**).
6. Under **Settings > Data**, choose whether Testers see only assigned cases and
   whether Reports are hidden from them.
7. Use **Access rules** to schedule release freezes when needed.

### Environment and build on test runs

When you create a test run you can choose the **Environment**, the **Build** and
the **Release** it is run against (the pickers are searchable). A build that
belongs to a release brings that release. Builds are put in a release under
**Plan > Releases & builds**. An Admin can make the environment and build
required for every new run under **Settings > Fields > Test Runs**.

Runs made before this was available say **Not recorded**. Until a run is
finished you can **Edit** it and record them, even after execution started. A
rerun of failed cases keeps the original run's environment and build. A build,
release or environment that runs used cannot be deleted.

CI jobs can send an optional `environment` and `build` name with their results;
they fill in a run that has none and never replace what a run already records.

### Test suites and test plans in a project

Under **Test Cases > Suites**, choose **New Suite** to save a selection of test cases.
Under **Test Runs > Test plans**, choose **New Plan** to group test runs. A dialog asks for a name and lets you search and tick
what belongs in it; what you ticked stays ticked while you search for more. In the
other sidebar layouts both are on **Plan > Suites & plans**.

Edit a plan to give it an **Owner**, **start and end dates**, a
**status** (Draft, Active, Complete) and **exit criteria**: a note of what must be
true to call the plan complete. Nothing checks the criteria automatically.

### Several test cases in a run at once

On an open run, tick test cases and use **Assign** or **Set due date** to change
all of them in one step. A step that does not apply is marked **N/A** (press N,
or I, in the execution console). **N/A** is the one word used for it everywhere:
the console, run summaries, reports, the test case's Execution Status and the
dashboards. It is still left out of pass rates.

After you mark a step **Pass** or **N/A** a short message, "Marked Pass" or
"Marked N/A", appears with an **Undo** button. Undo puts the step back as it was:
not recorded, or the earlier result if you had replaced one. The message goes
away after a few seconds. A **Fail** has no Undo (it already asks what actually
happened and opens the defect form), and Undo is not possible once the run has
finished, which happens by itself when the last case is complete: use **Reopen
Run** for that. Recording a result again also replaces the earlier one; the
activity log keeps the history.

### Fixes, releases and builds on a defect

The **Fix, release and build** card on a defect shows its **target release** (where
the fix is planned), the **build** that has the fix and the **release** it shipped
in. Anyone who may edit the defect can change them; older defects say **Not
recorded**. The **Retests** tab keeps every retest with its result, so a reopened
defect shows its earlier attempts.

Whoever marked a defect **Fixed** cannot verify or close that fix themselves:
another person with permission to run tests does it (an Admin may do either). Under
**Settings > Fields > Defect Fixes** an Admin can also require a fix to be
**Verified** before the defect is **Closed**; a passed retest then marks it
Verified and someone closes it afterwards.

### Releases: readiness, checklist and sign-off

Open a release from **Plan > Releases & builds**. Its page shows what is in it,
how ready it is, its checklist and who has signed it off. A release holds the
tasks, test runs, test plans and defects that name it (a defect by its target or
fixed-in release; a run by its release or build, or because its plan has the
release), and the requirements of its tasks. Click any figure to see the records
behind it. A defect belongs to a release when it targets it, is fixed in it, or was
found in one of its test runs or against one of its tasks. A defect that is fixed
and waiting for a retest, or deferred, is shown on the Defects figure
(*awaiting verification*, *deferred*) but is not counted as open. A requirement
counts as covered only when an approved test case is linked to it. **These rules
changed in this version:** a release's open-defect and coverage numbers can be
higher than before, and a release signed off earlier keeps the figures it was signed
with.

The **checklist** is a list of things to check before the release; tick them off as
they are done. **Sign off** (Admin and QA Lead) records who signed, when, a note
and the figures, scope and checklist as they were. If checklist items or critical
defects are still open you can sign anyway, but must give a reason, which is kept.
A sign-off can never be edited or deleted; the page says when what is in the
release has changed since the latest one, and you can sign again.

### Time, allocations and workload

On a task, **Log time** to record hours worked on a day. You see your own entries;
the Managers of the project and Admins see the project's; everyone sees only the
task's total. Under **Plan > Workload**, someone who manages the team can
**allocate** people to the project for hours a week. Allocating more than the
weekly capacity (an Admin sets it under **Settings > Fields > Weekly Capacity**,
40 hours to begin with) warns but does not stop you. The table compares planned
with logged hours for each week; people who may not see everyone see only their
own row. Capacity does not know about holidays or leave.

## The test case repository

**Repository** in the sidebar holds test cases that belong to the organization, not to one project, so they can be reused. The page fits your window: the title and tabs share one row, and only the list of test cases and the structure tree scroll, each inside its own area, so the search, filters and buttons stay in view. On a phone the page flows as a normal page. The tabs are in three groups, chosen from the strip under the title: **Library** (**Overview**, **My Library**, **Test Suites**, **Global Library**, **Trash**), **Plan** (**Allocation** and **Workload**, for those who may view allocations) and **Govern** (**Approvals**, **Import / Export** and **Settings**). Each is described below, and a link to a tab, such as one in a notification, opens that tab in its group. You see only the tabs your role allows. A **tester** sees only **My Repository**, and in it only the domains, products, modules and test cases that have been allocated to them; everything else in the repository stays hidden until something is allocated to you.

**My Repository.** On the left, the **structure**: domains, with products and sub-products under them, and modules and submodules under a product. The number beside each is how many test cases it holds, including everything below it. Choose a node to see only its cases; **Unclassified** shows cases not placed anywhere yet. A long name wraps inside its row and ends in an ellipsis if it is still too long; hover it to read the whole name. Use the arrow beside a node to fold or unfold what is under it, **Collapse all** / **Expand all** for the whole tree, and, in a large structure, **Find a domain, product or module** to filter it (the path to every match stays visible). The **+**, pencil and bin buttons of a row appear when you hover over or focus it. Those who may create can add a domain with **Domain** and add inside a node with the **+** buttons; those who may edit can rename and delete (deleting a node also deletes everything under it, sub-items and test cases, after a confirmation that shows how many; it is refused while a test case under it is in review). Names can be up to 120 characters; the box counts them. On the right, the list: search by ID, title or requirement, and filter by status, priority and source (created here, or copied from the library). **New test case** opens the same fields as a project test case, plus where it goes. The form has **Location**, **Details**, **Content** and **Steps** buttons at the top to jump to a section, marks the required fields with a star, counts the title's characters, shows the chosen location in full under the three lists, lets you move steps up and down, and asks before closing if you have typed something. You can save a draft with only a title, a priority and one step; fill in the rest before it is reviewed. Opening a case shows its full content; someone who may edit can change it. Tick cases to **set the priority**, **move** them to another place or **delete** them in one go; each case is reported on its own if some cannot be changed.

**Global Library.** Test cases maintained by the platform and shared with organizations whose plan includes them. You cannot change them here. Open one to read its steps, tick any number, and choose **Copy to my repository**: each becomes your own draft, placed under the same domain, product and module (created for you when you do not have them yet). A case you already copied is skipped. Changing your copy never changes the library, and the library retiring or updating a case does not change your copy; your copy remembers which library case and version it came from. If you see "not part of your plan", ask your administrator.

Who can do what: everyone sees the repository and the library by default; Managers, QA Leads and Admins can create, edit and copy; Admins decide this per role under **Admin > Roles & Permissions** (the `repository.*` permissions).

### Review, versions and approval in the repository

A test case in the repository starts as a **draft**. You can save it half-finished, but to send it on it needs a module, preconditions, test data, an expected result and at least one step; if something is missing you are told which. Open a case and use the buttons at its top.

**Submit for review** sends the current version to the reviewers. While it is under review its content cannot be changed (you can still change its priority or move it); **Withdraw** takes it back to a draft. A reviewer opens it from **Approvals** (choose **Waiting for me** to see only the ones you can decide) and either **Approves** it or sends it back with **Reject**, which needs a reason that the author sees. Nobody decides a test case they submitted. If your organization uses several steps, each step is decided by the members of its role, one after the other, and the same person cannot decide two steps; the case shows which step it is waiting at. When the last step approves, the test case is **approved**.

**Many at once.** Tick test cases in the list and use **Submit for review** or **Approve selected** in the bar above the table (the second only if you may approve). To approve a whole area, select a domain, product, module or **All** in the structure panel and open **Approve all** in the toolbar: **Approve all waiting for review**, or **Submit drafts and approve all**. A domain or product includes everything under it, and you confirm first. Each test case is checked on its own: any that cannot be approved (for example your own submission, unless you are an Admin, or a draft with no module) are listed in the message and left as they were. A large area is done in batches of 500 automatically; keep the page open until the message appears (if you close it, run it again and it continues).

An approved version never changes. Editing an approved test case makes a **new version** and returns it to draft, so the new version is reviewed in its own right. **History and versions** on each case lists every version, lets you compare any two (what changed in the title, description, steps and other fields), shows each review with who decided, when and why, and, for those allowed to see the audit trail, every action taken on it. **Deprecate** retires an approved test case so it can no longer change. **Archive** takes a test case out of the normal list and the counts; tick **Show archived only** to find it and **Restore** to bring it back.

Admins choose how approval works under **Repository > Settings**: no approval (someone with the publish permission publishes a complete test case at once), a single approval (optionally by a named role), or two to five steps each decided by a role. Only roles that may approve test cases can be chosen. A review already under way keeps the steps it was submitted with.

### Trash, undo and bulk changes

In **Repository**, the **Trash** tab lists deleted test cases with who deleted them and when; **Restore** brings one back (to Unclassified if its module no longer exists). After you delete several cases, the message offers **Undo**. On the Tasks and Defects lists, tick rows to get a bar for changing status, assignee, priority or severity on all of them; anything you may not change is reported and stays ticked. Reviews now send notices: approvers are told when a case is waiting, and the author is told the decision (with the reason when rejected).

### Keyboard shortcuts and links

Press **?** anywhere for the list. **Ctrl/Cmd+K** opens search; **g** then **d**, **m**, **p**, **r**, **t** or **x** jumps to the Dashboard, My work, Projects, Repository, Test runs or Active executions. Shortcuts are off while you type. The Repository list keeps its filters in the address, so Back and shared links return to the same view. On **Profile** you can end all your other sessions with **Sign out everywhere else**.

### Importing and exporting repository test cases

Open **Repository > Import / Export**.

**Import.** Choose **Template (Excel)** or **Template (CSV)** for a file with the right columns, or use a test case file exported from a project or from here. Each row is a test case. Eight columns are **required**: **Test Case ID, Domain, Product, Module, Scenario Description, Description (of the test case), Test Steps and Expected Result**. All the others (Title, Priority, Severity, Preconditions, Test Data and so on) are optional. The columns may be in any order, and the header need not be on the first row. A file that lacks a required column is checked but cannot be imported until you add it or match one of its columns to it. Merged cells are filled down, and a test case may run over several rows, one step per row, by repeating (or merging) its Test Case ID, or leaving it empty on the step rows. A column named differently ("Test Case Name", "Procedure", "Expected Outcome") or spelled a little differently is matched for you; a column that matches nothing is added to the test case's description so nothing is lost. An Excel workbook may have **several sheets**: every sheet with the required columns is read, a sheet that looks like something else (a summary, instructions), is hidden or lacks required columns is skipped, and a sheet without a Module column puts its test cases under a module named after the sheet. An empty cell in a required column is an error for that row. What the file leaves out among the optional columns is filled in and shown in the preview: a missing title is taken from the description, a missing priority is Medium, a value that is not allowed is left empty. **Domain, Product, Sub-product and Module** place each case; write a path such as `Gold/Platinum` for a sub-product inside a sub-product, or `Payments/3DS` for a submodule. Anything that does not exist yet is created. Put all steps of a case in one cell, one per line: `1. action | test data | expected result`.

Choose **Import test cases** and the file. Nothing is saved yet: the preview lists every row, what it would do (create or update), and any warnings or errors, for example a priority that is not allowed, with a suggestion. Rows that are still missing details a review needs (module, preconditions, test data, expected result) are marked as a draft for now. Under **Columns** you can see how each heading was read (a similar-name match is marked) and change it: choose the field, **Add to the description** or **Do not import**, then **Apply column mapping**. **Sheets** lists what was read from a workbook and what was skipped. **Download issues** gives the problems as a CSV file.

Then decide how to import. **Everything or nothing** imports nothing if any row has an error; **the valid rows** imports those and reports the rest. If the file contains ids of test cases that are already in the repository, tick **Update** to change them (filled cells replace the current values, empty cells change nothing; an approved test case gets a new version and goes back to draft; a test case under review or archived cannot be updated). Without it those rows are skipped. Rows that have the same title and place as an existing one or as another row are flagged as possible duplicates; tick **Skip** to leave them out, otherwise they are created. After the import you see how many were created, updated and skipped; **Download the error report** lists every row that was not imported and why. A large file is imported in the background and you can watch it finish. Every import is kept under **Import history**, with its error report.

**Export.** Under **Export** choose the domain, status, priority, format (Excel or CSV) and whether to include archived test cases, then **Export**. In **My Repository**, **Export** exports what the list shows (its search, structure node and filters), or only the test cases you have ticked. The file has the same columns as the import template, so it can be imported again. A large export is prepared in the background and downloads when ready. Exports are kept 7 days under **Export history**; you can download your own (an Admin can download anyone's). Cells that begin with = + - or @ are written safely so a spreadsheet does not run them as formulas.

### Test suites, allocation and workload

**Test Suites** (Repository > Test Suites). A suite is a named, ordered set of repository test cases that you allocate again and again, for example a smoke pack. Choose **New suite** and follow the steps: **Details** (a name and, if you like, a collection to group suites by), **Test cases** (search, filter by priority or approved only, **Add** one or **Add all shown**, and put them in order with the arrows), and **Review**, then **Create suite**. When it is created you can **Allocate this suite** straight away: the allocation opens with the suite already chosen, ready for the project, dates and testers. Open a suite to change its test cases (**Save**), see every allocation it has been used in (**Allocations**), or **Allocate** it again; each row of the list also has an **Allocate** button. Test cases that are not approved yet can be collected, but only approved ones can be allocated; the suite marks the others. Every change to the test cases is kept as a new version with your note; **Version history** lets you compare any version with the current one and **Restore** an old one (as a new version). Archive a suite you no longer use.

**Allocation** (Repository > Allocation). **New allocation** gives test cases to a project in four steps. *What*: tick a whole domain, product or module (all of its approved test cases, including those under it; the products and modules below it then show as ticked and cannot be ticked separately), tick whole suites, or open a suite and choose only some of its test cases (individual test cases are not picked one by one here; put them in a suite first). *Where and when*: the project, a name (also the name of the test run), priority and due date. *Who*: leave them unassigned, or share them among testers of that project equally in turn, to whoever has the least open work, choose a tester for each test case, or pick **Everyone does all of them** so that each chosen tester gets the whole set in their own test run, with their own results; only members of the project who can execute tests are offered, with how much they already hold. *Review*: shows how many test cases, which will be copied into the project or updated to a newer version, which testers get how many, anything that will be left out and any heavy workload, before anything is saved. The project receives its own copy of each test case; the work is executed in a test run with the usual results, evidence and defects, and each tester is notified.

In the project, a test case copied from the Test Library carries a **From Test Library** badge with the library case's ID and the version it was copied from, and **v3 available** when the library has a newer approved version. A test run created by an allocation shows **Allocation: name** beside its title (and in its row details in the run list). Open an allocation to see progress and each test case with its repository version (a note shows when a newer approved version exists), its tester, status and due date. **Assign** gives out the unassigned test cases. Tick test cases and use **Reassign**, or choose a tester to move all of their open test cases to others, with a reason; everyone's earlier assignments stay in **Assignment history**. Test cases already executed stay with the tester who did them. **Edit** changes the name, priority and dates (a new due date applies to test cases not yet executed). **Cancel allocation** ignores test cases nobody has started.

**No double work, and finishing.** A tester is not given a test case they already have open in the same project (in another active allocation): the review refuses and names who has what, and offers *Leave out what a tester already has open*. **Assign** and **Reassign** skip such test cases and tell you. When an allocation's test run finishes (every test case done, or **Finish run**), the allocation becomes **Completed** and is read-only; reopening the run makes it active again. Filter the list by Completed.

**When a tester leaves, and reminders.** If a tester is removed from the project or their account is deactivated, their open allocated test cases become unassigned and whoever allocated them is notified, so you can **Assign** them to someone else; test cases they already executed stay with them. Testers are reminded once when allocated test cases are due today or tomorrow and once when they are overdue, and whoever allocated is told which test cases are overdue and with whom. Changing the due date, or moving a test case to someone else, starts the reminders again.

**Accept, decline and claim (testers).** In **My Work > Run cases**, an allocated test case that you have not started shows **Accept** and **Decline**. Accept tells your manager you will do it. Decline gives it back with a reason (it becomes unassigned and your manager is told); you cannot decline one you have started. When a manager lets testers claim, the **Available to claim** tab lists unassigned test cases in your projects; **Claim** makes one yours (it appears under Run cases). A cap, if set, limits how many open ones you may hold from that allocation, and you cannot claim a test case you already have open.

**Letting testers claim (managers).** In the allocation wizard tick *Let testers of the project claim unassigned test cases themselves* (optionally with the most one tester may hold), or switch it on and off later with **Edit**. Declined test cases show as unassigned in the allocation, with the reason in the assignment history.

**Templates.** When you review a new allocation, type a name under *Save this setup as a template*. **Templates** (above the allocation list) lists them; **Use** allocates the same test cases and plan again with a new name, dates and, if you wish, another project; **Delete** removes one. Using a template is checked like any allocation, so testers who left or test cases they already have open are reported.

**Groups.** When you choose *Everyone does all of them*, the allocation list shows one allocation per tester, each marked *Part of a group*. Open the group to see every tester's progress side by side and to **Cancel the whole group**. Each tester's allocation can still be edited, reassigned (for example when someone is away) or cancelled on its own; a test case one tester has finished stays pending for the others.

**Workload** (Repository > Workload). For one project or all you can see: each tester's open, in-progress, overdue and soon-due test cases, what they finished in the last 30 days and how many allocations they are on. More than 40 open test cases is flagged as a heavy load. Everything assigned counts, not only what came from allocations.

**Executing allocated test cases.** Allocated test cases appear in **My Work** with the allocation's name, and open in the usual Execution Console, where you record step results, evidence and defects as for any test run. The console shows which allocation the test case came from and the repository version it was copied from; if the repository has a newer approved version, it says so, but your run keeps the text it was allocated with. Execution never changes the repository test case.

**Overview** (Repository > Overview). Shows how the repository is doing: how many test cases there are and in which state, what waits for approval, how they spread over domains, the repository's health (test cases missing steps, an expected result or a domain, or not revised for 180 days) and which test cases are reused most. If you may see allocations it also shows the allocated work: how far execution has come, the pass rate, overdue and unassigned test cases, how many allocated test cases are linked to a requirement, and the busiest projects.

## Glossary

Words this guide and the screens use, in alphabetical order. On the screen, hover over or focus a dotted-underlined word to read the same explanation.

- **Allocation**: handing a set of approved Test Library test cases to a project and its testers, with a plan and dates, so each tester gets run cases to work on.
- **Allocation group**: the allocations made together when every tester does all of the cases: one allocation per tester, opened side by side so progress can be compared and cancelled as one.
- **Global Library**: test cases maintained by the platform and shared with organizations whose plan includes them. You read them and copy them into your own library; you cannot change the originals.
- **Quarantine**: marking a flaky, unreliable test case so it can be left out of new runs without deleting it. Unquarantine it when it is trustworthy again.
- **Repository version**: the version of a Test Library case that a project copy was made from. It shows when the library has a newer approved version.
- **Run case**: one test case inside one test run, with its own assignee, due date and result. Retesting makes a new run case; the earlier one is kept.
- **Shared steps**: a named set of steps you write once and insert into several test cases. Each test case gets its own copy, so changing the shared set later does not change cases already written.
- **Traceability matrix**: a grid that links each requirement to the test cases that cover it and the defects found, so you can see what is untested.
