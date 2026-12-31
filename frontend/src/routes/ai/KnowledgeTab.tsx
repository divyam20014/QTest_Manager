import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, FileText, MessageCircleQuestion, Search, Sparkles, Upload } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { type FormEvent, useState } from 'react'

import {
  DOC_TYPE_LABEL,
  type DocType,
  type ExtractionStatus,
  type KnowledgeHit,
  type KnowledgeSource,
  type SourceStatus,
  deleteSource,
  downloadSource,
  getSource,
  listSources,
  searchKnowledge,
  sourceAction,
  uploadNewVersion,
  uploadSource,
} from '@/api/aiKnowledge'
import { type DomainAnswer, askDomainExpert, startBrdWorkflow } from '@/api/aiDrafts'
import type { WithWarnings } from '@/api/ai'
import { hasPermission } from '@/api/auth'
import { ApiError } from '@/api/client'
import { listProjects } from '@/api/projects'
import { AIProgressNote, AIWarnings } from '@/components/ai/AIProgressNote'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { EmptyState, ErrorState } from '@/components/ui/empty-state'
import { FormError, FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Pagination } from '@/components/ui/pagination'
import { Select } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { useAuth } from '@/lib/auth'
import { useToast } from '@/lib/toast'

// ADR-230: documents agents may cite. A document is uploaded as a draft, its text is extracted
// in the background, and someone other than the uploader approves it. Only approved, in-date
// documents are searched.

const STATUS_LABEL: Record<SourceStatus, string> = {
  draft: 'Draft',
  approved: 'Approved',
  superseded: 'Superseded',
  retired: 'Retired',
}
const STATUS_TONE: Record<SourceStatus, 'neutral' | 'positive' | 'warning' | 'info'> = {
  draft: 'info',
  approved: 'positive',
  superseded: 'neutral',
  retired: 'neutral',
}
const EXTRACTION_LABEL: Record<ExtractionStatus, string> = {
  pending: 'Waiting to read',
  processing: 'Reading',
  extracted: 'Text read',
  partial: 'Some pages unreadable',
  failed: 'Could not read',
}
const PAGE_SIZE = 25
const ACCEPT = '.pdf,.docx,.txt,.md'

function errorText(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback
}

