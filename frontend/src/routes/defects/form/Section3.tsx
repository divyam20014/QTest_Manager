

import { AttachmentsPanel } from '@/components/AttachmentsCard'
import { FormSection } from '@/components/FormSection'

import { PendingAttachments } from '@/components/PendingAttachments'
import { PickOrType } from '@/components/PickOrType'

import { FormField } from '@/components/ui/form-field'

import { Label } from '@/components/ui/label'

import { type DefectFormCtx } from './useDefectForm'

export function EvidenceField({ ctx }: { ctx: DefectFormCtx }) {
  const { defect, files, mode, pending, setFiles } = ctx
  return (
    <>
      {mode === 'edit' && defect ? (
        <div className="flex flex-col gap-2">
          <Label>Attachments / Evidence</Label>
          <AttachmentsPanel ownerType="defect" ownerId={defect.id} />
        </div>
      ) : (
        <PendingAttachments files={files} onChange={setFiles} disabled={pending} />
      )}
    </>
  )
}

export function EnvironmentField({ ctx }: { ctx: DefectFormCtx }) {
  const { blur, environmentsQuery, errors, set, values } = ctx
  return (
    <FormField
      id="df-environment"
      label="Environment"
      required
      error={errors.environment}
      helper="Where it happened: QA, Staging, a browser and OS."
    >
      {(f) => (
        <PickOrType
          field={f}
          value={values.environment}
          onChange={(v) => set('environment', v)}
          onBlur={() => blur('environment')}
          choices={(environmentsQuery.data ?? []).map((e) => e.name)}
          typedLabel="Environment (typed)"
          placeholder="e.g. Staging, Chrome 130, Windows 11"
        />
      )}
    </FormField>
  )
}

export function BuildField({ ctx }: { ctx: DefectFormCtx }) {
  const { blur, buildsQuery, errors, set, values } = ctx
  return (
    <FormField id="df-build" label="Build / Version Found" error={errors.build_found}>
      {(f) => (
        <PickOrType
          field={f}
          value={values.build_found}
          onChange={(v) => set('build_found', v)}
          onBlur={() => blur('build_found')}
          choices={(buildsQuery.data ?? []).map((b) => b.name)}
          typedLabel="Build or version (typed)"
          placeholder="e.g. 2.4.1-rc2"
        />
      )}
    </FormField>
  )
}

export function Section3({ ctx }: { ctx: DefectFormCtx }) {
  const { sectionProps } = ctx
  return (
    <>
    {/* 3 Environment & Evidence */}
    <FormSection {...sectionProps(3)}>
      <EvidenceField ctx={ctx} />
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <EnvironmentField ctx={ctx} />
        <BuildField ctx={ctx} />
      </div>
    </FormSection>
    </>
  )
}
