import { useQuery } from '@tanstack/react-query'
import { Settings as SettingsIcon } from 'lucide-react'

import { ApiError } from '@/api/client'
import { getSettings } from '@/api/settings'
import { PageHeader } from '@/components/ui/PageHeader'
import { Skeleton } from '@/components/ui/skeleton'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Tabs } from '@/components/ui/tabs'
import { AISettingsCard } from '@/routes/admin/settings/AISettings'
import { BrandingCard } from '@/routes/admin/settings/BrandingCard'
import { CustomFieldsCard, FieldOptionsCard, StatusLabelsCard } from '@/routes/admin/settings/FieldCards'
import { CapacityCard, DefectRulesCard, SettingsForm, TestRunRulesCard, TesterVisibilityCard } from '@/routes/admin/settings/GeneralSettings'
import { ExportCard, ScheduledReportsCard, ServiceTokensCard } from '@/routes/admin/settings/Integrations'
import { SubscriptionCard } from '@/routes/admin/settings/SubscriptionCard'
import { SettingsGroup } from '@/routes/admin/settings/settingsShared'

// Phase 1 (AI/SaaS vision roadmap): the tenant self-service settings
// mechanism (GAP-80 / SAAS-GAP-7), extended in Phase 3 (ADR-045) with the
// AI features' enable/disable switch and model status (ADR-228). Future
// phases (notification preferences, branding) add their own fields here
// once each is separately approved.
// Split into tabs (was ~15 stacked sections on one long-scrolling page --
// each section kept its own existing Save button, unchanged; the tabs
// are purely a navigation/grouping layer on top, not a behavior change).
// 3.10: one plain sentence at the top of each tab, so the short tab names are explained where they are used.
function TabIntro({ children }: { children: string }) {
  return <p className="text-sm text-[var(--muted-foreground)]">{children}</p>
}

export function Settings() {
  const settingsQuery = useQuery({ queryKey: ['settings'], queryFn: getSettings })
  const forbidden = settingsQuery.error instanceof ApiError && settingsQuery.error.code === 'forbidden'

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Settings"
        description="Organization-wide configuration: general details, fields, rules, integrations and plan."
      />
      <Tabs
        items={[
          {
            key: 'general',
            label: 'General',
            content: (
              <div className="flex flex-col gap-4">
                <TabIntro>Your organization's name, currency, time zone and look.</TabIntro>
                <Card>
                  <CardHeader>
                    <CardTitle>Organization Settings</CardTitle>
                  </CardHeader>
                  <CardContent>
                    {forbidden ? (
                      <div className="flex flex-col items-center gap-3 py-10 text-center">
                        <SettingsIcon className="size-8 text-[var(--muted-foreground)]" />
                        <p className="max-w-sm text-sm text-[var(--muted-foreground)]">
                          Only an Administrator can view or change organization settings.
                        </p>
                      </div>
                    ) : settingsQuery.isLoading || !settingsQuery.data ? (
                      <div role="status" className="flex flex-col gap-2"><span className="sr-only">Loading</span><Skeleton className="h-4 w-48" /><Skeleton className="h-4 w-32" /></div>
                    ) : (
                      <SettingsForm initial={settingsQuery.data} />
                    )}
                  </CardContent>
                </Card>
                <BrandingCard />
              </div>
            ),
          },
          {
            key: 'fields',
            label: 'Fields',
            content: (
              <div className="flex flex-col gap-8">
                <TabIntro>The choices in dropdowns, what statuses are called and extra fields on your records.</TabIntro>
                <SettingsGroup title="Value lists" description="The choices offered in dropdowns across the workspace.">
                  <FieldOptionsCard fieldKey="defect_severity" title="Defect Severities" />
                  <FieldOptionsCard fieldKey="defect_priority" title="Defect Priorities" />
                  <FieldOptionsCard fieldKey="test_case_priority" title="Test Case Priorities" />
                  <FieldOptionsCard fieldKey="task_type" title="Task Types" />
                  <FieldOptionsCard fieldKey="requirement_type" title="Requirement Types" />
                  <FieldOptionsCard fieldKey="requirement_priority" title="Requirement Priorities" />
                </SettingsGroup>
                <SettingsGroup title="Status labels" description="How each status is named. Task statuses are managed under Task Statuses.">
                  <StatusLabelsCard entityType="defect" title="Defect Status Labels" />
                  <StatusLabelsCard entityType="test_case" title="Test Case Status Labels" />
                </SettingsGroup>
                <SettingsGroup title="Custom fields" description="Extra fields recorded on each kind of record.">
                  <CustomFieldsCard entityType="test_case" title="Test Case Custom Fields" />
                  <CustomFieldsCard entityType="defect" title="Defect Custom Fields" />
                  <CustomFieldsCard entityType="requirement" title="Requirement Custom Fields" />
                </SettingsGroup>
              </div>
            ),
          },
          {
            key: 'rules',
            label: 'Rules',
            content: (
              <div className="flex flex-col gap-4">
                <TabIntro>What testers see and the rules for test runs, defects and capacity.</TabIntro>
                <TesterVisibilityCard />
                <TestRunRulesCard />
                <DefectRulesCard />
                <CapacityCard />
              </div>
            ),
          },
          {
            key: 'integrations',
            label: 'Integrations',
            content: (
              <div className="flex flex-col gap-4">
                <TabIntro>Let other tools reach Q-Vera and switch on optional helpers.</TabIntro>
                <ServiceTokensCard />
                <AISettingsCard />
              </div>
            ),
          },
          {
            key: 'plan',
            label: 'Plan & data',
            content: (
              <div className="flex flex-col gap-4">
                <TabIntro>Your plan, exporting your data and scheduled reports.</TabIntro>
                <SubscriptionCard />
                <ExportCard />
                <ScheduledReportsCard />
              </div>
            ),
          },
        ]}
      />
    </div>
  )
}
