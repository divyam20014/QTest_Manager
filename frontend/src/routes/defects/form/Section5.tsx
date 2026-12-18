

import { type RootCause } from '@/api/defects'

import { FormSection } from '@/components/FormSection'

import { PickOrType } from '@/components/PickOrType'

import { FormField } from '@/components/ui/form-field'

import { Select } from '@/components/ui/select'

import { Textarea } from '@/components/ui/textarea'

import { formatWhen } from '@/lib/formatWhen'

import { ROOT_CAUSE_LABEL, ROOT_CAUSES } from '../statusDisplay'

import { ReadOnly } from './helpers'
import { type DefectFormCtx } from './useDefectForm'

export function Section5({ ctx }: { ctx: DefectFormCtx }) {
  const { assigneeName, blur, canAssign, canListUsers, defect, errors, mode, releasesQuery, set, user, usersById, usersQuery, values, sectionProps } = ctx
  return (
    <>
    {/* 5 Ownership & Tracking */}
    <FormSection {...sectionProps(5)}>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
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
        <div className="md:col-span-2">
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
        </div>
        <ReadOnly id="df-reporter" label="Reporter" value={mode === 'edit' ? (defect?.reported_by_name ?? 'Unknown') : (user?.name ?? 'You')} help="Set automatically." />
        <ReadOnly
          id="df-date"
          label="Date Reported"
          value={mode === 'edit' ? formatWhen(defect?.date_reported ?? defect?.created_at) : 'Set when you save'}
          help="Set automatically."
        />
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
      </div>
    </FormSection>
    </>
  )
}
