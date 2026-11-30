"""ADR-163: the platform-owned global test case library.

Not tenant data: no tenant_id. Maintained only through the Platform Admin routes; tenants
read the published part. Row-level security (migration f6b8d0a2c4e5) allows writes only in
a transaction where `set_platform_context()` ran, and a trigger makes a published version
and its steps immutable. A change to a published case is a new draft version.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import UUIDPKMixin


class GlobalTestCase(Base, UUIDPKMixin):
    __tablename__ = "global_test_cases"

    display_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    display_id: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    # The position in the library, kept as text so the library needs no hierarchy tables of
    # its own; copying into a tenant resolves or creates the tenant's repository nodes by name.
    domain: Mapped[str] = mapped_column(String, nullable=False)
    product: Mapped[str | None] = mapped_column(String, nullable=True)
    sub_product: Mapped[str | None] = mapped_column(String, nullable=True)
    module: Mapped[str | None] = mapped_column(String, nullable=True)
    submodule: Mapped[str | None] = mapped_column(String, nullable=True)
    # draft (never published) | published | retired (hidden from tenants, history kept)
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="draft", server_default="draft"
    )
    # The published version tenants see and copy.
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "global_test_case_versions.id",
            use_alter=True,
            name="fk_global_test_cases_current_version",
        ),
        nullable=True,
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("platform_admins.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GlobalTestCaseVersion(Base, UUIDPKMixin):
    __tablename__ = "global_test_case_versions"
    __table_args__ = (
        UniqueConstraint(
            "global_test_case_id", "version_number", name="uq_global_test_case_versions_number"
        ),
        CheckConstraint("char_length(title) >= 5", name="ck_global_versions_title_len"),
    )

    global_test_case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("global_test_cases.id"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="draft", server_default="draft"
    )
    title: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(String, nullable=False, default="", server_default="")
    priority: Mapped[str] = mapped_column(String, nullable=False)
    test_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    severity: Mapped[str | None] = mapped_column(Text, nullable=True)
    automation_status: Mapped[str | None] = mapped_column(
        Text, nullable=True, default="Manual", server_default="Manual"
    )
    environment: Mapped[str | None] = mapped_column(Text, nullable=True)
    requirement_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    scenario_id: Mapped[str | None] = mapped_column(String, nullable=True)
    scenario_description: Mapped[str | None] = mapped_column(String, nullable=True)
    prerequisite: Mapped[str | None] = mapped_column(String, nullable=True)
    test_data: Mapped[str | None] = mapped_column(String, nullable=True)
    postconditions: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("platform_admins.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    published_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("platform_admins.id"), nullable=True
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class GlobalTestCaseVersionStep(Base, UUIDPKMixin):
    __tablename__ = "global_test_case_version_steps"
    __table_args__ = (
        UniqueConstraint("global_version_id", "step_number", name="uq_global_steps_number"),
    )

    global_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("global_test_case_versions.id"), nullable=False
    )
    step_number: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String, nullable=False)
    expected: Mapped[str] = mapped_column(String, nullable=False)
    test_data: Mapped[str | None] = mapped_column(Text, nullable=True)
