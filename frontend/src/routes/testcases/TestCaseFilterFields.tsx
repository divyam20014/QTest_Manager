import { type TestModule } from '@/api/modules'
import { type Project } from '@/api/projects'
import { AUTOMATION_STATUSES, EXECUTION_STATUSES, type TestCaseStatus, executionStatusLabel } from '@/api/testCases'
import { CommitTextFilter } from '@/components/list/CommitTextFilter'
import { ListFilterField } from '@/components/list/ListToolbar'
import { Select } from '@/components/ui/select'

import { STATUS_DISPLAY } from './statusDisplay'

const STATUSES: TestCaseStatus[] = ['draft', 'ready_for_review', 'approved', 'deprecated']

type FilterKey =
  | 'testType'
  | 'priority'
  | 'severity'
  | 'automationStatus'
  | 'environment'
  | 'executionStatus'
  | 'executedBy'
  | 'moduleId'
  | 'status'
  | 'assigneeId'
  | 'quarantined'

type Option = { code: string; label: string }

interface Props {
  scoped: boolean
  projectId?: string
  v: { projectId: string; testType: string; severity: string; automationStatus: string; environment: string; executionStatus: string; executedBy: string }
  urlFilters: { setFilters: (patch: Record<string, string>) => void }
  setFilter: (key: FilterKey, value: string) => void
  projects: Project[]
  modules: TestModule[]
  typeOptions: Option[]
  severityOptions: Option[]
  priorityOptions: Option[]
  /** null when the viewer may not list users (hides the user filters). */
  users: { id: string; name: string }[] | null
  priority: string
  moduleId: string
  status: string
  assigneeId: string
  quarantined: string
  sort: string
  isMobile: boolean
  showDeprecated: boolean
  setShowDeprecated: (value: boolean) => void
}

