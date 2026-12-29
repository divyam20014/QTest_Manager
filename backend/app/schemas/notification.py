from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

NotificationType = Literal[
    "mention",
    "test_case_assigned",
    "defect_closed",
    "review_requested",
    "review_decided",
    "run_case_assigned",
    "test_run_completed",
    "defect_sla_breach",
    "defect_assigned",
    "defect_reopened",
    "defect_retest",
    "allocation_reminder",
    "allocation_released",
    "defect_fixed",
    "task_assigned",
    "release_signed_off",
    "ai_report_ready",
]
NotificationEntityType = Literal[
    "test_case",
    "defect",
    "execution_step",
    "test_run",
    "repository_case",
    "task",
    "release",
    "ai_execution",
]


class NotificationOut(BaseModel):
    id: UUID
    type: NotificationType
    title: str
    body: str
    entity_type: NotificationEntityType
    entity_id: UUID
    project_id: UUID | None = None
    read_at: datetime | None
    created_at: datetime


class UnreadCountOut(BaseModel):
    count: int


class MarkAllReadOut(BaseModel):
    marked_count: int
