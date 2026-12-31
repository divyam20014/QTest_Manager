
import { isStaleWrite, rebaseValues } from '@/lib/staleWrite'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'

import { hasPermission, isManagerOrAbove } from '@/api/auth'
import { uploadAttachment } from '@/api/attachments'
import { ApiError } from '@/api/client'
import { createDefect, getDefect, getDefectColumns, linkTestCase, unlinkTestCase, updateDefect, updateDefectStatus, type Defect } from '@/api/defects'
import { listFieldOptions } from '@/api/fieldCustomization'
import { listModules } from '@/api/modules'
import { getProject, listProjects } from '@/api/projects'
import { listEnvironments, listReleases, listBuilds } from '@/api/testAssets'
import { listUsers } from '@/api/users'

import { sectionsWithData, useFormSections } from '@/lib/formSections'

import { Button } from '@/components/ui/button'

import { useAuth } from '@/lib/auth'

import { CREATE_SECTION_OF, SECTION_OF, SECTION_TITLES, emptyFormValues, isDirty, linkDiff, mapServerFields, mapStepServerErrors, sectionsWithErrors, statusChange, toCreateRequest, toUpdateRequest, validateForm, valuesFromDefect, type DefectFormValues, type FormErrors, type FormFieldKey } from '@/lib/defectForm'
import { allowedNextStatuses, planTransition, resolutionRule } from '@/lib/defectWorkflow'

import { STEP_FIELD_SETS, validateSteps } from '@/lib/stepBuilder'
import { storeDefect } from '@/lib/storeDefect'
import { useToast } from '@/lib/toast'
import { useCanListUsers } from '@/lib/useCanListUsers'
import { type DefectFormPrefill } from '../DefectFormPage'
import { omit } from './helpers'
import { useUnsavedGuard } from '@/lib/useUnsavedGuard'

import { defectPath } from '@/lib/entityRoutes'

export const ALL_OPEN = { 1: true, 2: true, 3: true, 4: true, 5: true, 6: true }
/** Ownership & Tracking and Traceability: no required fields, so each user's open / closed choice is remembered. */
export const OPTIONAL_SECTIONS = [5, 6]
/** The create form's one optional section, "More details". */
const CREATE_OPTIONAL = [2]