function sizeText(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export function KnowledgeTab() {
  const { user } = useAuth()
  const canManage = hasPermission(user, 'ai.knowledge.manage')
  const [status, setStatus] = useState<SourceStatus | ''>('')
  const [docType, setDocType] = useState<DocType | ''>('')
  const [page, setPage] = useState(1)
  const [openId, setOpenId] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)

  const listQuery = useQuery({
    queryKey: ['ai-knowledge-sources', status, docType, page],
    queryFn: () => listSources({ status, doc_type: docType, page, page_size: PAGE_SIZE }),
    // Extraction runs in the background: refresh while any document is still being read.
    refetchInterval: (query) =>
      query.state.data?.items.some((s) => s.extraction_status === 'pending' || s.extraction_status === 'processing')
        ? 3000
        : false,
  })
  const items = listQuery.data?.items ?? []
  const filtered = !!status || !!docType

  return (
    <div className="flex flex-col gap-4">
      <KnowledgeSearch />
      {hasPermission(user, 'ai.agent.run') && <DomainQuestion />}
      <div className="flex flex-wrap items-end gap-2">
        <div className="w-44">
          <Select
            aria-label="Document status"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as SourceStatus | '')
              setPage(1)
            }}
          >
            <option value="">All statuses</option>
            {Object.entries(STATUS_LABEL).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Select>
        </div>
        <div className="w-52">
          <Select
            aria-label="Document type"
            value={docType}
            onChange={(e) => {
              setDocType(e.target.value as DocType | '')
              setPage(1)
            }}
          >
            <option value="">All types</option>
            {Object.entries(DOC_TYPE_LABEL).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Select>
        </div>
        {canManage && (
          <Button className="ml-auto" onClick={() => setUploading(true)}>
            <Upload aria-hidden="true" className="size-4" /> Add document
          </Button>
        )}
      </div>
      {listQuery.isError ? (
        <ErrorState error={listQuery.error} onRetry={() => listQuery.refetch()} />
      ) : listQuery.isLoading ? (
        <p className="text-sm text-[var(--muted-foreground)]">Loading documents…</p>
      ) : items.length === 0 ? (
        <EmptyState
          title={filtered ? 'No documents match' : 'No documents yet'}
          description={
            filtered
              ? 'Try another status or type.'
              : 'Add policy wordings, product notes, BRDs or regulations. Once approved, agents can quote them with page references.'
          }
          variant={filtered ? 'filtered' : 'empty'}
        />
      ) : (
        <div className="overflow-x-auto rounded-[var(--radius-card)] border border-[var(--border)]">
          <table className="w-full text-sm" data-testid="ai-knowledge-table">
            <thead className="bg-[var(--muted)] text-left text-xs text-[var(--muted-foreground)]">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">Document</th>
                <th scope="col" className="px-3 py-2 font-medium">Type</th>
                <th scope="col" className="px-3 py-2 font-medium">Status</th>
                <th scope="col" className="px-3 py-2 font-medium">Text</th>
                <th scope="col" className="px-3 py-2 font-medium">Scope</th>
              </tr>
            </thead>
            <tbody>
              {items.map((s) => (
                <tr key={s.id} className="border-t border-[var(--border)]">
                  <td className="px-3 py-2">
                    <button type="button" className="text-left text-[var(--link)] hover:underline" onClick={() => setOpenId(s.id)}>
                      {s.title}
                    </button>
                    <p className="text-xs text-[var(--muted-foreground)]">
                      {s.version_label ? `${s.version_label} · ` : ''}
                      {s.file_name}
                    </p>
                  </td>
                  <td className="px-3 py-2 text-xs">{DOC_TYPE_LABEL[s.doc_type]}</td>
                  <td className="px-3 py-2">
                    <Badge tone={STATUS_TONE[s.status]}>{STATUS_LABEL[s.status]}</Badge>
                  </td>
                  <td className="px-3 py-2 text-xs">
                    <ExtractionBadge source={s} />
                  </td>
                  <td className="px-3 py-2 text-xs">{s.project_name ?? 'Whole organization'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(listQuery.data?.total ?? 0) > PAGE_SIZE && (
        <Pagination
          page={page}
          totalPages={Math.ceil((listQuery.data?.total ?? 0) / PAGE_SIZE)}
          total={listQuery.data?.total ?? 0}
          noun="document"
          pageSize={PAGE_SIZE}
          onPageChange={setPage}
        />
      )}
      <UploadDialog open={uploading} onClose={() => setUploading(false)} />
      <SourceDialog sourceId={openId} onClose={() => setOpenId(null)} />
    </div>
  )
}

function ExtractionBadge({ source }: { source: KnowledgeSource }) {
  const tone =
    source.extraction_status === 'failed'
      ? 'critical'
      : source.extraction_status === 'partial'
        ? 'warning'
        : source.extraction_status === 'extracted'
          ? 'positive'
          : 'neutral'
  return <Badge tone={tone}>{EXTRACTION_LABEL[source.extraction_status]}</Badge>
}

// --- search -------------------------------------------------------------------------------

function KnowledgeSearch() {
  const [text, setText] = useState('')
  const [asked, setAsked] = useState('')
  const searchQuery = useQuery({
    queryKey: ['ai-knowledge-search', asked],
    queryFn: () => searchKnowledge(asked),
    enabled: asked.length > 0,
  })

  function submit(e: FormEvent) {
    e.preventDefault()
    setAsked(text.trim())
  }

  return (
    <section aria-labelledby="ai-knowledge-search-title" className="flex flex-col gap-2">
      <h3 id="ai-knowledge-search-title" className="text-sm font-semibold">
        Search approved documents
      </h3>
      <form className="flex max-w-2xl gap-2" onSubmit={submit} role="search">
        <div className="relative flex-1">
          <Search aria-hidden="true" className="pointer-events-none absolute left-2 top-2.5 size-4 text-[var(--muted-foreground)]" />
          <Input
            aria-label="Words or question to search for"
            placeholder="For example: depreciation on plastic parts"
            value={text}
            onChange={(e) => setText(e.target.value)}
            className="pl-8"
          />
        </div>
        <Button type="submit" variant="outline" disabled={!text.trim()}>
          Search
        </Button>
      </form>
      {asked && (
        <div aria-live="polite">
          {searchQuery.isError ? (
            <ErrorState error={searchQuery.error} onRetry={() => searchQuery.refetch()} />
          ) : searchQuery.isLoading ? (
            <p className="text-sm text-[var(--muted-foreground)]">Searching…</p>
          ) : (searchQuery.data ?? []).length === 0 ? (
            <p className="text-sm text-[var(--muted-foreground)]">No approved document mentions that.</p>
          ) : (
            <ol className="flex flex-col gap-2" data-testid="ai-knowledge-hits">
              {(searchQuery.data ?? []).map((hit) => (
                <SearchHit key={hit.citation.chunk_id} hit={hit} />
              ))}
            </ol>
          )}
        </div>
      )}
    </section>
  )
}

function citationText(c: KnowledgeHit['citation']): string {
  return [
    c.title + (c.version_label ? ` ${c.version_label}` : ''),
    c.page ? `page ${c.page}` : null,
    c.section,
  ]
    .filter(Boolean)
    .join(' · ')
}

function SearchHit({ hit }: { hit: KnowledgeHit }) {
  return (
    <li className="rounded-[var(--radius-control)] border border-[var(--border)] p-3 text-sm">
      <p className="mb-1 flex items-center gap-1 text-xs font-medium text-[var(--muted-foreground)]">
        <FileText aria-hidden="true" className="size-3.5" />
        {citationText(hit.citation)}
      </p>
      <p className="line-clamp-4 whitespace-pre-line">{hit.text}</p>
    </li>
  )
}

// --- upload -------------------------------------------------------------------------------

function UploadDialog({
  open,
  onClose,
  replacing,
}: {
  open: boolean
  onClose: () => void
  replacing?: KnowledgeSource
}) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [file, setFile] = useState<File | null>(null)
  const [title, setTitle] = useState('')
  const [docType, setDocType] = useState<DocType>('policy_wording')
  const [versionLabel, setVersionLabel] = useState('')
  const [effectiveFrom, setEffectiveFrom] = useState('')
  const [effectiveTo, setEffectiveTo] = useState('')
  const [projectId, setProjectId] = useState('')
  const projectsQuery = useQuery({
    queryKey: ['projects', 'ai-knowledge-picker'],
    queryFn: () => listProjects({ page_size: 100 }),
    enabled: open && !replacing,
  })

  const save = useMutation({
    mutationFn: () => {
      const upload = {
        file: file!,
        title: title.trim() || undefined,
        version_label: versionLabel.trim() || undefined,
        effective_from: effectiveFrom || undefined,
        effective_to: effectiveTo || undefined,
      }
      return replacing
        ? uploadNewVersion(replacing.id, upload)
        : uploadSource({ ...upload, doc_type: docType, project_id: projectId || undefined })
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['ai-knowledge-sources'] })
      if (replacing) void queryClient.invalidateQueries({ queryKey: ['ai-knowledge-source', replacing.id] })
      showToast('success', 'Document added. Its text is being read; it can be approved when that finishes.')
      close()
    },
  })

  function close() {
    setFile(null)
    setTitle('')
    setVersionLabel('')
    setEffectiveFrom('')
    setEffectiveTo('')
    setProjectId('')
    save.reset()
    onClose()
  }

  return (
    <Dialog
      open={open}
      onClose={close}
      title={replacing ? `New version of ${replacing.title}` : 'Add a document'}
      className="max-w-lg"
    >
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          if (file) save.mutate()
        }}
      >
        <FormField id="ai-doc-file" label="File" required helper="PDF, Word (.docx), text or Markdown, up to 15 MB. Scanned pages without text cannot be read.">
          {(field) => (
            <Input {...field} type="file" accept={ACCEPT} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          )}
        </FormField>
        <FormField id="ai-doc-title" label="Title" helper={replacing ? 'Leave empty to keep the current title.' : 'Leave empty to use the file name.'}>
          {(field) => <Input {...field} value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />}
        </FormField>
        {!replacing && (
          <FormField id="ai-doc-type" label="Type" required>
            {(field) => (
              <Select {...field} value={docType} onChange={(e) => setDocType(e.target.value as DocType)}>
                {Object.entries(DOC_TYPE_LABEL).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
        )}
        <FormField id="ai-doc-version" label="Version" helper="For example 2026 or v3.">
          {(field) => <Input {...field} value={versionLabel} maxLength={50} onChange={(e) => setVersionLabel(e.target.value)} />}
        </FormField>
        <div className="grid grid-cols-2 gap-2">
          <FormField id="ai-doc-from" label="In force from">
            {(field) => <Input {...field} type="date" value={effectiveFrom} onChange={(e) => setEffectiveFrom(e.target.value)} />}
          </FormField>
          <FormField id="ai-doc-to" label="In force until">
            {(field) => <Input {...field} type="date" value={effectiveTo} onChange={(e) => setEffectiveTo(e.target.value)} />}
          </FormField>
        </div>
        {!replacing && (
          <FormField id="ai-doc-project" label="Scope" helper="A project document is only searched for that project's members.">
            {(field) => (
              <Select {...field} value={projectId} onChange={(e) => setProjectId(e.target.value)}>
                <option value="">Whole organization</option>
                {(projectsQuery.data?.items ?? []).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
        )}
        <FormError>{save.isError ? errorText(save.error, 'The document could not be added') : null}</FormError>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={close}>
            Cancel
          </Button>
          <Button type="submit" disabled={!file || save.isPending}>
            {save.isPending ? 'Uploading…' : 'Add document'}
          </Button>
        </DialogFooter>
      </form>
    </Dialog>
  )
}

// --- detail -------------------------------------------------------------------------------

function SourceDialog({ sourceId, onClose }: { sourceId: string | null; onClose: () => void }) {
  const { user } = useAuth()
  const canManage = hasPermission(user, 'ai.knowledge.manage')
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [replacing, setReplacing] = useState(false)
  const [drafting, setDrafting] = useState(false)
  const canDraft = hasPermission(user, 'ai.agent.run') && hasPermission(user, 'requirement.manage')
  const detailQuery = useQuery({
    queryKey: ['ai-knowledge-source', sourceId],
    queryFn: () => getSource(sourceId!),
    enabled: !!sourceId,
    refetchInterval: (query) =>
      query.state.data && ['pending', 'processing'].includes(query.state.data.extraction_status) ? 3000 : false,
  })
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['ai-knowledge-sources'] })
    void queryClient.invalidateQueries({ queryKey: ['ai-knowledge-source', sourceId] })
  }
  const act = useMutation({
    mutationFn: (action: 'approve' | 'retire' | 'reextract') => sourceAction(sourceId!, action),
    onSuccess: (_data, action) => {
      refresh()
      showToast(
        'success',
        action === 'approve' ? 'Document approved' : action === 'retire' ? 'Document retired' : 'Reading the document again',
      )
    },
  })
  const remove = useMutation({
    mutationFn: () => deleteSource(sourceId!),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['ai-knowledge-sources'] })
      showToast('success', 'Draft deleted')
      onClose()
    },
  })
  const download = useMutation({ mutationFn: downloadSource })
  const source = detailQuery.data
  const busy = act.isPending || remove.isPending
  const error = act.error ?? remove.error ?? download.error

  return (
    <Dialog open={!!sourceId} onClose={onClose} title={source?.title ?? 'Document'} className="max-w-3xl">
      {detailQuery.isError ? (
        <ErrorState error={detailQuery.error} onRetry={() => detailQuery.refetch()} />
      ) : !source ? (
        <p className="text-sm text-[var(--muted-foreground)]">Loading…</p>
      ) : (
        <div className="flex flex-col gap-4 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={STATUS_TONE[source.status]}>{STATUS_LABEL[source.status]}</Badge>
            <ExtractionBadge source={source} />
            <span className="text-xs text-[var(--muted-foreground)]">
              {DOC_TYPE_LABEL[source.doc_type]}
              {source.version_label ? ` · ${source.version_label}` : ''} · {source.project_name ?? 'Whole organization'}
            </span>
          </div>
          <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-xs">
            <dt className="text-[var(--muted-foreground)]">File</dt>
            <dd>
              <button
                type="button"
                className="inline-flex items-center gap-1 text-[var(--link)] hover:underline"
                onClick={() => download.mutate(source)}
              >
                <Download aria-hidden="true" className="size-3.5" />
                {source.file_name}
              </button>{' '}
              ({sizeText(source.size_bytes)}
              {source.page_count ? `, ${source.page_count} pages` : ''})
            </dd>
            <dt className="text-[var(--muted-foreground)]">In force</dt>
            <dd>
              {source.effective_from || source.effective_to
                ? `${source.effective_from ?? 'any date'} to ${source.effective_to ?? 'no end date'}`
                : 'No dates set'}
            </dd>
            <dt className="text-[var(--muted-foreground)]">Added by</dt>
            <dd>{source.uploaded_by_name ?? '—'}</dd>
            {source.approved_by_name && (
              <>
                <dt className="text-[var(--muted-foreground)]">Approved by</dt>
                <dd>{source.approved_by_name}</dd>
              </>
            )}
          </dl>
          {source.extraction_status === 'failed' && (
            <p role="alert" className="rounded-[var(--radius-control)] bg-[var(--status-critical-bg)] p-2 text-xs text-[var(--status-critical)]">
              {source.extraction_error}
            </p>
          )}
          {source.unreadable_pages.length > 0 && (
            <p className="rounded-[var(--radius-control)] bg-[var(--status-warning-bg)] p-2 text-xs text-[var(--status-warning)]">
              No text could be read on {source.unreadable_pages.length === 1 ? 'page' : 'pages'}{' '}
              {source.unreadable_pages.join(', ')} (probably scanned). Agents will not see those pages.
            </p>
          )}
          {source.status === 'draft' && !source.can_approve && source.extraction_status !== 'failed' && (
            <p className="text-xs text-[var(--muted-foreground)]">
              Someone other than the person who added it approves a document before agents can use it.
            </p>
          )}
          <section aria-labelledby="ai-doc-chunks">
            <h4 id="ai-doc-chunks" className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
              Extracted text ({source.chunks_total} passages)
            </h4>
            {source.chunks.length === 0 ? (
              <p className="text-xs text-[var(--muted-foreground)]">
                {['pending', 'processing'].includes(source.extraction_status) ? 'Reading the document…' : 'No text.'}
              </p>
            ) : (
              <ol className="flex max-h-72 flex-col gap-2 overflow-y-auto" data-testid="ai-doc-chunks">
                {source.chunks.map((c) => (
                  <li key={c.id} className="rounded-[var(--radius-control)] border border-[var(--border)] p-2 text-xs">
                    <p className="mb-1 font-medium text-[var(--muted-foreground)]">
                      {[c.page ? `Page ${c.page}` : null, c.section].filter(Boolean).join(' · ') || `Passage ${c.seq}`}
                    </p>
                    <p className="whitespace-pre-line">{c.text}</p>
                  </li>
                ))}
              </ol>
            )}
          </section>
          <FormError>{error ? errorText(error, 'That did not work') : null}</FormError>
          <DialogFooter>
            {canDraft && source.doc_type === 'brd' && ['extracted', 'partial'].includes(source.extraction_status) && (
              <Button variant="outline" disabled={busy} onClick={() => setDrafting(true)}>
                <Sparkles aria-hidden="true" className="size-4" />
                Create drafts
              </Button>
            )}
            {canManage && source.status === 'draft' && (
              <Button variant="outline" disabled={busy} onClick={() => remove.mutate()}>
                Delete draft
              </Button>
            )}
            {canManage && source.status === 'draft' && ['extracted', 'partial', 'failed'].includes(source.extraction_status) && (
              <Button variant="outline" disabled={busy} onClick={() => act.mutate('reextract')}>
                Read again
              </Button>
            )}
            {canManage && source.status === 'approved' && !source.superseded_by_id && (
              <Button variant="outline" disabled={busy} onClick={() => setReplacing(true)}>
                Upload new version
              </Button>
            )}
            {canManage && source.status === 'approved' && (
              <Button variant="outline" disabled={busy} onClick={() => act.mutate('retire')}>
                Retire
              </Button>
            )}
            {source.can_approve && (
              <Button disabled={busy} onClick={() => act.mutate('approve')}>
                Approve
              </Button>
            )}
          </DialogFooter>
        </div>
      )}
      {source && <UploadDialog open={replacing} onClose={() => setReplacing(false)} replacing={source} />}
      {source && drafting && <CreateDraftsDialog source={source} onClose={() => setDrafting(false)} />}
    </Dialog>
  )
}

