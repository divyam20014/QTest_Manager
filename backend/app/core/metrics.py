"""ADR-159: every metric the reports show, defined once.

The labels on dashboards and reports use these names and link to this list, so one word means one
formula. Where an older figure counted something else, it keeps its numbers and gets the precise
name (for example "Step pass rate"), instead of being recalculated.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Metric:
    key: str
    name: str
    formula: str
    # Where it appears, so that a reader can tell which figure they are looking at.
    shown_in: str


METRICS: tuple[Metric, ...] = (
    Metric(
        "pass_rate",
        "Pass rate",
        "Test cases by their latest result: passed ÷ (passed + failed + blocked). Test cases not "
        "yet run, and results marked N/A, are not counted.",
        "Release readiness, the project dashboard, the release and sprint reports",
    ),
    Metric(
        "step_pass_rate",
        "Step pass rate",
        "Executed steps: passed steps ÷ all steps with a verdict, over the period shown.",
        "The dashboard's execution trend and key numbers",
    ),
    Metric(
        "run_case_pass_rate",
        "Run-case pass rate",
        "Run cases: passed ÷ completed (passed, failed, blocked and N/A), in the runs of a plan "
        "or the whole project.",
        "Test plans and the whole-project readiness report",
    ),
    Metric(
        "execution_completion",
        "Execution completion",
        "Run cases that are completed (passed, failed, blocked or N/A) ÷ all run cases.",
        "Test plans and the whole-project readiness report",
    ),
    Metric(
        "requirement_coverage",
        "Requirement coverage",
        "Requirements that are not retired and have at least one linked test case ÷ requirements "
        "that are not retired.",
        "Requirements, the traceability matrix, release readiness",
    ),
    Metric(
        "open_defects",
        "Open defects",
        "Defects in the statuses New, Open, Assigned, In Progress, Reopened or Retest.",
        "Dashboards, release readiness, the fix-and-retest report",
    ),
    Metric(
        "task_progress",
        "Task progress",
        "Tasks whose status is of the Done kind ÷ all tasks (for one task: its sub-tasks done "
        "÷ its sub-tasks).",
        "Task pages, the project dashboard, release readiness",
    ),
    Metric(
        "velocity",
        "Velocity",
        "Estimated hours of the tasks that were done when a sprint closed, for each of the last "
        "closed sprints. Tasks without an estimate count as zero hours.",
        "The sprint report",
    ),
    Metric(
        "planned_added_removed",
        "Planned, added, removed",
        "Planned: tasks in a sprint when it started. Added: joined after it started. Removed: "
        "left after it started. A task that left and came back counts as it first did.",
        "The sprint report",
    ),
    Metric(
        "fix_time",
        "Time to verify a fix",
        "Days from a defect being marked Fixed to it being Verified or Closed, for fixes that "
        "have been verified. Each fix of a reopened defect counts separately.",
        "The fix-and-retest report",
    ),
    Metric(
        "reopen_rate",
        "Reopen rate",
        "Defects that were reopened at least once ÷ defects that were ever marked Fixed.",
        "The fix-and-retest report",
    ),
    Metric(
        "workload",
        "Planned and logged hours",
        "Planned: allocated hours per week. Logged: hours people logged on tasks, by week "
        "(Monday to Sunday).",
        "The workload view and report",
    ),
)
