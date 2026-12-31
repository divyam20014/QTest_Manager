

import { FormSection } from '@/components/FormSection'

import { MarkdownEditor } from '@/components/Markdown'

import { StepBuilder } from '@/components/StepBuilder'

import { omit } from './helpers'
import { type DefectFormCtx } from './useDefectForm'

export function PreconditionsField({ ctx }: { ctx: DefectFormCtx }) {
  const { blur, errors, set, values } = ctx
  return (
    <MarkdownEditor
      id="df-preconditions"
      label="Preconditions"
      value={values.preconditions}
      onChange={(v) => set('preconditions', v)}
      onBlur={() => blur('preconditions')}
      error={errors.preconditions}
      helper="Optional: what must be true before the steps (account, data, state)."
      rows={3}
      maxLength={10000}
    />
  )
}

export function StepsField({ ctx }: { ctx: DefectFormCtx }) {
  const { errors, serverErrors, setServerErrors, setStepServerErrors, setValues, stepServerErrors, submitted, values } = ctx
  return (
    <div className="contents">
      <StepBuilder
        steps={values.steps}
        onChange={(steps) => {
          setValues((v) => ({ ...v, steps }))
          if (serverErrors.steps) setServerErrors((s) => omit(s, 'steps'))
          if (Object.keys(stepServerErrors).length) setStepServerErrors({})
        }}
        fields="defect"
        label="Steps to Reproduce"
        idPrefix="df-step"
        showErrors={submitted}
        serverErrors={stepServerErrors}
      />
      {errors.steps && !values.steps.some((s) => s.action.trim()) && (
        <p role="alert" className="text-xs text-[var(--destructive)]">
          {errors.steps}
        </p>
      )}
      {serverErrors.steps && values.steps.some((s) => s.action.trim()) && (
        <p role="alert" className="text-xs text-[var(--destructive)]">
          {serverErrors.steps}
        </p>
      )}
    </div>
  )
}

export function ExpectedField({ ctx }: { ctx: DefectFormCtx }) {
  const { blur, errors, set, values } = ctx
  return (
    <MarkdownEditor
      id="df-expected"
      label="Expected Result"
      required
      value={values.expected_result}
      onChange={(v) => set('expected_result', v)}
      onBlur={() => blur('expected_result')}
      error={errors.expected_result}
      helper="What should have happened."
      rows={3}
      maxLength={10000}
    />
  )
}

export function ActualField({ ctx }: { ctx: DefectFormCtx }) {
  const { blur, errors, set, values } = ctx
  return (
    <MarkdownEditor
      id="df-actual"
      label="Actual Result"
      required
      value={values.actual_result}
      onChange={(v) => set('actual_result', v)}
      onBlur={() => blur('actual_result')}
      error={errors.actual_result}
      helper="What happened instead. You can correct this after saving."
      rows={3}
      maxLength={10000}
    />
  )
}

export function Section2({ ctx }: { ctx: DefectFormCtx }) {
  const { sectionProps } = ctx
  return (
    <>
    {/* 2 Reproduction Details */}
    <FormSection {...sectionProps(2)}>
      <PreconditionsField ctx={ctx} />
      <StepsField ctx={ctx} />
      <ExpectedField ctx={ctx} />
      <ActualField ctx={ctx} />
    </FormSection>
    </>
  )
}
