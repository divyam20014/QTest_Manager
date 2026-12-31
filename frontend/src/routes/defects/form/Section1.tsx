

import { Copy } from 'lucide-react'

import { FormSection } from '@/components/FormSection'

import { MarkdownEditor } from '@/components/Markdown'

import { FormField } from '@/components/ui/form-field'
import { IconButton } from '@/components/ui/icon-button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

import { Select } from '@/components/ui/select'
import { TaskPicker } from '@/components/TaskPicker'

import { copyText } from '@/lib/clipboard'

import { type DefectFormCtx } from './useDefectForm'

export function ProjectField({ ctx }: { ctx: DefectFormCtx }) {
  const { blur, defect, errors, mode, projectChoices, setValues, values } = ctx
  return (
    <>
      {mode === 'create' ? (
        <FormField id="df-project" label="Project" required error={errors.project_id}>
          {(f) => (
            <Select
              {...f}
              value={values.project_id}
              onChange={(e) => {
                // Module, linked test cases and releases belong to one project.
                setValues((v) => ({ ...v, project_id: e.target.value, module_id: '', task_id: '', test_case_ids: [] }))
                blur('project_id')
              }}
            >
              <option value="">Select a project…</option>
              {projectChoices.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      ) : (
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="df-project-name">Project</Label>
          <Input id="df-project-name" readOnly value={defect?.project_name ?? ''} className="bg-[var(--muted)]/40" />
        </div>
      )}
    </>
  )
}

export function TitleField({ ctx }: { ctx: DefectFormCtx }) {
  const { blur, errors, set, values } = ctx
  return (
    <FormField id="df-title" label="Title" required error={errors.title}>
      {(f) => (
        <Input {...f} maxLength={255} value={values.title} onChange={(e) => set('title', e.target.value)} onBlur={() => blur('title')} />
      )}
    </FormField>
  )
}

export function DescriptionField({ ctx }: { ctx: DefectFormCtx }) {
  const { blur, errors, set, values } = ctx
  return (
    <MarkdownEditor
      id="df-description"
      label="Description"
      required
      value={values.description}
      onChange={(v) => set('description', v)}
      onBlur={() => blur('description')}
      error={errors.description}
      helper="What is wrong and where. Markdown is supported (lists, tables, **bold**). HTML is not stored."
      rows={4}
      maxLength={20000}
    />
  )
}

export function ModuleField({ ctx }: { ctx: DefectFormCtx }) {
  const { errors, modules, projectId, set, values } = ctx
  return (
    <FormField id="df-module" label="Module" error={errors.module_id}>
      {(f) => (
        <Select {...f} value={values.module_id} disabled={!projectId} onChange={(e) => set('module_id', e.target.value)}>
          <option value="">{projectId ? 'Not set' : 'Choose a project first'}</option>
          {modules.map((m) => (
            <option key={m.id} value={m.id}>
              {m.parent_id ? `↳ ${m.name}` : m.name}
            </option>
          ))}
        </Select>
      )}
    </FormField>
  )
}

export function TaskField({ ctx }: { ctx: DefectFormCtx }) {
  const { errors, projectId, set, values } = ctx
  return (
    <FormField id="df-task" label="Task" helper="Optional. The task this defect belongs to." error={errors.task_id}>
      {(f) => (
        <TaskPicker
          id={f.id}
          projectId={projectId}
          value={values.task_id}
          onChange={(id) => set('task_id', id)}
          error={!!errors.task_id}
        />
      )}
    </FormField>
  )
}

export function Section1({ ctx }: { ctx: DefectFormCtx }) {
  const { defect, mode, showToast, sectionProps } = ctx
  return (
    <>
    {/* 1 Defect Overview */}
    <FormSection {...sectionProps(1)}>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {mode === 'edit' && <div className="flex flex-col gap-1.5">
          <Label htmlFor="df-display-id">Defect ID</Label>
          <div className="flex items-center gap-1">
            <Input
              id="df-display-id"
              readOnly
              value={defect?.display_id ?? ''}
              placeholder="Assigned when you save"
              aria-describedby="df-display-id-help"
              className="bg-[var(--muted)]/40 font-mono"
            />
            {defect?.display_id && (
              <IconButton
                aria-label="Copy Defect ID"
                variant="secondary"
                onClick={async () => {
                  const ok = await copyText(defect.display_id!)
                  showToast(ok ? 'success' : 'error', ok ? 'Defect ID copied' : 'Could not copy the ID')
                }}
              >
                <Copy aria-hidden="true" />
              </IconButton>
            )}
          </div>
          <p id="df-display-id-help" className="text-xs text-[var(--muted-foreground)]">
            {mode === 'edit' && !defect?.display_id ? 'This older defect has no generated ID.' : 'Generated automatically and never changes.'}
          </p>
        </div>}
        <ProjectField ctx={ctx} />
      </div>

      <TitleField ctx={ctx} />

      <DescriptionField ctx={ctx} />

      <ModuleField ctx={ctx} />

      <TaskField ctx={ctx} />
    </FormSection>
    </>
  )
}
