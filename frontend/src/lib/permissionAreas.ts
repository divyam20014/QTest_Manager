// 3.10: the permission matrix groups permissions by the first part of their code (`repository.edit` is in
// `repository`). This gives each group a plain-language name for the page; an unknown prefix is shown
// capitalised, so a new permission is never hidden by a missing label.
const AREAS: Record<string, string> = {
  access_rule: 'Access rules',
  ai: 'AI (agents, knowledge, insurance rules)',
  allocation: 'Allocation',
  audit: 'Audit log',
  comment: 'Comments',
  defect: 'Defects',
  environment: 'Environments',
  executionstep: 'Step execution',
  field_customization: 'Custom fields',
  integration: 'Integrations',
  planning: 'Planning',
  project: 'Projects',
  record: 'Contributions',
  release: 'Releases',
  report: 'Reports',
  repository: 'Test Library',
  requirement: 'Requirements',
  role: 'Roles',
  task: 'Work items',
  task_status: 'Task statuses',
  team: 'Teams',
  tenant: 'Organization settings',
  testcase: 'Test cases',
  testrun: 'Test runs',
  user: 'Users',
  worklog: 'Time logs',
}

export function permissionAreaLabel(prefix: string): string {
  const known = AREAS[prefix]
  if (known) return known
  const spaced = prefix.replace(/_/g, ' ')
  return spaced.charAt(0).toUpperCase() + spaced.slice(1)
}
