

import { type Defect } from '@/api/defects'

import { FormSection } from '@/components/FormSection'

import { FormField } from '@/components/ui/form-field'

import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

import { Select } from '@/components/ui/select'

import { planTransition, resolutionExplanation } from '@/lib/defectWorkflow'

import { omit } from './helpers'
import { type DefectFormCtx } from './useDefectForm'

export function SeverityField({ ctx }: { ctx: DefectFormCtx }) {
  const { blur, errors, set, severitiesQuery, values } = ctx
  return (
    <FormField id="df-severity" label="Severity" required error={errors.severity}>
      {(f) => (
        <Select
          {...f}
          value={values.severity}
          onChange={(e) => {
            set('severity', e.target.value)
            blur('severity')
          }}
        >
          <option value="">Select severity…</option>
          {values.severity && !(severitiesQuery.data ?? []).some((o) => o.code === values.severity) && (
            <option value={values.severity}>{values.severity}</option>
          )}
          {(severitiesQuery.data ?? []).map((o) => (
            <option key={o.code} value={o.code}>
              {o.label}
            </option>
          ))}
        </Select>
      )}
    </FormField>
  )
}

export function PriorityField({ ctx }: { ctx: DefectFormCtx }) {
  const { blur, errors, priorityOptions, set, values } = ctx
  return (
    <FormField id="df-priority" label="Priority" required error={errors.priority}>
      {(f) => (
        <Select
          {...f}
          value={values.priority}
          onChange={(e) => {
            set('priority', e.target.value)
            blur('priority')
          }}
        >
          <option value="">Select priority…</option>
          {values.priority && !priorityOptions.some((o) => o.code === values.priority) && (
            <option value={values.priority}>{values.priority}</option>
          )}
          {priorityOptions.map((o) => (
            <option key={o.code} value={o.code}>
              {o.label}
            </option>
          ))}
        </Select>
      )}
    </FormField>
  )
}

export function StatusField({ ctx }: { ctx: DefectFormCtx }) {
  const { canClose, canVerify, currentStatus, errors, initial, mode, serverErrors, setServerErrors, setValues, setVerifyConfirmed, statusChoices, statusLocked, values } = ctx
  return (
    <FormField
      id="df-status"
      label="Status"
      error={errors.status}
      helper={
        mode === 'create'
          ? 'A new defect is New, or Assigned once you choose an assignee.'
          : statusLocked
            ? 'You do not have permission to change the status.'
            : `Only the statuses a ${currentStatus} defect may move to are listed.`
      }
    >
      {(f) => (
        <Select
          {...f}
          value={values.status}
          disabled={statusLocked}
          onChange={(e) => {
            const next = e.target.value
            setValues((v) => ({
              ...v,
              status: next,
              resolution:
                next === initial.status
                  ? initial.resolution
                  : (planTransition(initial.status, next as Defect['status']).defaultResolution ?? ''),
            }))
            if (serverErrors.status) setServerErrors((s) => omit(s, 'status'))
            setVerifyConfirmed(false)
          }}
        >
          {statusChoices.map((s) => {
            const needsClose = mode === 'edit' && s !== initial.status && planTransition(initial.status, s as Defect['status']).needsClosePermission
            // ADR-143: verifying a fix is a test result.
            const blocked =
              needsClose && !canClose
                ? 'needs close permission'
                : mode === 'edit' && s !== initial.status && s === 'Verified' && !canVerify
                  ? 'needs permission to run tests'
                  : null
            return (
              <option key={s} value={s} disabled={blocked !== null}>
                {s === initial.status && mode === 'edit' ? `${s} (current)` : blocked ? `${s} (${blocked})` : s}
              </option>
            )
          })}
        </Select>
      )}
    </FormField>
  )
}

export function Section4({ ctx }: { ctx: DefectFormCtx }) {
  const { errors, plan, set, setVerifyConfirmed, showResolution, statusChanged, statusRule, values, verifyConfirmed, sectionProps } = ctx
  return (
    <>
    {/* 4 Classification */}
    <FormSection {...sectionProps(4)}>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <SeverityField ctx={ctx} />
        <PriorityField ctx={ctx} />
        <StatusField ctx={ctx} />
        {showResolution ? (
          <FormField
            id="df-resolution"
            label="Resolution"
            required={!!plan?.needsResolution}
            error={errors.resolution}
            helper={resolutionExplanation(values.status)}
          >
            {(f) => (
              <Select {...f} value={values.resolution} onChange={(e) => set('resolution', e.target.value)}>
                <option value="">{statusRule.required ? 'Select a resolution…' : 'None'}</option>
                {statusRule.allowed.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
        ) : (
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="df-resolution-note">Resolution</Label>
            <Input id="df-resolution-note" readOnly value="Not used for this status" className="bg-[var(--muted)]/40" />
            <p className="text-xs text-[var(--muted-foreground)]">{resolutionExplanation(values.status)}</p>
          </div>
        )}
      </div>
      {statusChanged && plan?.needsVerification && (
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-1" checked={verifyConfirmed} onChange={(e) => setVerifyConfirmed(e.target.checked)} />
          I confirm this defect has been verified and should be closed.
        </label>
      )}
    </FormSection>
    </>
  )
}
