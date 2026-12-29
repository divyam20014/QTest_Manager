from app.models.access_rule import AccessRule
from app.models.ai_knowledge import (
    AIKnowledgeChunk,
    AIKnowledgeSource,
    InsuranceRule,
    InsuranceRuleVersion,
    PremiumPlan,
    PremiumPlanVersion,
)
from app.models.ai_platform import (
    AIAgent,
    AIAgentVersion,
    AIApproval,
    AIDraftRecord,
    AIEvalRun,
    AIExecution,
    AIExecutionStep,
    AIFeedback,
    AIReportSchedule,
    AITenantAgentSetting,
)
from app.models.ai_usage import AIUsageLog
from app.models.allocation import (
    TestAllocation,
    TestAllocationAssignment,
    TestAllocationGroup,
    TestAllocationItem,
    TestAllocationReminder,
)
from app.models.audit import AuditChainCheckpoint, AuditLog
from app.models.background_job import BackgroundJob
from app.models.comment import Comment, CommentMention
from app.models.dashboard import Dashboard, DashboardWidget
from app.models.defect import Defect, DefectLink
from app.models.entity_counter import EntityCounter
from app.models.execution import ExecutionStep, TestRun, TestRunCase
from app.models.field_customization import (
    CustomFieldDefinition,
    CustomFieldValue,
    FieldOption,
    StatusLabel,
)
from app.models.global_library import (
    GlobalTestCase,
    GlobalTestCaseVersion,
    GlobalTestCaseVersionStep,
)
from app.models.idempotency import IdempotencyKey
from app.models.identity import (
    MfaChallenge,
    Permission,
    PlatformAdmin,
    PlatformAdminRecoveryCode,
    PlatformSession,
    Role,
    RolePermission,
    Session,
    User,
)
from app.models.import_session import ImportSession
from app.models.marketing import MarketingLead
from app.models.notification import Notification
from app.models.planning import Milestone, Sprint, SprintTaskHistory, TaskDependency
from app.models.platform_audit import PlatformAuditEvent
from app.models.project import Project, ProjectMember
from app.models.release_mgmt import ReleaseApproval, ReleaseChecklistItem
from app.models.report_schedule import ReportSchedule
from app.models.repository import RepoDomain, RepoModule, RepoProduct
from app.models.repository_approval import (
    ApprovalWorkflow,
    ApprovalWorkflowStep,
    TestCaseApproval,
    TestCaseApprovalDecision,
)
from app.models.repository_io import RepositoryExportJob, RepositoryImportJob
from app.models.repository_suite import RepoSuite, RepoSuiteVersion, RepoSuiteVersionCase
from app.models.requirement import (
    Requirement,
    RequirementAcceptanceCriterion,
    RequirementTestCaseLink,
    RequirementVersion,
)
from app.models.resource import ResourceAllocation, WorkLog
from app.models.saved_report import SavedReport
from app.models.saved_view import SavedView
from app.models.service_token import ServiceToken
from app.models.shared_step import SharedStep
from app.models.subscription import Plan, Subscription
from app.models.task import Task, TaskStatus, TaskTestCaseLink
from app.models.team import Team, TeamMember
from app.models.tenant import Tenant
from app.models.test_asset import Build, Environment, Release
from app.models.test_case import (
    Attachment,
    TestCase,
    TestCaseVersion,
    TestCaseVersionStep,
)
from app.models.test_data_set import TestDataSet, TestDataSetRow
from app.models.test_module import TestModule
from app.models.test_plan import TestPlan, TestPlanRun
from app.models.test_suite import TestSuite, TestSuiteCase
from app.models.user_invite import UserInvite
from app.models.user_pin_list import UserPinList

__all__ = [
    "Milestone",
    "ReleaseApproval",
    "ResourceAllocation",
    "WorkLog",
    "ReleaseChecklistItem",
    "Sprint",
    "SprintTaskHistory",
    "TaskDependency",
    "Team",
    "TeamMember",
    "Tenant",
    "PlatformAdmin",
    "PlatformAdminRecoveryCode",
    "PlatformAuditEvent",
    "PlatformSession",
    "Role",
    "Permission",
    "RolePermission",
    "User",
    "Session",
    "MfaChallenge",
    "Project",
    "ProjectMember",
    "TestCase",
    "TestCaseVersion",
    "TestCaseVersionStep",
    "Attachment",
    "TestRun",
    "TestRunCase",
    "ExecutionStep",
    "Defect",
    "DefectLink",
    "AuditChainCheckpoint",
    "AuditLog",
    "IdempotencyKey",
    "Requirement",
    "RequirementAcceptanceCriterion",
    "RequirementVersion",
    "RequirementTestCaseLink",
    "AIUsageLog",
    "AIAgent",
    "AIAgentVersion",
    "AIApproval",
    "AIDraftRecord",
    "AIEvalRun",
    "AIFeedback",
    "AIReportSchedule",
    "AIExecution",
    "AIExecutionStep",
    "AIKnowledgeChunk",
    "AIKnowledgeSource",
    "InsuranceRule",
    "InsuranceRuleVersion",
    "PremiumPlan",
    "PremiumPlanVersion",
    "AITenantAgentSetting",
    "Comment",
    "CommentMention",
    "MarketingLead",
    "Notification",
    "Plan",
    "Subscription",
    "UserInvite",
    "BackgroundJob",
    "Environment",
    "Build",
    "Release",
    "TestModule",
    "GlobalTestCase",
    "GlobalTestCaseVersion",
    "GlobalTestCaseVersionStep",
    "TestAllocation",
    "TestAllocationItem",
    "TestAllocationAssignment",
    "TestAllocationGroup",
    "TestAllocationReminder",
    "RepoSuite",
    "RepoSuiteVersion",
    "RepoSuiteVersionCase",
    "RepositoryImportJob",
    "RepositoryExportJob",
    "ApprovalWorkflow",
    "ApprovalWorkflowStep",
    "TestCaseApproval",
    "TestCaseApprovalDecision",
    "RepoDomain",
    "RepoProduct",
    "RepoModule",
    "SharedStep",
    "ServiceToken",
    "AccessRule",
    "FieldOption",
    "StatusLabel",
    "CustomFieldDefinition",
    "CustomFieldValue",
    "ReportSchedule",
    "SavedReport",
    "Dashboard",
    "DashboardWidget",
    "EntityCounter",
    "ImportSession",
    "SavedView",
    "UserPinList",
    "TestDataSet",
    "TestDataSetRow",
    "TestSuite",
    "TestSuiteCase",
    "TestPlan",
    "TestPlanRun",
    "Task",
    "TaskStatus",
    "TaskTestCaseLink",
]

# ADR-070: registers the soft-delete SELECT filter (side-effect import).
from app.models import soft_delete as _soft_delete  # noqa: E402,F401