/** The "More filters" fields of the test case list. State lives in the URL; this only renders it. */
export function TestCaseFilterFields(props: Props) {
  const { scoped, projectId, v, urlFilters, setFilter, projects, modules, typeOptions, severityOptions, priorityOptions, users,
    priority, moduleId, status, assigneeId, quarantined, sort, isMobile, showDeprecated, setShowDeprecated } = props
  return (
    <>
      {!scoped && (
        <ListFilterField label="Project">
          <Select
            id="tc-filter-project"
            aria-label="Project"
            value={v.projectId}
            onChange={(e) => urlFilters.setFilters({ projectId: e.target.value, moduleId: '', page: '1' })}
          >
            <option value="">All projects</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </Select>
        </ListFilterField>
      )}
      <ListFilterField label="Test type">
        <Select id="tc-filter-type" aria-label="Test type" value={v.testType} onChange={(e) => setFilter('testType', e.target.value)}>
          <option value="">All test types</option>
          {typeOptions.map((o) => (
            <option key={o.code} value={o.code}>
              {o.label}
            </option>
          ))}
        </Select>
      </ListFilterField>
      <ListFilterField label="Priority">
        <Select id="tc-filter-priority" aria-label="Priority" value={priority} onChange={(e) => setFilter('priority', e.target.value)}>
          <option value="">All priorities</option>
          {priorityOptions.map((p) => (
            <option key={p.code} value={p.code}>
              {p.label}
            </option>
          ))}
        </Select>
      </ListFilterField>
      <ListFilterField label="Severity">
        <Select id="tc-filter-severity" aria-label="Severity" value={v.severity} onChange={(e) => setFilter('severity', e.target.value)}>
          <option value="">All severities</option>
          {severityOptions.map((o) => (
            <option key={o.code} value={o.code}>
              {o.label}
            </option>
          ))}
        </Select>
      </ListFilterField>
      <ListFilterField label="Automation status">
        <Select
          id="tc-filter-automation"
          aria-label="Automation status"
          value={v.automationStatus}
          onChange={(e) => setFilter('automationStatus', e.target.value)}
        >
          <option value="">Any automation status</option>
          {AUTOMATION_STATUSES.map((a) => (
            <option key={a} value={a}>
              {a}
            </option>
          ))}
        </Select>
      </ListFilterField>
      <ListFilterField label="Environment">
        <CommitTextFilter
          key={v.environment}
          id="tc-filter-environment"
          label="Environment"
          placeholder="e.g. QA"
          value={v.environment}
          onCommit={(value) => setFilter('environment', value)}
        />
      </ListFilterField>
      <ListFilterField label="Execution status">
        <Select
          id="tc-filter-execution"
          aria-label="Execution status"
          value={v.executionStatus}
          onChange={(e) => setFilter('executionStatus', e.target.value)}
        >
          <option value="">Any execution status</option>
          <option value="Executed">Executed (any result)</option>
          {EXECUTION_STATUSES.map((s) => (
            <option key={s} value={s}>
              {executionStatusLabel(s)}
            </option>
          ))}
        </Select>
      </ListFilterField>
      {users && (
        <ListFilterField label="Executed by">
          <Select
            id="tc-filter-executed-by"
            aria-label="Executed by"
            value={v.executedBy}
            onChange={(e) => setFilter('executedBy', e.target.value)}
          >
            <option value="">Anyone</option>
            {users.map((u) => (
              <option key={u.id} value={u.id}>
                {u.name}
              </option>
            ))}
          </Select>
        </ListFilterField>
      )}
      {projectId && (
        <ListFilterField label="Module">
          <Select id="tc-filter-module" aria-label="Module" value={moduleId} onChange={(e) => setFilter('moduleId', e.target.value)}>
            <option value="">All modules</option>
            {modules.map((m) => (
              <option key={m.id} value={m.id}>
                {m.parent_id ? `↳ ${m.name}` : m.name}
              </option>
            ))}
          </Select>
        </ListFilterField>
      )}
      <ListFilterField label="Review status">
        <Select id="tc-filter-review" aria-label="Review status" value={status} onChange={(e) => setFilter('status', e.target.value)}>
          <option value="">Any review status</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {STATUS_DISPLAY[s].label}
            </option>
          ))}
        </Select>
      </ListFilterField>
      {users && (
        <ListFilterField label="Assignee">
          <Select id="tc-filter-assignee" aria-label="Assignee" value={assigneeId} onChange={(e) => setFilter('assigneeId', e.target.value)}>
            <option value="">All assignees</option>
            {users.map((u) => (
              <option key={u.id} value={u.id}>
                {u.name}
              </option>
            ))}
          </Select>
        </ListFilterField>
      )}
      <ListFilterField label="Quarantine">
        <Select id="tc-filter-quarantined" aria-label="Quarantine" value={quarantined} onChange={(e) => setFilter('quarantined', e.target.value)}>
          <option value="">Any</option>
          <option value="only">Only quarantined</option>
          <option value="exclude">Exclude quarantined</option>
        </Select>
      </ListFilterField>
      {isMobile && (
        <ListFilterField label="Sort by">
          <Select
            id="tc-sort"
            aria-label="Sort by"
            value={sort}
            onChange={(e) => urlFilters.setFilters({ sort: e.target.value, page: '1' })}
          >
            <option value="created_at">Newest</option>
            <option value="title">Title (A-Z)</option>
            <option value="-title">Title (Z-A)</option>
            <option value="display_id">Test Case ID (low to high)</option>
            <option value="-display_id">Test Case ID (high to low)</option>
            <option value="priority">Priority (A-Z)</option>
            <option value="-priority">Priority (Z-A)</option>
            <option value="-last_executed_at">Last executed (newest)</option>
          </Select>
        </ListFilterField>
      )}
      <label className="flex min-h-11 items-center gap-2 text-sm md:min-h-6">
        <input type="checkbox" checked={showDeprecated} onChange={(e) => setShowDeprecated(e.target.checked)} />
        Show deprecated
      </label>
    </>
  )
}
