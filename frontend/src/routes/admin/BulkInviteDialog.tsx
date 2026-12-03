import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'

import { ApiError } from '@/api/client'
import { bulkInviteUsers, type BulkInviteOut, type BulkInviteRow } from '@/api/users'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { CsvDropZone } from '@/components/ui/csv-drop-zone'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { FormError } from '@/components/ui/form-field'
import { saveBlob } from '@/lib/chartExport'
import { useToast } from '@/lib/toast'
import { csvCell, INVITE_CSV_TEMPLATE, MAX_INVITE_ROWS, parseInviteCsv } from '@/lib/userCsv'

/** Invite many people from one CSV (email, name, role). The file is checked first (a dry
 * run creates nothing), then sent; a bad row is reported on its own and never blocks the rest. */
export function BulkInviteDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [file, setFile] = useState<File | null>(null)
  const [rows, setRows] = useState<BulkInviteRow[]>([])
  const [fileErrors, setFileErrors] = useState<string[]>([])
  const [preview, setPreview] = useState<BulkInviteOut | null>(null)
  const [sent, setSent] = useState<BulkInviteOut | null>(null)

  const check = useMutation({
    mutationFn: (parsed: BulkInviteRow[]) => bulkInviteUsers(parsed, true),
    onSuccess: setPreview,
  })
  const send = useMutation({
    mutationFn: () => bulkInviteUsers(rows, false),
    onSuccess: (out) => {
      queryClient.invalidateQueries({ queryKey: ['users'] })
      queryClient.invalidateQueries({ queryKey: ['onboarding'] })
      if (out.results.some((r) => r.invite_token)) setSent(out)
      else {
        showToast('success', `${out.invited} invite${out.invited === 1 ? '' : 's'} sent`)
        handleClose()
      }
    },
  })

  const serverError =
    (check.error instanceof ApiError && check.error.message) ||
    (send.error instanceof ApiError && send.error.message) ||
    null

  function handleClose() {
    setFile(null)
    setRows([])
    setFileErrors([])
    setPreview(null)
    setSent(null)
    check.reset()
    send.reset()
    onClose()
  }

  async function pick(picked: File | null) {
    setFile(picked)
    setRows([])
    setFileErrors([])
    setPreview(null)
    check.reset()
    send.reset()
    if (!picked) return
    const parsed = parseInviteCsv(await picked.text())
    setFileErrors(parsed.errors)
    if (parsed.errors.length === 0) {
      setRows(parsed.rows)
      check.mutate(parsed.rows)
    }
  }

  function downloadTemplate() {
    saveBlob(new Blob([INVITE_CSV_TEMPLATE], { type: 'text/csv;charset=utf-8' }), 'invite-users-template.csv')
  }

  function downloadLinks() {
    if (!sent) return
    const origin = window.location.origin
    const lines = ['email,invite_link']
    for (const r of sent.results) {
      if (r.invite_token) lines.push(`${csvCell(r.email)},${csvCell(`${origin}/accept-invite/${r.invite_token}`)}`)
    }
    saveBlob(new Blob([lines.join('\n') + '\n'], { type: 'text/csv;charset=utf-8' }), 'invite-links.csv')
  }

  const ready = preview?.invited ?? 0
  const failed = preview?.failed ?? 0

  return (
    <Dialog open={open} onClose={handleClose} title="Invite many people">
      <div className="flex flex-col gap-3 text-sm">
        {sent ? (
          <>
            <p>
              {sent.invited} invite{sent.invited === 1 ? '' : 's'} created
              {sent.failed > 0 ? `, ${sent.failed} skipped` : ''}. No email provider is configured in this
              environment, so download the links and share each one with its invitee.
            </p>
            <DialogFooter>
              <Button variant="outline" size="sm" onClick={downloadLinks}>
                Download invite links
              </Button>
              <Button size="sm" onClick={handleClose}>
                Done
              </Button>
            </DialogFooter>
          </>
        ) : (
          <>
            <p className="text-[var(--muted-foreground)]">
              Upload a CSV with the columns <strong>email</strong>, <strong>name</strong> and{' '}
              <strong>role</strong> (admin, manager or tester; developer and PM also work). Up to{' '}
              {MAX_INVITE_ROWS} people per file.{' '}
              <button type="button" onClick={downloadTemplate} className="text-[var(--link)] underline">
                Download a template
              </button>
            </p>
            <CsvDropZone
              file={file}
              onSelect={(f) => void pick(f)}
              disabled={check.isPending || send.isPending}
              inputLabel="Users CSV file"
            />
            {fileErrors.map((e) => (
              <FormError key={e}>{e}</FormError>
            ))}
            {check.isPending && <p className="text-[var(--muted-foreground)]">Checking the file…</p>}
            {preview && (
              <>
                <p aria-live="polite">
                  <strong>{ready}</strong> ready to invite
                  {failed > 0 && (
                    <>
                      , <strong>{failed}</strong> need fixing (they will be skipped)
                    </>
                  )}
                  .
                </p>
                <div className="max-h-64 overflow-auto rounded-md border border-[var(--border)]">
                  <table className="w-full text-left text-xs">
                    <thead className="sticky top-0 bg-[var(--muted)]">
                      <tr>
                        <th scope="col" className="px-2 py-1.5">
                          Row
                        </th>
                        <th scope="col" className="px-2 py-1.5">
                          Email
                        </th>
                        <th scope="col" className="px-2 py-1.5">
                          Result
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.results.map((r) => (
                        <tr key={r.row} className="border-t border-[var(--border)]">
                          <td className="px-2 py-1.5">{r.row}</td>
                          <td className="break-all px-2 py-1.5">{r.email || '—'}</td>
                          <td className="px-2 py-1.5">
                            {r.status === 'error' ? (
                              <Badge tone="critical">{r.message}</Badge>
                            ) : (
                              <Badge tone="positive">Ready</Badge>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
            <FormError>{serverError}</FormError>
            <DialogFooter>
              <Button variant="outline" size="sm" onClick={handleClose}>
                Cancel
              </Button>
              <Button size="sm" disabled={ready === 0 || send.isPending} onClick={() => send.mutate()}>
                {send.isPending
                  ? 'Sending…'
                  : ready > 0
                    ? `Send ${ready} invite${ready === 1 ? '' : 's'}`
                    : 'Send invites'}
              </Button>
            </DialogFooter>
          </>
        )}
      </div>
    </Dialog>
  )
}