// --- ADR-231: BRD to drafts, and questions for the Motor Insurance Domain Expert -------------

function CreateDraftsDialog({ source, onClose }: { source: KnowledgeSource; onClose: () => void }) {
  const navigate = useNavigate()
  const { user } = useAuth()
  const { show: showToast } = useToast()
  const canCreateCases = hasPermission(user, 'testcase.create')
  const [projectId, setProjectId] = useState(source.project_id ?? '')
  const [withCases, setWithCases] = useState(canCreateCases)
  const [perRequirement, setPerRequirement] = useState(2)
  const projectsQuery = useQuery({
    queryKey: ['projects', 'ai-brd-picker'],
    queryFn: () => listProjects({ page_size: 100 }),
    enabled: !source.project_id,
  })
  const start = useMutation({
    mutationFn: () =>
      startBrdWorkflow({
        knowledge_source_id: source.id,
        project_id: source.project_id ? null : projectId,
        generate_test_cases: withCases,
        cases_per_requirement: perRequirement,
      }),
    onSuccess: () => {
      showToast('success', 'Started. The drafts appear under Activity > Reviews as the run goes.')
      onClose()
      navigate('/ai?tab=reviews')
    },
  })

  return (
    <Dialog open onClose={onClose} title="Create drafts from this BRD">
      <form
        className="flex flex-col gap-3 text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          start.mutate()
        }}
      >
        <p className="text-xs text-[var(--muted-foreground)]">
          The Test Architect reads the BRD and creates each requirement it finds as a draft, with the page it came
          from. The Motor Insurance Domain Expert checks each one against the approved insurance rules, and test cases
          are drafted for it. Nothing is approved: you keep or discard every draft under Activity &gt; Reviews. On this
          server it takes several minutes per page.
        </p>
        {source.project_id ? (
          <p className="text-xs">
            Drafts go into <span className="font-medium">{source.project_name}</span>.
          </p>
        ) : (
          <FormField label="Project for the drafts" id="ai-brd-project" required>
            {(field) => (
              <Select {...field} value={projectId} onChange={(e) => setProjectId(e.target.value)} required>
                <option value="">Choose a project</option>
                {(projectsQuery.data?.items ?? []).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
        )}
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={withCases}
            disabled={!canCreateCases}
            onChange={(e) => setWithCases(e.target.checked)}
          />
          Also draft test cases for each requirement
        </label>
        {!canCreateCases && (
          <p className="text-xs text-[var(--muted-foreground)]">You cannot create test cases, so only requirements are drafted.</p>
        )}
        {withCases && (
          <FormField label="Test cases per requirement" id="ai-brd-cases">
            {(field) => (
              <Select {...field} value={String(perRequirement)} onChange={(e) => setPerRequirement(Number(e.target.value))}>
                <option value="1">1</option>
                <option value="2">2</option>
                <option value="3">3</option>
              </Select>
            )}
          </FormField>
        )}
        <FormError>{start.error ? errorText(start.error, 'Could not start') : null}</FormError>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={start.isPending || (!source.project_id && !projectId)}>
            {start.isPending ? 'Starting…' : 'Create drafts'}
          </Button>
        </DialogFooter>
      </form>
    </Dialog>
  )
}

function DomainQuestion() {
  const [question, setQuestion] = useState('')
  const [progress, setProgress] = useState<string | null>(null)
  const ask = useMutation<DomainAnswer & WithWarnings, Error, string>({
    mutationFn: (q) => askDomainExpert(q, null, { onProgress: (e) => setProgress(e.progress) }),
  })
  const answer = ask.data

  return (
    <section aria-labelledby="ai-domain-question-title" className="flex max-w-2xl flex-col gap-2">
      <h3 id="ai-domain-question-title" className="flex items-center gap-1 text-sm font-semibold">
        <MessageCircleQuestion aria-hidden="true" className="size-4" />
        Ask the domain expert
      </h3>
      <form
        className="flex flex-col gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          ask.mutate(question.trim())
        }}
      >
        <Textarea
          aria-label="Question about motor insurance"
          placeholder="For example: when does the no claim bonus reset to zero?"
          rows={2}
          maxLength={1000}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
        <div>
          <Button type="submit" variant="outline" disabled={ask.isPending || question.trim().length < 3}>
            {ask.isPending ? 'Asking…' : 'Ask'}
          </Button>
        </div>
      </form>
      <p className="text-xs text-[var(--muted-foreground)]">
        The Motor Insurance Domain Expert answers only from approved documents and rules, and says so when they do
        not cover the question.
      </p>
      <AIProgressNote pending={ask.isPending} progress={progress} />
      <FormError>{ask.error ? errorText(ask.error, 'Could not get an answer') : null}</FormError>
      {answer && (
        <div aria-live="polite" className="flex flex-col gap-2 rounded-[var(--radius-control)] border border-[var(--border)] p-3 text-sm" data-testid="ai-domain-answer">
          <AIWarnings warnings={answer.warnings} />
          {!answer.covered && <Badge tone="warning">Not covered by approved documents</Badge>}
          <p className="whitespace-pre-line">{answer.answer}</p>
          {(answer.citations.length > 0 || answer.rules.length > 0) && (
            <ul className="flex flex-col gap-1 text-xs text-[var(--muted-foreground)]" aria-label="Sources">
              {answer.citations.map((c) => (
                <li key={c.chunk_id} className="flex items-center gap-1">
                  <FileText aria-hidden="true" className="size-3" />
                  {citationText(c)}
                </li>
              ))}
              {answer.rules.map((r) => (
                <li key={r.key}>
                  Rule {r.name} (v{r.version})
                  {r.citation?.title ? ` · ${r.citation.title}${r.citation.page ? `, page ${r.citation.page}` : ''}` : ''}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  )
}
