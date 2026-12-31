import { StaleWriteNotice } from '@/components/StaleWriteNotice'

import { useQuery } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'

import { Link, useParams } from 'react-router-dom'

import { hasPermission } from '@/api/auth'

import { getDefect, type Defect } from '@/api/defects'

import { NoAccess } from '@/components/NoAccess'

import { Button } from '@/components/ui/button'
import { EmptyState, ErrorState } from '@/components/ui/empty-state'
import { FormError } from '@/components/ui/form-field'

import { PageHeader } from '@/components/ui/PageHeader'
import { FormModal } from '@/components/ui/FormModal'

import { DetailSkeleton } from '@/components/ui/skeleton'

import { useAuth } from '@/lib/auth'

import { type DefectFormValues } from '@/lib/defectForm'

import { defectPath } from '@/lib/entityRoutes'

import { CreateFields } from './form/CreateFields'
import { Section1 } from './form/Section1'
import { Section2 } from './form/Section2'
import { Section3 } from './form/Section3'
import { Section4 } from './form/Section4'
import { Section5 } from './form/Section5'
import { Section6 } from './form/Section6'
import { useDefectForm } from './form/useDefectForm'

/** Values handed over by "Report defect" on a test case (router state). */
export interface DefectFormPrefill {
  prefill?: Partial<DefectFormValues>
  /** Display data of the prefilled linked test cases (chips). */
  caseInfo?: { id: string; display_id: string | null; title: string }[]
}

export function DefectCreatePage() {
  const { user } = useAuth()
  if (!hasPermission(user, 'defect.create')) return <NoAccess />
  return <DefectFormPage mode="create" />
}

export function DefectEditPage() {
  const { defectId } = useParams<{ defectId: string }>()
  const { user } = useAuth()
  const query = useQuery({
    queryKey: ['defects', 'detail', defectId],
    queryFn: () => getDefect(defectId!),
    enabled: !!defectId,
    // The form keeps the copy it opens with (ADR-136), so it must not open a cached one.
    refetchOnMount: 'always',
  })
  if (!hasPermission(user, 'defect.edit') && !hasPermission(user, 'defect.create')) return <NoAccess />
  if (query.isLoading || !query.isFetchedAfterMount) return <DetailSkeleton />
  if (query.isError) return <ErrorState message="Could not load this defect." error={query.error} onRetry={() => query.refetch()} />
  if (!query.data) return <EmptyState title="Defect not found" description="It may have been deleted, or you may not have access to it." />
  return <DefectFormPage mode="edit" defect={query.data} />
}

function DefectFormPage({ mode, defect }: { mode: 'create' | 'edit'; defect?: Defect }) {
  const ctx = useDefectForm({ mode, defect })
  const { backTo, expandActions, formError, guard, isCreate, navigate, pending, projectQuery, save, staleFields } = ctx

  const body = (
    <div className="flex flex-col gap-4 pb-4">
      {!isCreate && <PageHeader
        back={
          <Link
            to={backTo}
            className="inline-flex text-xs text-[var(--muted-foreground)] hover:underline max-md:min-h-11 max-md:items-center max-md:text-sm"
          >
            <ArrowLeft aria-hidden="true" className="mr-1 inline size-3.5" />{mode === 'edit' ? (defect?.title ?? 'Defect') : (projectQuery.data?.name ?? 'Defects')}
          </Link>
        }
        // The header only shows outside the create pop-up (`!isCreate`), so this is always edit mode.
        title="Edit Defect"
        description="Fields marked * are required. Status moves follow the workflow: only the allowed next statuses are offered."
        actions={expandActions}
      />}

      {mode === 'edit' && defect?.status === 'Closed' && (
        <p className="rounded-[var(--radius-control)] border border-[var(--status-warning)]/30 bg-[var(--status-warning-bg)] px-3 py-2 text-sm">
          This defect is Closed. Its fields are locked; reopen it first to change them.
        </p>
      )}

      <form
        className="flex flex-col gap-4"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          save()
        }}
      >
        {isCreate ? (
          <CreateFields ctx={ctx} />
        ) : (
          <>
            <Section1 ctx={ctx} />
            <Section2 ctx={ctx} />
            <Section3 ctx={ctx} />
            <Section4 ctx={ctx} />
            <Section5 ctx={ctx} />
            <Section6 ctx={ctx} />
          </>
        )}

        {staleFields && defect && (
          <StaleWriteNotice bothChanged={staleFields} savedUrl={defectPath(defect.project_id, defect.id)} />
        )}
        <FormError>{formError}</FormError>

        {/* Sticky action bar: stays on screen however long the form is (phones: above the home indicator). */}
        <div className={`sticky bottom-0 z-20 -mx-1 rounded-t-xl border-t border-[var(--border)] bg-[var(--background)]/95 px-4 py-3 backdrop-blur ${isCreate ? 'max-md:pb-[calc(0.75rem+env(safe-area-inset-bottom))]' : 'max-md:bottom-[calc(4.75rem+env(safe-area-inset-bottom))]'}`}>
          <div className="flex flex-wrap items-center justify-end gap-2 max-md:[&>button]:flex-1">
            <Button type="button" variant="ghost" disabled={pending} onClick={() => guard.leave(() => navigate(backTo))}>
              Cancel
            </Button>
            <Button type="submit" loading={pending}>
              {mode === 'create' ? 'Create defect' : 'Save changes'}
            </Button>
          </div>
        </div>
      </form>
      {guard.dialog}
    </div>
  )

  if (!isCreate) return body
  return (
    <FormModal
      title="New Defect"
      description="Fields marked * are required. A new defect starts as New (or Assigned when you choose an assignee)."
      onClose={() => guard.leave(() => navigate(backTo))}
    >
      {body}
    </FormModal>
  )
}

