import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { hasPermission } from '@/api/auth'
import { ApiError, downloadFile } from '@/api/client'
import type { ImportMode } from '@/api/importExport'
import {
  commitRepoImport,
  fetchRepoPreviewRows,
  getRepoImportJob,
  previewRepoImport,
  repoImportReportPath,
  repoPreviewIssuesPath,
  repoTemplatePath,
  MAP_EXTRA,
  MAP_SKIP,
  type MappingEntry,
  type RepoCommitSummary,
  type RepoImportPreview,
} from '@/api/repositoryIo'
import { AlertCircle, CheckCircle2, Download } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { CsvDropZone } from '@/components/ui/csv-drop-zone'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { useAuth } from '@/lib/auth'
import { useToast } from '@/lib/toast'

type Step = 'file' | 'preview' | 'result'
const ACCEPT = '.csv,.xlsx'
const MAX_MB = 10
const PAGE = 50

/** What the select of a column shows: the user's choice, else what the server decided. */
function columnChoice(m: MappingEntry, chosen: string | undefined): string {
  if (chosen !== undefined) return chosen
  if (m.field) return m.field
  return m.treatment === 'skipped' ? MAP_SKIP : MAP_EXTRA
}

/** Upload, check and import repository test cases. Any file is accepted: no column is required,
 * every sheet of a workbook is read, and columns are matched by name. Nothing is written until
 * the last step; the preview shows what each row would do, lets a column be matched by hand, and
 * says which rows would update an existing test case or look like a duplicate. */
