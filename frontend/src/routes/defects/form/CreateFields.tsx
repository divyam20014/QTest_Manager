import { FormSection } from '@/components/FormSection'

import { DescriptionField, ModuleField, ProjectField, TaskField, TitleField } from './Section1'
import { ActualField, ExpectedField, PreconditionsField, StepsField } from './Section2'
import { BuildField, EnvironmentField, EvidenceField } from './Section3'
import { PriorityField, SeverityField, StatusField } from './Section4'
import { AssigneeField, FixVersionField, RootCauseField, RootCauseNotesField } from './Section5'
import { LabelsField, LinkedCasesField } from './Section6'
import { type DefectFormCtx } from './useDefectForm'

/**
 * The New Defect form (ADR-240): what a defect cannot be saved without, plus evidence, in one short
 * list. Everything optional is behind "More details". Editing keeps the six sections.
 */
export function CreateFields({ ctx }: { ctx: DefectFormCtx }) {
  const { sectionProps, values } = ctx
  return (
    <>
      <div
        ref={sectionProps(1).sectionRef}
        className="flex flex-col gap-4"
      >
        <ProjectField ctx={ctx} />
        <TitleField ctx={ctx} />
        <DescriptionField ctx={ctx} />
        <StepsField ctx={ctx} />
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <ExpectedField ctx={ctx} />
          <ActualField ctx={ctx} />
        </div>
        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          <EnvironmentField ctx={ctx} />
          <SeverityField ctx={ctx} />
          <PriorityField ctx={ctx} />
        </div>
        <EvidenceField ctx={ctx} />
      </div>
      <FormSection {...sectionProps(2)}>
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <AssigneeField ctx={ctx} />
          {/* A new defect is New; only one with an assignee has a choice. */}
          {values.assigned_to && <StatusField ctx={ctx} />}
          <ModuleField ctx={ctx} />
          <TaskField ctx={ctx} />
          <BuildField ctx={ctx} />
          <FixVersionField ctx={ctx} />
        </div>
        <PreconditionsField ctx={ctx} />
        <LinkedCasesField ctx={ctx} />
        <LabelsField ctx={ctx} />
        <RootCauseField ctx={ctx} />
        <RootCauseNotesField ctx={ctx} />
      </FormSection>
    </>
  )
}
