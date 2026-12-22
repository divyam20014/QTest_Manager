from uuid import UUID

from pydantic import BaseModel


class RequirementRefOut(BaseModel):
    """A requirement reached from a defect (through the defect's test cases)."""

    id: UUID
    project_id: UUID
    display_id: str | None
    title: str
    status: str


class DefectRefOut(BaseModel):
    """A defect reached from a requirement (through the requirement's test cases)."""

    id: UUID
    project_id: UUID
    display_id: str | None
    title: str
    status: str
    severity: str
    priority: str
    is_open: bool
