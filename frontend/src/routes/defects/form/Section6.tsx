

import { FormSection } from '@/components/FormSection'

import { TagInput } from '@/components/ui/tag-input'

import { LABEL_MAX, MAX_LABELS } from '@/lib/defectForm'

import { TestCaseChips, TestCasePicker } from '../pickers'

import { type DefectFormCtx } from './useDefectForm'

export function LinkedCasesField({ ctx }: { ctx: DefectFormCtx }) {
  const { errors, linkedItems, projectId, set, setCaseInfo, values } = ctx
  return (
    <div className="flex flex-col gap-2">
      <TestCasePicker
        id="df-link-case"
        projectId={projectId}
        excludeIds={values.test_case_ids}
        label="Linked Test Cases"
        onPick={(item) => {
          setCaseInfo((c) => ({ ...c, [item.id]: { id: item.id, display_id: item.primary, title: item.secondary } }))
          set('test_case_ids', [...values.test_case_ids, item.id])
        }}
      />
      <TestCaseChips items={linkedItems} onRemove={(id) => set('test_case_ids', values.test_case_ids.filter((t) => t !== id))} />
      {errors.test_case_ids && (
        <p role="alert" className="text-xs text-[var(--destructive)]">
          {errors.test_case_ids}
        </p>
      )}
    </div>
  )
}

export function LabelsField({ ctx }: { ctx: DefectFormCtx }) {
  const { errors, set, values } = ctx
  return (
    <TagInput
      id="df-labels"
      label="Labels / Tags"
      value={values.labels}
      onChange={(labels) => set('labels', labels)}
      limits={{ max: MAX_LABELS, maxLength: LABEL_MAX }}
      error={errors.labels}
      helper="Free text, for example regression or checkout. Labels are lower-cased."
    />
  )
}

export function Section6({ ctx }: { ctx: DefectFormCtx }) {
  const { sectionProps } = ctx
  return (
    <>
    {/* 6 Traceability */}
    <FormSection {...sectionProps(6)}>
      <LinkedCasesField ctx={ctx} />
      <LabelsField ctx={ctx} />
    </FormSection>
    </>
  )
}
