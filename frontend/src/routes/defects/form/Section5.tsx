

import { type RootCause } from '@/api/defects'

import { FormSection } from '@/components/FormSection'

import { PickOrType } from '@/components/PickOrType'

import { FormField } from '@/components/ui/form-field'

import { Select } from '@/components/ui/select'

import { Textarea } from '@/components/ui/textarea'


import { ROOT_CAUSE_LABEL, ROOT_CAUSES } from '../statusDisplay'

import { ReadOnly } from './helpers'
import { type DefectFormCtx } from './useDefectForm'

export function RootCauseField({ ctx }: { ctx: DefectFormCtx }) {
  const { errors, set, values } = ctx
  return (
    <FormField id="df-root-cause" label="Root Cause" error={errors.root_cause}>
      {(f) => (
        <Select {...f} value={values.root_cause} onChange={(e) => set('root_cause', e.target.value as RootCause | '')}>
          <option value="">Uncategorized</option>
          {ROOT_CAUSES.map((rc) => (
            <option key={rc} value={rc}>
              {ROOT_CAUSE_LABEL[rc]}
            </option>
          ))}
        </Select>
      )}
    </FormField>
  )
}

export function FixVersionField({ ctx }: { ctx: DefectFormCtx }) {
  const { blur, errors, releasesQuery, set, values } = ctx
  return (
    <FormField id="df-fix-version" label="Fix Version / Target Milestone" error={errors.fix_version} helper="Pick a release or type a version.">
      {(f) => (
        <PickOrType
          field={f}
          value={values.fix_version}
          onChange={(v) => set('fix_version', v)}
          onBlur={() => blur('fix_version')}
          choices={(releasesQuery.data ?? []).map((r) => r.name)}
          typedLabel="Fix version (typed)"
          placeholder="e.g. 2.5.0"
        />
      )}
    </FormField>
  )
}

export function RootCauseNotesField({ ctx }: { ctx: DefectFormCtx }) {
  const { blur, errors, set, values } = ctx
  return (
    <FormField id="df-root-cause-notes" label="Root Cause Notes" error={errors.root_cause_notes}>
      {(f) => (
        <Textarea
          {...f}
          rows={3}
          maxLength={10000}
          value={values.root_cause_notes}
          onChange={(e) => set('root_cause_notes', e.target.value)}
          onBlur={() => blur('root_cause_notes')}
        />
      )}
    </FormField>
  )
}

export function AssigneeField({ ctx }: { ctx: DefectFormCtx }) {
  const { assigneeName, canAssign, canListUsers, errors, mode, set, usersById, usersQuery, values } = ctx
  return (
    <>
      {canAssign && canListUsers ? (
        <FormField id="df-assignee" label="Assignee" error={errors.assigned_to} helper="Must be an active member of the project.">
          {(f) => (
            <Select {...f} value={values.assigned_to} onChange={(e) => set('assigned_to', e.target.value)}>
              <option value="">Unassigned</option>
              {values.assigned_to && !usersById.has(values.assigned_to) && <option value={values.assigned_to}>{assigneeName}</option>}
              {(usersQuery.data ?? []).filter((u) => u.is_active).map((u) => (
                <option key={u.id} value={u.id}>
                  {u.name}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      ) : (
        <ReadOnly
          id="df-assignee-ro"
          label="Assignee"
          value={mode === 'edit' ? assigneeName : 'Unassigned'}
          help={canAssign ? 'Choosing an assignee needs access to the user list.' : 'You need the Assign defects permission to change the assignee.'}
        />
      )}
    </>
  )
}

export function Section5({ ctx }: { ctx: DefectFormCtx }) {
  const { sectionProps } = ctx
  return (
    <>
    {/* 5 Ownership & Tracking */}
    <FormSection {...sectionProps(5)}>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <RootCauseField ctx={ctx} />
        <FixVersionField ctx={ctx} />
        <div className="md:col-span-2">
          <RootCauseNotesField ctx={ctx} />
        </div>
        {/* Reporter and Date Reported are set automatically: shown on the defect's page, not asked for here (3.5). */}
        <AssigneeField ctx={ctx} />
      </div>
    </FormSection>
    </>
  )
}
