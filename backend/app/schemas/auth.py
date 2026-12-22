from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import StrongPassword


class TenantMatchOut(BaseModel):
    tenant_id: UUID
    tenant_name: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: StrongPassword


class VerifyEmailRequest(BaseModel):
    token: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: StrongPassword


class LoginRequest(BaseModel):
    # ADR-017: email is only unique per tenant. ADR-216: without a tenant_id the server finds
    # the organizations that accept this email *and* password; the organizations are only
    # named after the password was right (a choice is returned when there is more than one).
    tenant_id: UUID | None = None
    email: EmailStr
    # A login hashes the password once per matching organisation; cap what is accepted.
    password: str = Field(max_length=128)


class LoginResponse(BaseModel):
    mfa_required: bool = True


class MfaVerifyRequest(BaseModel):
    code: str


class MeResponse(BaseModel):
    user_id: UUID
    tenant_id: UUID
    email: str
    name: str
    role: str
    # Pass 2: the frontend previously had no way to recognize a custom role
    # (ADR-059) as admin/manager-equivalent -- several `role === 'admin'`
    # conditionals wouldn't light up for a custom role granted the same
    # real permissions. Exposing the actual permission set lets those
    # checks test capability instead of a hardcoded role name.
    permissions: list[str] = []
    # ADR-093: effective for THIS caller (a Manager/Admin always gets False), so
    # the UI can hide Reports / explain a scoped repository without extra calls.
    reports_hidden: bool = False
    tester_case_scope: bool = False
    # ADR-216: true after an admin reset; the UI must show the change-password screen.
    must_change_password: bool = False


class SessionOut(BaseModel):
    id: UUID
    created_at: datetime
    expires_at: datetime
    last_seen_at: datetime
    is_current: bool
