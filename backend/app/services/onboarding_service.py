"""Role-based getting-started checklist.

Every step is derived from what the signed-in user has actually done (their own
test cases, runs, defects, invites), so there is nothing to tick by hand and no
new table. A step is done once the matching record exists.
"""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.defect import Defect
from app.models.execution import TestRun, TestRunCase
from app.models.identity import User
from app.models.project import Project
from app.models.test_case import TestCase
from app.models.user_invite import UserInvite
from app.schemas.onboarding import OnboardingChecklist, OnboardingStep

_Check = Callable[[Session, UUID, UUID], bool]


def _any(db: Session, query) -> bool:
    return (db.execute(query.limit(1)).first()) is not None


def _wrote_case(db: Session, tenant_id: UUID, user_id: UUID) -> bool:
    return _any(
        db,
        select(TestCase.id).where(TestCase.tenant_id == tenant_id, TestCase.created_by == user_id),
    )


def _ran_test(db: Session, tenant_id: UUID, user_id: UUID) -> bool:
    return _any(
        db,
        select(TestRunCase.id).where(
            TestRunCase.tenant_id == tenant_id, TestRunCase.executed_by == user_id
        ),
    )


def _logged_defect(db: Session, tenant_id: UUID, user_id: UUID) -> bool:
    return _any(
        db,
        select(Defect.id).where(Defect.tenant_id == tenant_id, Defect.reported_by == user_id),
    )


def _created_run(db: Session, tenant_id: UUID, user_id: UUID) -> bool:
    return _any(
        db,
        select(TestRun.id).where(TestRun.tenant_id == tenant_id, TestRun.executed_by == user_id),
    )


def _has_project(db: Session, tenant_id: UUID, user_id: UUID) -> bool:
    return _any(db, select(Project.id).where(Project.tenant_id == tenant_id))


def _invited_someone(db: Session, tenant_id: UUID, user_id: UUID) -> bool:
    invited = _any(
        db,
        select(UserInvite.id).where(
            UserInvite.tenant_id == tenant_id, UserInvite.invited_by == user_id
        ),
    )
    if invited:
        return True
    others = db.execute(
        select(func.count(User.id)).where(User.tenant_id == tenant_id, User.id != user_id)
    ).scalar_one()
    return others > 0


# (key, title, hint, where to go, check)
_Step = tuple[str, str, str, str, _Check]

_TESTER: list[_Step] = [
    (
        "write_case",
        "Write a test case",
        "Open the test repository and add your first test case.",
        "/test-repository",
        _wrote_case,
    ),
    (
        "run_test",
        "Execute a test",
        "Open My Work, start an assigned run and record a result.",
        "/my-work",
        _ran_test,
    ),
    (
        "log_defect",
        "Log a defect",
        "Report a failed step as a defect so it reaches the developer.",
        "/defects/new",
        _logged_defect,
    ),
]

_MANAGER: list[_Step] = [
    (
        "write_case",
        "Write or review a test case",
        "Add a test case to the repository or approve one waiting for review.",
        "/test-repository",
        _wrote_case,
    ),
    (
        "create_run",
        "Create a test run",
        "Pick approved test cases and start a run so work can be allocated.",
        "/test-runs",
        _created_run,
    ),
    (
        "log_defect",
        "Log a defect",
        "Record a defect and link it to the test case that found it.",
        "/defects/new",
        _logged_defect,
    ),
]

_ADMIN: list[_Step] = [
    (
        "create_project",
        "Create a project",
        "Projects hold the test cases, runs and defects of one product.",
        "/projects",
        _has_project,
    ),
    (
        "invite_user",
        "Invite a teammate",
        "Invite people one at a time, or upload a CSV to invite a whole team.",
        "/admin/users",
        _invited_someone,
    ),
    (
        "write_case",
        "Write a test case",
        "Add a first test case so the team has an example to follow.",
        "/test-repository",
        _wrote_case,
    ),
]


def _steps_for(role_code: str) -> list[_Step]:
    if role_code == "admin":
        return _ADMIN
    if role_code == "manager":
        return _MANAGER
    # Testers and any custom role start with the tester path.
    return _TESTER


def get_checklist(
    db: Session, tenant_id: UUID, user_id: UUID, role_code: str
) -> OnboardingChecklist:
    steps = [
        OnboardingStep(
            key=key, title=title, hint=hint, path=path, done=check(db, tenant_id, user_id)
        )
        for key, title, hint, path, check in _steps_for(role_code)
    ]
    done = sum(1 for s in steps if s.done)
    return OnboardingChecklist(
        role=role_code,
        steps=steps,
        completed=done,
        total=len(steps),
        is_complete=done == len(steps),
    )
