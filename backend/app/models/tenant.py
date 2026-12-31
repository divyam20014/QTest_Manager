from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, DateTime, Numeric, String, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import UUIDPKMixin


class Tenant(Base, UUIDPKMixin):
    __tablename__ = "tenants"
    __table_args__ = (
        CheckConstraint(
            "status in ('pending','approved','suspended','inactive')", name="ck_tenants_status"
        ),
        CheckConstraint(
            "primary_domain is null or primary_domain in "
            "('Motor','Health','Travel','Life','Property','Other')",
            name="ck_tenants_primary_domain",
        ),
        CheckConstraint("ai_provider in ('local')", name="ck_tenants_ai_provider"),
    )

    name: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="pending", server_default="pending"
    )
    default_currency_code: Mapped[str] = mapped_column(
        String(3), nullable=False, default="USD", server_default="USD"
    )
    default_timezone: Mapped[str] = mapped_column(
        String, nullable=False, default="UTC", server_default="UTC"
    )
    # ADR-045 tenant AI switch. ADR-228: the provider is the local model server
    # ("local"); the Gemini API-key column was dropped.
    ai_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    ai_provider: Mapped[str] = mapped_column(
        String, nullable=False, default="local", server_default="local"
    )
    # ADR-236: test case and defect text may be sent to external AI providers. Off by default.
    ai_external_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # ADR-093: Tester visibility switches, both OFF by default.
    testers_see_assigned_cases_only: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    reports_hidden_from_testers: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # ADR-158: hours a person can be allocated per week.
    weekly_capacity_hours: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("40"), server_default="40"
    )
    # ADR-156: a fixed defect must be Verified before it can be Closed.
    require_verify_before_close: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # ADR-152: new test runs must name an environment and a build.
    require_run_environment_build: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # BRD gap Phase 4 / ADR-073 (FR-AUTH-04): the organisation's primary
    # insurance domain, chosen (optionally) at signup. Purely a default for
    # new projects' Domain field -- it never restricts which domains a
    # project may use. NULL = not set; 'Other' = another or several domains.
    primary_domain: Mapped[str | None] = mapped_column(String, nullable=True)
    # ADR-139: the domains this organization's projects may use. NULL = the built-in list.
    project_domains: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)

    # Tier 4 / ADR-054: tenant branding (PV-11.4), reusing Phase 1's
    # tenant-settings mechanism rather than inventing a second one.
    # brand_logo_ref is an opaque storage reference (app/core/storage.py),
    # never a raw filesystem path.
    brand_display_name: Mapped[str | None] = mapped_column(String, nullable=True)
    brand_primary_color: Mapped[str | None] = mapped_column(String(7), nullable=True)
    brand_logo_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    brand_logo_mime_type: Mapped[str | None] = mapped_column(String, nullable=True)
    # ADR-219: the product name is Q-Vera. A tenant admin may set a display name only when a
    # platform admin has switched this on for the tenant (default off).
    brand_rename_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    # ADR-125: tenant workspace defaults (sidebar entries, project tabs, list view modes), one
    # validated JSON document (schemas/workspace.py). NULL = built-in defaults.
    workspace_config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Tier 4 / ADR-054: tenant-configurable IP allowlist (PV-11.3). NULL/empty
    # means "no restriction" -- existing tenants are unaffected until they
    # opt in. Stored as CIDR-notation strings, validated at the API layer.
    ip_allowlist: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)

    # Tier 4 / ADR-054: data residency readiness (PV-11.6) -- metadata only,
    # platform-admin-settable at tenant creation. No per-region deployment
    # topology exists yet; see docs/DATA_RESIDENCY.md.
    data_region: Mapped[str] = mapped_column(
        String, nullable=False, default="us", server_default="us"
    )