export function RepositoryImportWizard({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const { show } = useToast()
  const canEdit = hasPermission(user, 'repository.edit')
  const [step, setStep] = useState<Step>('file')
  const [file, setFile] = useState<File | null>(null)
  const [fileProblem, setFileProblem] = useState<string | null>(null)
  const [preview, setPreview] = useState<RepoImportPreview | null>(null)
  const [columnMap, setColumnMap] = useState<Record<string, string>>({})
  const [issuesOnly, setIssuesOnly] = useState(true)
  const [shown, setShown] = useState(PAGE)
  const [mode, setMode] = useState<ImportMode>('all_or_nothing')
  const [updateExisting, setUpdateExisting] = useState(false)
  const [skipDuplicates, setSkipDuplicates] = useState(false)
  const [jobId, setJobId] = useState<string | null>(null)
  const [summary, setSummary] = useState<Omit<RepoCommitSummary, 'async'> | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)

  useEffect(() => headingRef.current?.focus(), [step])

  const reset = () => {
    setStep('file')
    setFile(null)
    setFileProblem(null)
    setPreview(null)
    setColumnMap({})
    setIssuesOnly(true)
    setShown(PAGE)
    setMode('all_or_nothing')
    setUpdateExisting(false)
    setSkipDuplicates(false)
    setJobId(null)
    setSummary(null)
  }
  const close = () => {
    reset()
    onClose()
  }
  const refresh = () => {
    for (const key of ['repo-cases', 'repo-hierarchy', 'repo-import-history']) {
      void queryClient.invalidateQueries({ queryKey: [key] })
    }
  }

  const previewMutation = useMutation({
    mutationFn: (map: Record<string, string>) =>
      previewRepoImport(
        file as File,
        Object.fromEntries(Object.entries(map).filter(([, field]) => field !== '')),
      ),
    onSuccess: (data) => {
      setPreview(data)
      setShown(PAGE)
      setIssuesOnly(true)
      setMode(data.totals.errors > 0 ? 'skip_invalid' : 'all_or_nothing')
      setStep('preview')
    },
  })
  const commitMutation = useMutation({
    mutationFn: () =>
      commitRepoImport({
        token: (preview as RepoImportPreview).token,
        mode,
        update_existing: updateExisting,
        skip_duplicates: skipDuplicates,
      }),
    onSuccess: (result) => {
      refresh()
      if (result.async) {
        setJobId(result.job_id)
      } else {
        setSummary(result)
      }
      setStep('result')
    },
  })

  // A large import runs in the background; follow it.
  const job = useQuery({
    queryKey: ['repo-import-job', jobId],
    queryFn: () => getRepoImportJob(jobId as string),
    enabled: jobId !== null && !summary,
    refetchInterval: (query) => {
      const status = query.state.data?.status
      return status === 'succeeded' || status === 'failed' ? false : 2000
    },
  })
  useEffect(() => {
    if (job.data?.status === 'succeeded' && job.data.result) {
      setSummary(job.data.result)
      refresh()
      show('success', 'The import finished')
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.data?.status])

  const rowsQuery = useQuery({
    queryKey: ['repo-import-rows', preview?.token, issuesOnly, shown],
    queryFn: () =>
      fetchRepoPreviewRows((preview as RepoImportPreview).token, {
        status: issuesOnly ? 'issues' : 'all',
        offset: 0,
        limit: shown,
      }),
    enabled: step === 'preview' && preview !== null,
  })

  function pick(f: File | null) {
    setFileProblem(null)
    setFile(null)
    if (!f) return
    const name = f.name.toLowerCase()
    if (!name.endsWith('.csv') && !name.endsWith('.xlsx')) {
      setFileProblem(`"${f.name}" is not supported. Choose an Excel (.xlsx) or CSV (.csv) file.`)
      return
    }
    if (f.size === 0) {
      setFileProblem('The file is empty. Choose a file that has a header row and at least one test case.')
      return
    }
    if (f.size > MAX_MB * 1024 * 1024) {
      setFileProblem(`The file is too large (${(f.size / 1024 / 1024).toFixed(1)} MB). The limit is ${MAX_MB} MB.`)
      return
    }
    setFile(f)
  }

  async function download(path: string, name: string) {
    setBusy(path)
    try {
      await downloadFile(path, name)
    } catch (err) {
      show('error', err instanceof ApiError ? err.message : 'Download failed')
    } finally {
      setBusy(null)
    }
  }

  const error =
    previewMutation.error instanceof ApiError
      ? previewMutation.error
      : commitMutation.error instanceof ApiError
        ? commitMutation.error
        : null
  const t = preview?.totals
  const nothingToImport = !!t && t.importable === 0
  const missingColumns = preview?.missing_columns ?? []
  const addedToDescription = preview ? preview.mapping.filter((m) => m.treatment === 'extra').length : 0
  const needsMapping =
    missingColumns.length > 0 ||
    (!!preview && preview.mapping.some((m) => m.field === null && m.treatment !== 'skipped'))
  const sheets = preview?.sheets ?? []
  const multiSheet = sheets.filter((s) => s.status === 'used').length > 1

  return (
    <Dialog open={open} onClose={close} title="Import repository test cases" className="max-w-4xl">
      <div className="flex flex-col gap-4 overflow-y-auto text-sm">
        <h3 ref={headingRef} tabIndex={-1} className="text-base font-semibold outline-none">
          {step === 'file' ? '1. Choose a file' : step === 'preview' ? '2. Check the file' : '3. Result'}
        </h3>

        {step === 'file' && (
          <div className="flex flex-col gap-4">
            <p className="text-[var(--muted-foreground)]">
              Upload the template, a test case file exported from a project or from the repository, or
              any spreadsheet you already have. Nothing is imported yet: the next step shows what each
              row would do.
            </p>

            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--border)] bg-[var(--muted)]/40 px-3 py-2.5">
              <div className="flex items-center gap-2">
                <Download className="size-4 text-[var(--muted-foreground)]" aria-hidden="true" />
                <span>Don&apos;t have a file yet?</span>
              </div>
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="max-md:min-h-11"
                  disabled={busy !== null}
                  onClick={() => download(repoTemplatePath('xlsx'), 'repository-import-template.xlsx')}
                >
                  Excel template
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="max-md:min-h-11"
                  disabled={busy !== null}
                  onClick={() => download(repoTemplatePath('csv'), 'repository-import-template.csv')}
                >
                  CSV template
                </Button>
              </div>
            </div>

            <div className="flex flex-col gap-1.5">
              <Label>
                Test case file <span className="text-[var(--destructive)]" aria-hidden="true">*</span>
              </Label>
              <div
                className={
                  fileProblem || error ? 'rounded-lg ring-2 ring-[var(--destructive)] ring-offset-2 ring-offset-[var(--background)]' : undefined
                }
              >
                <CsvDropZone
                  file={file}
                  onSelect={pick}
                  disabled={previewMutation.isPending}
                  accept={ACCEPT}
                  fileLabel="an Excel or CSV file"
                  inputLabel="Test case file (Excel or CSV)"
                  helpText={`.xlsx or .csv, up to ${MAX_MB} MB`}
                />
              </div>
              {fileProblem && (
                <p role="alert" className="flex items-start gap-1.5 text-xs text-[var(--destructive)]">
                  <AlertCircle className="mt-px size-3.5 shrink-0" aria-hidden="true" />
                  {fileProblem}
                </p>
              )}
              {!fileProblem && !file && (
                <p className="text-xs text-[var(--muted-foreground)]">Choose a file to continue.</p>
              )}
              {file && !fileProblem && !error && (
                <p className="flex items-center gap-1.5 text-xs text-[var(--status-positive,var(--brand))]">
                  <CheckCircle2 className="size-3.5 shrink-0" aria-hidden="true" />
                  File is ready. Select &quot;Check the file&quot; to continue.
                </p>
              )}
              {error && (
                <p role="alert" className="flex items-start gap-1.5 text-xs text-[var(--destructive)]">
                  <AlertCircle className="mt-px size-3.5 shrink-0" aria-hidden="true" />
                  {error.message}
                </p>
              )}
            </div>

            <div className="rounded-lg border border-[var(--border)] p-3 text-xs">
              <p className="mb-1 font-semibold">How the file is read</p>
              <ul className="list-disc space-y-0.5 pl-5 text-[var(--muted-foreground)]">
                <li>
                  <strong className="text-[var(--foreground)]">Eight columns are required:</strong> Test Case ID, Domain,
                  Product, Module, Scenario Description, Description, Test Steps and Expected Result. All other columns
                  are optional. Columns can be in any order, and the header does not have to be on the first row.
                </li>
                <li>
                  Columns are matched by name, including usual alternatives and small typos. A column that matches
                  no field is added to the description, so nothing is lost.
                </li>
                <li>
                  An Excel workbook may have several sheets: each sheet with the required columns is read. A sheet
                  without a Module column puts its test cases under a module named after the sheet. Merged cells are
                  filled down, and a test case may run over several rows (one step per row) under the same Test Case ID.
                </li>
                <li>
                  Missing optional details get a default (priority Medium, a title taken from the description) and
                  are listed in the check so you can finish them later.
                </li>
              </ul>
            </div>
          </div>
        )}

        {step === 'preview' && preview && t && (
          <div className="flex flex-col gap-4">
            <div className="flex flex-wrap items-center gap-2">
              <Badge>{preview.filename}</Badge>
              <Badge tone="neutral">{t.rows} rows</Badge>
              <Badge tone="positive">{t.importable} can be imported</Badge>
              {t.warnings > 0 && <Badge tone="warning">{t.warnings} with warnings</Badge>}
              {t.errors > 0 && <Badge tone="critical">{t.errors} with errors</Badge>}
              {preview.update_candidates > 0 && <Badge tone="info">{preview.update_candidates} already exist</Badge>}
              {preview.duplicates > 0 && <Badge tone="warning">{preview.duplicates} look like duplicates</Badge>}
            </div>

            {missingColumns.length > 0 && (
              <p role="alert" className="flex items-start gap-1.5 text-xs text-[var(--destructive)]">
                <AlertCircle className="mt-px size-3.5 shrink-0" aria-hidden="true" />
                <span>
                  The file lacks the required column{missingColumns.length === 1 ? '' : 's'}:{' '}
                  <strong>{missingColumns.join(', ')}</strong>. Add {missingColumns.length === 1 ? 'it' : 'them'} to the
                  file, or match a column of the file to {missingColumns.length === 1 ? 'it' : 'each'} below, then
                  choose Apply column mapping. It cannot be imported until then.
                </span>
              </p>
            )}

            {preview.file_warnings.map((w) => (
              <p key={w} className="text-xs text-[var(--muted-foreground)]">
                {w}
              </p>
            ))}
            {preview.positions_to_create.length > 0 && (
              <details>
                <summary className="cursor-pointer text-xs font-medium">
                  {preview.positions_to_create.length} domain, product or module
                  {preview.positions_to_create.length === 1 ? '' : 's'} will be created
                </summary>
                <ul className="mt-1 list-disc pl-5 text-xs text-[var(--muted-foreground)]">
                  {preview.positions_to_create.map((p) => (
                    <li key={p}>{p}</li>
                  ))}
                </ul>
              </details>
            )}

            {sheets.length > 1 && (
              <details>
                <summary className="cursor-pointer text-xs font-medium">
                  Sheets: {sheets.filter((s) => s.status === 'used').length} read
                  {sheets.some((s) => s.status === 'skipped')
                    ? `, ${sheets.filter((s) => s.status === 'skipped').length} not read`
                    : ''}
                </summary>
                <ul className="mt-1 list-disc pl-5 text-xs text-[var(--muted-foreground)]">
                  {sheets.map((s) => (
                    <li key={s.name}>
                      <span className="font-medium text-[var(--foreground)]">{s.name}</span>:{' '}
                      {s.status === 'used'
                        ? `${s.rows} test case row${s.rows === 1 ? '' : 's'} (header on row ${s.header_row})`
                        : `not read, ${s.reason}`}
                    </li>
                  ))}
                </ul>
              </details>
            )}

            <details open={needsMapping}>
              <summary className="cursor-pointer text-xs font-medium">
                Columns
                {addedToDescription > 0
                  ? `: ${addedToDescription} matched no field and ${addedToDescription === 1 ? 'is' : 'are'} added to the description`
                  : ''}
              </summary>
              <div className="mt-2 flex flex-col gap-2">
                {preview.mapping.map((m) => {
                  const chosen = columnChoice(m, columnMap[m.header])
                  return (
                    <div key={m.header} className="grid items-center gap-2 md:grid-cols-[1fr_1fr]">
                      <span className="break-words">
                        {m.header}
                        {m.match === 'similar' && columnMap[m.header] === undefined && (
                          <Badge tone="warning" className="ml-2">
                            similar name
                          </Badge>
                        )}
                        {multiSheet && m.sheets && m.sheets.length > 0 && (
                          <span className="block text-[11px] text-[var(--muted-foreground)]">
                            in {m.sheets.join(', ')}
                          </span>
                        )}
                      </span>
                      <Select
                        aria-label={`Field for column ${m.header}`}
                        value={chosen}
                        onChange={(e) => setColumnMap({ ...columnMap, [m.header]: e.target.value })}
                      >
                        <option value={MAP_EXTRA}>Add to the description</option>
                        <option value={MAP_SKIP}>Do not import</option>
                        {preview.available_fields.map((f) => (
                          <option key={f.key} value={f.key}>
                            {f.label}
                          </option>
                        ))}
                      </Select>
                    </div>
                  )
                })}
                {preview.ignored_columns.length > 0 && (
                  <p className="text-xs text-[var(--muted-foreground)]">
                    Not read on import (filled in by the application): {preview.ignored_columns.join(', ')}.
                  </p>
                )}
                <div>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="max-md:min-h-11"
                    disabled={previewMutation.isPending || Object.keys(columnMap).length === 0}
                    onClick={() => previewMutation.mutate(columnMap)}
                  >
                    {previewMutation.isPending ? 'Checking…' : 'Apply column mapping'}
                  </Button>
                </div>
              </div>
            </details>

            <div className="flex flex-wrap items-center justify-between gap-2">
              <label className="flex min-h-11 items-center gap-2 md:min-h-0">
                <input
                  type="checkbox"
                  className="size-4 accent-[var(--brand)]"
                  checked={issuesOnly}
                  onChange={(e) => setIssuesOnly(e.target.checked)}
                />
                Show only rows with warnings or errors
              </label>
              {(t.errors > 0 || t.warnings > 0) && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="max-md:min-h-11"
                  disabled={busy !== null}
                  onClick={() => download(repoPreviewIssuesPath(preview.token), 'import-preview-issues.csv')}
                >
                  Download issues (CSV)
                </Button>
              )}
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs" aria-label="Rows of the file">
                <thead>
                  <tr className="border-b border-[var(--border)]">
                    <th className="px-2 py-1">Row</th>
                    {preview.preview_columns.map((c) => (
                      <th key={c.key} className="px-2 py-1">
                        {c.label}
                      </th>
                    ))}
                    <th className="px-2 py-1">Result</th>
                  </tr>
                </thead>
                <tbody>
                  {(rowsQuery.data?.rows ?? preview.rows).map((r) => (
                    <tr key={`${r.sheet ?? ''}-${r.row_number}`} className="border-b border-[var(--border)] align-top">
                      <td className="px-2 py-1">
                        {r.row_number}
                        {r.sheet && <span className="block text-[11px] text-[var(--muted-foreground)]">{r.sheet}</span>}
                      </td>
                      {preview.preview_columns.map((c) => (
                        <td key={c.key} className="px-2 py-1">
                          {r.data[c.key]}
                        </td>
                      ))}
                      <td className="px-2 py-1">
                        <Badge tone={r.status === 'error' ? 'critical' : r.status === 'warning' ? 'warning' : 'positive'}>
                          {r.status}
                        </Badge>
                        {[...r.errors, ...r.warnings].map((i, n) => (
                          <p
                            key={n}
                            className={r.errors.includes(i) ? 'text-[var(--status-serious)]' : 'text-[var(--muted-foreground)]'}
                          >
                            {i.column ? `${i.column}: ` : ''}
                            {i.message}
                          </p>
                        ))}
                      </td>
                    </tr>
                  ))}
                  {(rowsQuery.data?.rows.length ?? 1) === 0 && (
                    <tr>
                      <td colSpan={preview.preview_columns.length + 2} className="px-2 py-3 text-center text-[var(--muted-foreground)]">
                        No rows with warnings or errors.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            {(rowsQuery.data?.total ?? 0) > shown && (
              <Button variant="outline" size="sm" className="self-start max-md:min-h-11" onClick={() => setShown(shown + PAGE)}>
                Show more
              </Button>
            )}

            <fieldset className="flex flex-col gap-2 rounded-md border border-[var(--border)] p-3">
              <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
                How to import
              </legend>
              <label className="flex min-h-11 items-start gap-2 md:min-h-0">
                <input
                  type="radio"
                  name="repo-import-mode"
                  className="mt-1 size-4 accent-[var(--brand)]"
                  checked={mode === 'all_or_nothing'}
                  disabled={t.errors > 0}
                  onChange={() => setMode('all_or_nothing')}
                />
                <span>
                  Import everything or nothing
                  {t.errors > 0 && <span className="block text-xs text-[var(--muted-foreground)]">Not possible: some rows have errors.</span>}
                </span>
              </label>
              <label className="flex min-h-11 items-start gap-2 md:min-h-0">
                <input
                  type="radio"
                  name="repo-import-mode"
                  className="mt-1 size-4 accent-[var(--brand)]"
                  checked={mode === 'skip_invalid'}
                  onChange={() => setMode('skip_invalid')}
                />
                <span>
                  Import the valid rows and report the rest
                </span>
              </label>
              <label className="flex min-h-11 items-start gap-2 md:min-h-0">
                <input
                  type="checkbox"
                  className="mt-1 size-4 accent-[var(--brand)]"
                  checked={updateExisting}
                  disabled={preview.update_candidates === 0 || !canEdit}
                  onChange={(e) => setUpdateExisting(e.target.checked)}
                />
                <span>
                  Update the {preview.update_candidates} test case{preview.update_candidates === 1 ? '' : 's'} that already exist
                  <span className="block text-xs text-[var(--muted-foreground)]">
                    Filled cells replace the current values; empty cells change nothing. An approved test case gets a
                    new version and goes back to draft. Without this they are skipped.
                    {!canEdit && ' You need permission to edit test cases.'}
                  </span>
                </span>
              </label>
              <label className="flex min-h-11 items-start gap-2 md:min-h-0">
                <input
                  type="checkbox"
                  className="mt-1 size-4 accent-[var(--brand)]"
                  checked={skipDuplicates}
                  disabled={preview.duplicates === 0}
                  onChange={(e) => setSkipDuplicates(e.target.checked)}
                />
                <span>
                  Skip the {preview.duplicates} row{preview.duplicates === 1 ? '' : 's'} that look like duplicates
                  <span className="block text-xs text-[var(--muted-foreground)]">
                    Same title and location as another test case or row. Otherwise they are created too.
                  </span>
                </span>
              </label>
              {preview.async_commit && (
                <p className="text-xs text-[var(--muted-foreground)]">
                  This is a large import. It runs in the background and you can follow it here.
                </p>
              )}
            </fieldset>
          </div>
        )}

        {step === 'result' && !summary && (
          <p aria-live="polite" className="py-4 text-center text-[var(--muted-foreground)]">
            {job.data?.status === 'failed'
              ? `The import failed: ${job.data.error ?? 'unknown error'}`
              : 'Importing in the background…'}
          </p>
        )}
        {step === 'result' && summary && (
          <div className="flex flex-col gap-3" aria-live="polite">
            <p className="text-base font-medium">
              {summary.created} created, {summary.updated} updated
              {summary.skipped ? `, ${summary.skipped} skipped` : ''}
              {summary.failed ? `, ${summary.failed} failed` : ''}.
            </p>
            {summary.positions_created > 0 && (
              <p className="text-xs text-[var(--muted-foreground)]">
                {summary.positions_created} domain, product or module created.
              </p>
            )}
            {summary.errors.length > 0 && (
              <>
                <ul className="max-h-48 overflow-y-auto text-xs">
                  {summary.errors.slice(0, 50).map((e, i) => (
                    <li key={i}>
                      Row {e.row_number}
                      {e.sheet ? ` (${e.sheet})` : ''}: {e.message}
                    </li>
                  ))}
                </ul>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="self-start max-md:min-h-11"
                  disabled={busy !== null}
                  onClick={() => download(repoImportReportPath(summary.history_id), 'import-errors.csv')}
                >
                  Download the error report (CSV)
                </Button>
              </>
            )}
          </div>
        )}

        {error && step !== 'file' && (
          <p role="alert" className="text-xs text-[var(--destructive)]">
            {error.message}
          </p>
        )}
      </div>

      <DialogFooter>
        {step === 'result' ? (
          <Button size="sm" onClick={close}>
            Done
          </Button>
        ) : (
          <>
            <Button type="button" variant="outline" size="sm" onClick={close}>
              Cancel
            </Button>
            {step === 'preview' && (
              <Button type="button" variant="outline" size="sm" onClick={() => setStep('file')}>
                Back
              </Button>
            )}
            {step === 'file' ? (
              <Button
                size="sm"
                disabled={!file || !!fileProblem || previewMutation.isPending}
                onClick={() => previewMutation.mutate(columnMap)}
              >
                {previewMutation.isPending ? 'Checking…' : 'Check the file'}
              </Button>
            ) : (
              <Button
                size="sm"
                disabled={
                  commitMutation.isPending ||
                  nothingToImport ||
                  missingColumns.length > 0 ||
                  (mode === 'all_or_nothing' && (t?.errors ?? 0) > 0)
                }
                onClick={() => commitMutation.mutate()}
              >
                {commitMutation.isPending ? 'Importing…' : 'Import'}
              </Button>
            )}
          </>
        )}
      </DialogFooter>
    </Dialog>
  )
}