/** All state, queries, derived values and handlers of the defect form; the sections render from it. */
export function useDefectForm({ mode, defect }: { mode: 'create' | 'edit'; defect?: Defect }) {
  const navigate = useNavigate()
  const location = useLocation()
  const [searchParams] = useSearchParams()
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const { user } = useAuth()
  const router = (location.state as DefectFormPrefill | null) ?? null

  const canAssign = hasPermission(user, 'defect.assign') || hasPermission(user, 'defect.close')
  const canChangeStatus =
    hasPermission(user, 'defect.change_status') || hasPermission(user, 'defect.create') || hasPermission(user, 'defect.close')
  const canClose = hasPermission(user, 'defect.close') || isManagerOrAbove(user)
  const canVerify = hasPermission(user, 'testcase.execute')
  const canListUsers = useCanListUsers()

  // The baseline is what "unchanged" means: the saved defect (refreshed after a partly applied save) or a blank form.
  const [baseline, setBaseline] = useState<DefectFormValues | null>(() => (defect ? valuesFromDefect(defect) : null))
  // ADR-136: the version of the copy in `baseline`.
  const [openedVersion, setOpenedVersion] = useState(defect?.row_version)
  const [staleFields, setStaleFields] = useState<string[] | null>(null)
  // Inside a project (/projects/:id/defects/new) the URL names it; the old /defects/new?projectId= still works.
  const routeProject = useParams<{ projectId: string }>().projectId
  const queryProject = routeProject ?? searchParams.get('projectId') ?? ''
  const [priorityDefault, setPriorityDefault] = useState('')
  const blank = useMemo(
    () => emptyFormValues({ project_id: queryProject, priority: priorityDefault, ...(router?.prefill ?? {}) }),
    [queryProject, priorityDefault, router?.prefill],
  )
  // Entries carried over from a test case ("Report defect") are the user's own, so they count as changes
  // against a truly blank form.
  // A project chosen for the user (the only one there is) is part of the blank form, not an entry.
  const [autoProject, setAutoProject] = useState('')
  const initial = baseline ?? emptyFormValues({ project_id: queryProject || autoProject, priority: priorityDefault })
  const [values, setValues] = useState<DefectFormValues>(() => baseline ?? blank)
  const [touched, setTouched] = useState<Partial<Record<FormFieldKey, true>>>({})
  const [serverErrors, setServerErrors] = useState<FormErrors>({})
  const [stepServerErrors, setStepServerErrors] = useState<ReturnType<typeof mapStepServerErrors>>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [submitted, setSubmitted] = useState(false)
  const [saved, setSaved] = useState(false)
  const [verifyConfirmed, setVerifyConfirmed] = useState(false)
  const [files, setFiles] = useState<File[]>([])
  const [caseInfo, setCaseInfo] = useState<Record<string, { id: string; display_id: string | null; title: string }>>(() => {
    const out: Record<string, { id: string; display_id: string | null; title: string }> = {}
    for (const t of defect?.linked_test_cases ?? []) out[t.id] = { id: t.id, display_id: t.display_id, title: t.title }
    for (const t of router?.caseInfo ?? []) out[t.id] = t
    return out
  })
  // Sections 1-4 hold the required fields. Ownership and Traceability start closed unless the defect already has something there.
  // Creating shows the required fields and one optional section, which opens when something in it was filled in
  // for the user (a linked test case). A new defect always has a status, so that does not count.
  const sectionOf = mode === 'edit' ? SECTION_OF : CREATE_SECTION_OF
  const { open, setOpen, toggle: toggleSection } = useFormSections(
    mode === 'edit' ? 'defect' : 'defect-new',
    mode === 'edit' ? { 1: true, 2: true, 3: true, 4: true, 5: false, 6: false } : { 1: true, 2: false },
    mode === 'edit' ? OPTIONAL_SECTIONS : CREATE_OPTIONAL,
    sectionsWithData(mode === 'edit' ? initial : { ...blank, status: '' }, sectionOf),
  )
  const sectionRefs = useRef<Record<number, HTMLElement | null>>({})
  const needsProject = mode === 'create'
  const opts = mode === 'edit' ? { initial } : { needsProject }

  const dirty = isDirty(values, initial) || (mode === 'create' && (files.length > 0 || values.project_id !== initial.project_id))
  const guard = useUnsavedGuard(dirty && !saved)

  const projectId = values.project_id
  const projectsQuery = useQuery({
    queryKey: ['projects', 'all-for-filter'],
    queryFn: () => listProjects({ page_size: 100, sort: 'name' }),
    enabled: mode === 'create',
  })
  const projectQuery = useQuery({ queryKey: ['projects', projectId], queryFn: () => getProject(projectId), enabled: !!projectId })
  const catalogQuery = useQuery({ queryKey: ['defects', 'columns'], queryFn: getDefectColumns, staleTime: 5 * 60_000 })
  const modulesQuery = useQuery({ queryKey: ['test-modules', projectId], queryFn: () => listModules(projectId), enabled: !!projectId })
  const severitiesQuery = useQuery({ queryKey: ['field-options', 'defect_severity'], queryFn: () => listFieldOptions('defect_severity') })
  const prioritiesQuery = useQuery({ queryKey: ['field-options', 'defect_priority'], queryFn: () => listFieldOptions('defect_priority') })
  const usersQuery = useQuery({ queryKey: ['users'], queryFn: listUsers, enabled: canListUsers && canAssign })
  const environmentsQuery = useQuery({ queryKey: ['environments'], queryFn: listEnvironments })
  const releasesQuery = useQuery({ queryKey: ['releases', projectId], queryFn: () => listReleases(projectId), enabled: !!projectId })
  const buildsQuery = useQuery({ queryKey: ['builds', projectId], queryFn: () => listBuilds(projectId), enabled: !!projectId })

  const priorityOptions = useMemo(() => prioritiesQuery.data ?? [], [prioritiesQuery.data])
  useEffect(() => {
    if (mode !== 'create' || priorityOptions.length === 0 || priorityDefault) return
    const preferred = priorityOptions.find((p) => p.code === 'Medium') ?? priorityOptions[Math.floor((priorityOptions.length - 1) / 2)]
    setPriorityDefault(preferred.code)
    setValues((v) => (v.priority ? v : { ...v, priority: preferred.code }))
  }, [mode, priorityOptions, priorityDefault])

  // A project with exactly one choice (or the one from the URL) needs no decision.
  const projectChoices = useMemo(() => projectsQuery.data?.items ?? [], [projectsQuery.data])
  useEffect(() => {
    if (mode !== 'create' || values.project_id || projectChoices.length !== 1) return
    setAutoProject(projectChoices[0].id)
    setValues((v) => ({ ...v, project_id: projectChoices[0].id }))
  }, [mode, values.project_id, projectChoices])

  const errors: FormErrors = useMemo(() => {
    const out: FormErrors = {}
    const keys = Object.keys(SECTION_OF) as FormFieldKey[]
    const all = validateForm(values, opts)
    for (const key of keys) {
      const message = serverErrors[key] ?? (submitted || touched[key] ? all[key] : undefined)
      if (message) out[key] = message
    }
    return out
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [values, touched, serverErrors, submitted, initial])

  function set<K extends keyof DefectFormValues>(key: K, value: DefectFormValues[K]) {
    setValues((v) => ({ ...v, [key]: value }))
    // Editing a field clears the server's message about it.
    if (serverErrors[key]) setServerErrors((s) => omit(s, key))
  }
  function blur(key: FormFieldKey) {
    setTouched((t) => (t[key] ? t : { ...t, [key]: true }))
  }

  function revealErrors(found: FormErrors) {
    const bad = sectionsWithErrors(found, sectionOf)
    if (bad.length) {
      setOpen((o) => ({ ...o, ...Object.fromEntries(bad.map((n) => [n, true])) }))
      requestAnimationFrame(() => {
        const section = sectionRefs.current[bad[0]]
        // The create form is one long section: go to the field itself, not to the top.
        const field = mode === 'create' ? section?.querySelector<HTMLElement>('[aria-invalid="true"]') : null
        if (field) {
          field.focus({ preventScroll: true })
          field.scrollIntoView({ block: 'center', behavior: 'smooth' })
        } else section?.scrollIntoView({ block: 'start', behavior: 'smooth' })
      })
    }
  }

  const saveMutation = useMutation({
    mutationFn: async (): Promise<Defect> => {
      if (mode === 'create') {
        const created = await createDefect(toCreateRequest(values))
        let failed = 0
        for (const file of files) {
          try {
            await uploadAttachment('defect', created.id, file)
          } catch {
            failed += 1
          }
        }
        if (failed > 0) {
          showToast('warning', `Defect saved, but ${failed} attachment${failed === 1 ? '' : 's'} could not be uploaded. Add ${failed === 1 ? 'it' : 'them'} on the defect page.`)
        }
        return created
      }
      let current = defect!
      // Each step of this save moves the version, so the next step expects what the last returned.
      let expected = openedVersion
      try {
        const patch = toUpdateRequest(values, initial)
        if (Object.keys(patch).length > 0) {
          current = await updateDefect(defect!.id, { ...patch, expected_version: expected })
          expected = current.row_version
        }
        const { add, remove } = linkDiff(values, initial)
        for (const id of remove) await unlinkTestCase(defect!.id, id)
        for (const id of add) await linkTestCase(defect!.id, id)
        const change = statusChange(values, initial)
        if (change) {
          current = await updateDefectStatus(defect!.id, {
            ...change,
            verification_confirmed: verifyConfirmed,
            expected_version: expected,
          })
        }
      } catch (err) {
        // Part of the save may have been applied, or someone else saved: move the unsaved entries
        // onto the server's copy, so what still differs stays highlighted, nothing is applied twice
        // and nobody else's change is undone.
        try {
          const latest = await getDefect(defect!.id)
          if (latest.row_version !== openedVersion) {
            const theirs = valuesFromDefect(latest)
            const rebased = rebaseValues(values, initial, theirs)
            setBaseline(theirs)
            setValues(rebased.values)
            setOpenedVersion(latest.row_version)
            if (isStaleWrite(err)) setStaleFields(rebased.bothChanged)
          }
          void queryClient.invalidateQueries({ queryKey: ['defects'] })
        } catch {
          // keep the old baseline
        }
        throw err
      }
      return current
    },
    onSuccess: (savedDefect) => {
      setSaved(true)
      storeDefect(queryClient, savedDefect)
      queryClient.invalidateQueries({ queryKey: ['defects'] })
      queryClient.invalidateQueries({ queryKey: ['test-cases'] })
      queryClient.invalidateQueries({ queryKey: ['dashboard'] })
      showToast('success', mode === 'create' ? `Defect ${savedDefect.display_id ?? ''} created` : 'Defect updated')
      navigate(defectPath(savedDefect.project_id, savedDefect.id))
    },
    onError: (err) => {
      // The notice above the buttons explains an out-of-date save.
      if (isStaleWrite(err)) {
        setSubmitted(false)
        return
      }
      // Data stays in the form; the API's per-field messages go onto the fields.
      if (err instanceof ApiError && err.fields) {
        const mapped = mapServerFields(err.fields)
        setServerErrors(mapped.errors)
        setStepServerErrors(mapStepServerErrors(err.fields))
        setFormError(mapped.other.length > 0 ? mapped.other.join('; ') : err.message)
        revealErrors(mapped.errors)
      } else if (err instanceof ApiError && err.status === 409) {
        // An invalid status move names the allowed next statuses.
        setServerErrors({ status: err.message })
        setFormError(err.message)
        revealErrors({ status: err.message })
      } else {
        setFormError(err instanceof ApiError ? err.message : 'Could not save the defect. Your entries are still here; try again.')
      }
    },
  })

  function save() {
    setFormError(null)
    setStaleFields(null)
    setServerErrors({})
    setStepServerErrors({})
    setSubmitted(true)
    const found = validateForm(values, opts)
    if (mode === 'edit' && planTransition(initial.status, values.status as Defect['status']).needsVerification && values.status !== initial.status && !verifyConfirmed) {
      found.status = 'Confirm that the defect was verified before closing it'
    }
    const count = Object.keys(found).length
    if (count > 0) {
      setServerErrors((s) => ({ ...s, ...(found.status ? { status: found.status } : {}) }))
      revealErrors(found)
      setFormError(`Fix ${count} field${count === 1 ? '' : 's'} marked below, then save again.`)
      return
    }
    if (mode === 'edit' && !dirty) {
      showToast('info', 'No changes to save')
      return
    }
    saveMutation.mutate()
  }

  const backTo = mode === 'edit' ? defectPath(defect!.project_id, defect!.id) : projectId ? `/defects?projectId=${projectId}` : '/defects'
  const pending = saveMutation.isPending
  const errorCountBySection = useMemo(() => {
    const counts: Record<number, number> = {}
    for (const key of Object.keys(errors) as FormFieldKey[]) {
      if (errors[key]) counts[sectionOf[key]] = (counts[sectionOf[key]] ?? 0) + 1
    }
    return counts
  }, [errors, sectionOf])
  const stepErrorsNow = (submitted || Object.keys(stepServerErrors).length > 0) && validateSteps(values.steps, STEP_FIELD_SETS.defect).some((e) => e.action)
  // Steps with a problem count as one field to fix when nothing else in their section is wrong.
  const errorCount = (n: number) => errorCountBySection[n] || (stepErrorsNow && n === sectionOf.steps ? 1 : 0)

  function sectionProps(n: number) {
    return {
      idPrefix: 'df',
      number: n,
      numbered: mode === 'edit',
      title: mode === 'edit' ? SECTION_TITLES[n] : 'More details',
      open: !!open[n],
      errorCount: errorCount(n),
      onToggle: () => toggleSection(n),
      sectionRef: (el: HTMLElement | null) => {
        sectionRefs.current[n] = el
      },
    }
  }

  // ---- classification ---------------------------------------------------------------------
  const currentStatus = mode === 'edit' ? initial.status : 'New'
  const statusChoices = useMemo(() => {
    if (mode === 'create') return ['New', ...(values.assigned_to ? ['Assigned'] : [])]
    const next = allowedNextStatuses(initial.status, catalogQuery.data)
    return [initial.status, ...next]
  }, [mode, initial.status, values.assigned_to, catalogQuery.data])
  const statusChanged = mode === 'edit' && values.status !== initial.status
  const statusRule = resolutionRule(values.status)
  const plan = statusChanged ? planTransition(initial.status, values.status as Defect['status']) : null
  const showResolution = statusRule.allowed.length > 0 && mode === 'edit' && (canChangeStatus || !statusChanged)
  const statusLocked = mode === 'edit' && !canChangeStatus

  const usersById = new Map((usersQuery.data ?? []).map((u) => [u.id, u.name]))
  const modules = modulesQuery.data ?? []
  const assigneeName = defect?.assigned_to_name ?? (values.assigned_to ? (usersById.get(values.assigned_to) ?? 'Selected user') : 'Unassigned')
  const linkedItems = values.test_case_ids.map((id) => caseInfo[id] ?? { id, display_id: null, title: 'Linked test case' })

  const isCreate = mode === 'create'
  const expandActions = (
    <div className="flex items-center gap-2 text-xs">
      <Button type="button" variant="ghost" size="sm" onClick={() => setOpen(ALL_OPEN)}>
        Expand all
      </Button>
      <Button type="button" variant="ghost" size="sm" onClick={() => setOpen({})}>
        Collapse all
      </Button>
    </div>
  )

  return {
    assigneeName,
    autoProject,
    backTo,
    baseline,
    blank,
    blur,
    buildsQuery,
    canAssign,
    canChangeStatus,
    canClose,
    canListUsers,
    canVerify,
    caseInfo,
    catalogQuery,
    currentStatus,
    defect,
    dirty,
    environmentsQuery,
    errors,
    expandActions,
    files,
    formError,
    guard,
    initial,
    isCreate,
    linkedItems,
    location,
    mode,
    modules,
    modulesQuery,
    navigate,
    needsProject,
    open,
    openedVersion,
    opts,
    pending,
    plan,
    prioritiesQuery,
    priorityDefault,
    priorityOptions,
    projectChoices,
    projectId,
    projectQuery,
    projectsQuery,
    queryClient,
    queryProject,
    releasesQuery,
    revealErrors,
    routeProject,
    router,
    save,
    saveMutation,
    saved,
    searchParams,
    sectionProps,
    sectionRefs,
    serverErrors,
    set,
    setAutoProject,
    setBaseline,
    setCaseInfo,
    setFiles,
    setFormError,
    setOpen,
    setOpenedVersion,
    setPriorityDefault,
    setSaved,
    setServerErrors,
    setStaleFields,
    setStepServerErrors,
    setSubmitted,
    setTouched,
    setValues,
    setVerifyConfirmed,
    severitiesQuery,
    showResolution,
    showToast,
    staleFields,
    statusChanged,
    statusChoices,
    statusLocked,
    statusRule,
    stepErrorsNow,
    stepServerErrors,
    submitted,
    toggleSection,
    touched,
    user,
    usersById,
    usersQuery,
    values,
    verifyConfirmed,
  }
}

export type DefectFormCtx = ReturnType<typeof useDefectForm>
