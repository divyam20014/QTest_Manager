import { LoadingBlock } from '@/components/ui/skeleton'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, ShieldCheck, ShieldOff } from 'lucide-react'
import { ApiError } from '@/api/client'
import { createPlatformAdmin, issuePlatformAdminPasswordResetCode, listPlatformAdmins, reissuePlatformAdminEnrolmentCode, resetPlatformAdminMfa, updatePlatformAdminActive, type PlatformAdminAccount, type PlatformAdminWithCode } from '@/api/platformAdmin'
import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { Badge } from '@/components/ui/badge'
import { ErrorState } from '@/components/ui/empty-state'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/confirm-dialog'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { PasswordInput } from '@/components/ui/password-input'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Tooltip } from '@/components/ui/tooltip'
import { copyText } from '@/lib/clipboard'
import { useToast } from '@/lib/toast'
import { PASSWORD_HINT } from '@/routes/platformAdmin/adminShared'
import { formatDay, formatWhen } from '@/lib/formatWhen'

export function PlatformAdminsPanel({ adminEmail }: { adminEmail: string }) {
  const queryClient = useQueryClient()
  const [createOpen, setCreateOpen] = useState(false)
  const [confirmTarget, setConfirmTarget] = useState<PlatformAdminAccount | null>(null)
  const [resetTarget, setResetTarget] = useState<PlatformAdminAccount | null>(null)
  const [reissueTarget, setReissueTarget] = useState<PlatformAdminAccount | null>(null)
  const [passwordResetTarget, setPasswordResetTarget] = useState<PlatformAdminAccount | null>(null)
  // The one-time enrolment code from the last create / reset / re-issue. Held
  // only in this component's memory and dropped when the dialog closes.
  const [issued, setIssued] = useState<IssuedCode | null>(null)
  const showIssued = (admin: PlatformAdminWithCode, kind: CodeKind = 'enrolment') =>
    setIssued(issuedCodeFor(admin, kind))
  const { show: showToast } = useToast()

  const adminsQuery = useQuery({
    queryKey: ['platform-admins'],
    // The tab has no pager, and deactivated admins stay listed forever, so ask for
    // the API's maximum page rather than the default 25 (oldest first).
    queryFn: () => listPlatformAdmins({ page_size: 100 }),
  })

  const toggleMutation = useMutation({
    mutationFn: ({ id, isActive }: { id: string; isActive: boolean }) =>
      updatePlatformAdminActive(id, isActive),
    onSuccess: (_data, vars) => {
      queryClient.invalidateQueries({ queryKey: ['platform-admins'] })
      showToast('success', vars.isActive ? 'Admin reactivated' : 'Admin deactivated')
      setConfirmTarget(null)
    },
    onError: (err) =>
      showToast('error', err instanceof ApiError ? err.message : 'Could not update that admin'),
  })

  const resetMfaMutation = useMutation({
    mutationFn: (id: string) => resetPlatformAdminMfa(id),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ['platform-admins'] })
      showToast('success', `MFA reset for ${updated.email}; they will re-enrol at next sign-in`)
      setResetTarget(null)
      showIssued(updated)
    },
    onError: (err) =>
      showToast('error', err instanceof ApiError ? err.message : 'Could not reset MFA'),
  })

  const reissueMutation = useMutation({
    mutationFn: (id: string) => reissuePlatformAdminEnrolmentCode(id),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ['platform-admins'] })
      setReissueTarget(null)
      showIssued(updated)
    },
    onError: (err) =>
      showToast(
        'error',
        err instanceof ApiError ? err.message : 'Could not issue an enrolment code',
      ),
  })

  const passwordResetMutation = useMutation({
    mutationFn: (id: string) => issuePlatformAdminPasswordResetCode(id),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ['platform-admins'] })
      setPasswordResetTarget(null)
      showIssued(updated, 'reset')
    },
    onError: (err) => {
      setPasswordResetTarget(null)
      showToast(
        'error',
        err instanceof ApiError ? err.message : 'Could not issue a password reset code',
      )
    },
  })

  const isSelf = (admin: PlatformAdminAccount) =>
    admin.email.toLowerCase() === adminEmail.toLowerCase()

  const adminColumns: ResponsiveColumn<PlatformAdminAccount>[] = [
    {
      key: 'email',
      header: 'Email',
      card: 'title',
      cell: (a) => (
        <>
          <div className="font-medium">{a.email}</div>
          {isSelf(a) && <div className="text-xs text-[var(--muted-foreground)]">You</div>}
        </>
      ),
      cardCell: (a) => (
        <>
          <p className="break-all py-1 text-base font-medium leading-snug">{a.email}</p>
          {isSelf(a) && <p className="text-xs text-[var(--muted-foreground)]">You</p>}
        </>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      card: 'badge',
      cell: (a) => (
        <Badge tone={a.is_active ? 'positive' : 'warning'} className="gap-1">
          {a.is_active ? (
            <ShieldCheck aria-hidden="true" className="h-3 w-3" />
          ) : (
            <ShieldOff aria-hidden="true" className="h-3 w-3" />
          )}
          {a.is_active ? 'active' : 'inactive'}
        </Badge>
      ),
    },
    {
      key: 'mfa',
      header: 'MFA',
      card: 'badge',
      cell: (a) => (
        <Badge tone={a.mfa_enabled ? 'positive' : 'warning'} className="gap-1">
          <ShieldCheck aria-hidden="true" className="h-3 w-3" />
          {a.mfa_enabled ? 'MFA on' : 'MFA not set up'}
        </Badge>
      ),
    },
    {
      key: 'enrolment',
      header: 'Enrolment code',
      card: 'meta',
      tdClassName: 'text-[var(--muted-foreground)]',
      cell: (a) =>
        a.mfa_enabled ? (
          <span aria-label="Not needed, already enrolled">—</span>
        ) : a.enrolment_code_active && a.enrolment_code_expires_at ? (
          <span>Active until {formatWhen(a.enrolment_code_expires_at)}</span>
        ) : (
          <span>No active code</span>
        ),
    },
    {
      key: 'password-reset',
      header: 'Password reset',
      card: 'meta',
      tdClassName: 'text-[var(--muted-foreground)]',
      cell: (a) =>
        a.password_reset_code_active && a.password_reset_code_expires_at ? (
          <span>
            Reset code active until {formatWhen(a.password_reset_code_expires_at)}
          </span>
        ) : a.password_reset_code_expires_at ? (
          <span>Reset code expired</span>
        ) : (
          <span>No reset pending</span>
        ),
    },
    {
      key: 'created',
      header: 'Created',
      tdClassName: 'text-[var(--muted-foreground)]',
      cell: (a) => formatDay(a.created_at),
    },
  ]

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-[var(--muted-foreground)]">
          Accounts that can sign in to Platform Administration (password + authenticator app; a new
          admin also needs a one-time enrolment code).
        </p>
        <Button size="sm" onClick={() => setCreateOpen(true)}>
          New Admin
        </Button>
      </div>

      <ResponsiveTable
        label="Platform administrators"
        rows={adminsQuery.data?.items ?? []}
        rowKey={(a) => a.id}
        columns={adminColumns}
        stateCellClassName="px-4"
        state={
          adminsQuery.isError ? (
            <ErrorState error={adminsQuery.error} onRetry={() => adminsQuery.refetch()} />
          ) : adminsQuery.isLoading ? (
            <LoadingBlock label="Loading admins…" />
          ) : undefined
        }
        rowActions={(a) => (
          <div className="flex flex-wrap justify-end gap-2 [&_button]:whitespace-nowrap">
            {!isSelf(a) && a.mfa_enabled && (
              <Button variant="outline" size="sm" onClick={() => setResetTarget(a)}>
                Reset MFA
              </Button>
            )}
            {!isSelf(a) && !a.mfa_enabled && a.is_active && (
              <Button variant="outline" size="sm" onClick={() => setReissueTarget(a)}>
                Re-issue enrolment code
              </Button>
            )}
            {!isSelf(a) && a.is_active && (
              <Button variant="outline" size="sm" onClick={() => setPasswordResetTarget(a)}>
                Issue password reset code
              </Button>
            )}
            {a.is_active ? (
              <Tooltip
                content={isSelf(a) ? 'You cannot deactivate your own account' : null}
                side="bottom"
              >
                <Button
                  variant="destructive"
                  size="sm"
                  disabled={isSelf(a)}
                  aria-label={
                    isSelf(a) ? 'Deactivate (you cannot deactivate your own account)' : undefined
                  }
                  onClick={() => setConfirmTarget(a)}
                >
                  Deactivate
                </Button>
              </Tooltip>
            ) : (
              <Button
                variant="outline"
                size="sm"
                onClick={() => toggleMutation.mutate({ id: a.id, isActive: true })}
              >
                Reactivate
              </Button>
            )}
          </div>
        )}
      />

      <NewAdminDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={showIssued}
      />
      <EnrolmentCodeDialog issued={issued} onClose={() => setIssued(null)} />
      {reissueTarget && (
        <ConfirmDialog
          open={!!reissueTarget}
          title={`Issue a new enrolment code for ${reissueTarget.email}?`}
          description="Any earlier code stops working. You will see the new code once; send it to them separately from their password."
          confirmLabel="Issue new code"
          pending={reissueMutation.isPending}
          onConfirm={() => reissueMutation.mutate(reissueTarget.id)}
          onClose={() => setReissueTarget(null)}
        />
      )}
      {passwordResetTarget && (
        <ConfirmDialog
          open={!!passwordResetTarget}
          title={`Issue a password reset code for ${passwordResetTarget.email}?`}
          description="Every active session of theirs ends now and their current password stops working. They must use the one-time reset code at sign-in to choose a new password. Any earlier reset code stops working. You will see the code once."
          confirmLabel="Issue reset code"
          destructive
          pending={passwordResetMutation.isPending}
          onConfirm={() => passwordResetMutation.mutate(passwordResetTarget.id)}
          onClose={() => setPasswordResetTarget(null)}
        />
      )}
      {resetTarget && (
        <ConfirmDialog
          open={!!resetTarget}
          title={`Reset MFA for ${resetTarget.email}?`}
          description="Their authenticator and recovery codes are removed and every active session ends. They must set up a new authenticator at their next sign-in using a new one-time enrolment code, which you will see once."
          confirmLabel="Reset MFA"
          destructive
          pending={resetMfaMutation.isPending}
          onConfirm={() => resetMfaMutation.mutate(resetTarget.id)}
          onClose={() => setResetTarget(null)}
        />
      )}
      {confirmTarget && (
        <ConfirmDialog
          open={!!confirmTarget}
          title={`Deactivate ${confirmTarget.email}?`}
          description="This admin will no longer be able to sign in to Platform Administration until reactivated."
          confirmLabel="Deactivate admin"
          destructive
          pending={toggleMutation.isPending}
          onConfirm={() => toggleMutation.mutate({ id: confirmTarget.id, isActive: false })}
          onClose={() => setConfirmTarget(null)}
        />
      )}
    </div>
  )
}

export function NewAdminDialog({
  open,
  onClose,
  onCreated,
}: {
  open: boolean
  onClose: () => void
  onCreated: (created: PlatformAdminWithCode) => void
}) {
  const queryClient = useQueryClient()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const { show: showToast } = useToast()

  const createMutation = useMutation({
    mutationFn: () => createPlatformAdmin({ email, password }),
    onSuccess: (created) => {
      queryClient.invalidateQueries({ queryKey: ['platform-admins'] })
      setEmail('')
      setPassword('')
      onClose()
      showToast('success', 'Platform admin created')
      onCreated(created)
    },
  })

  const serverError = createMutation.error instanceof ApiError ? createMutation.error.message : null

  return (
    <Dialog open={open} onClose={onClose} title="New Platform Admin">
      <form
        className="flex flex-col gap-3 text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          createMutation.mutate()
        }}
      >
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="new-admin-email">Email</Label>
          <Input
            id="new-admin-email"
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="new-admin-password">Password</Label>
          <PasswordInput
            id="new-admin-password"
            required
            aria-describedby="new-admin-password-hint"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <p id="new-admin-password-hint" className="text-xs text-[var(--muted-foreground)]">
            {PASSWORD_HINT}
          </p>
        </div>
        {serverError && (
          <p role="alert" className="text-xs text-[var(--destructive)]">
            {serverError}
          </p>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={createMutation.isPending}>
            {createMutation.isPending ? 'Creating…' : 'Create Admin'}
          </Button>
        </DialogFooter>
      </form>
    </Dialog>
  )
}

/** Shows a one-time enrolment code exactly once (ADR-080). Only the hash is
 * stored server-side, so closing this dialog loses the code for good (a new one
 * can be issued from the row). */
export type CodeKind = 'enrolment' | 'reset'

export interface IssuedCode {
  kind: CodeKind
  email: string
  code: string | null
  hours: number | null
}

/** Captured when the response arrives (an event), so the expiry in hours is
 * not recomputed on every render. */
export function issuedCodeFor(admin: PlatformAdminWithCode, kind: CodeKind): IssuedCode {
  const expires =
    kind === 'reset' ? admin.password_reset_code_expires_at : admin.enrolment_code_expires_at
  const hours = expires
    ? Math.max(1, Math.round((new Date(expires).getTime() - Date.now()) / 3_600_000))
    : null
  const code = kind === 'reset' ? (admin.password_reset_code ?? null) : admin.enrolment_code
  return { kind, email: admin.email, code, hours }
}

export function EnrolmentCodeDialog({
  issued,
  onClose,
}: {
  issued: IssuedCode | null
  onClose: () => void
}) {
  const { show: showToast } = useToast()
  const code = issued?.code ?? null
  const hours = issued?.hours ?? null
  const isReset = issued?.kind === 'reset'
  const label = isReset ? 'Password reset code' : 'Enrolment code'
  const expiry = hours ? `; it expires in ${hours} ${hours === 1 ? 'hour' : 'hours'}` : ''
  return (
    <Dialog
      open={!!issued && !!code}
      onClose={onClose}
      title={issued ? `${label} for ${issued.email}` : label}
    >
      <div className="flex flex-col gap-3 text-sm">
        {isReset ? (
          <p className="text-[var(--muted-foreground)]">
            This code is shown only once. Send it to the admin through a trusted channel. They
            choose{' '}
            <strong className="text-[var(--foreground)]">&ldquo;Have a reset code?&rdquo;</strong>{' '}
            on the Platform Administration sign-in screen, enter it with a new password and (if set
            up) an authenticator code. Their sessions have already ended{expiry}.
          </p>
        ) : (
          <p className="text-[var(--muted-foreground)]">
            This code is shown only once. Send it to the new admin{' '}
            <strong className="text-[var(--foreground)]">separately from their password</strong> (a
            different channel). They enter it on first sign-in before setting up their authenticator
            {expiry}.
          </p>
        )}
        <div className="flex items-center gap-2">
          <output
            aria-label={label}
            data-testid={isReset ? 'password-reset-code' : 'enrolment-code'}
            className="min-h-11 flex-1 select-all break-all rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--muted)] px-3 py-2.5 font-mono text-base tracking-wider"
          >
            {code}
          </output>
          <Button
            type="button"
            variant="outline"
            className="min-h-11 min-w-11"
            aria-label={`Copy ${label.toLowerCase()}`}
            onClick={async () => {
              const ok = code ? await copyText(code) : false
              showToast(ok ? 'success' : 'error', ok ? `${label} copied` : 'Could not copy')
            }}
          >
            <Copy aria-hidden="true" className="size-4" />
            <span className="ml-1.5 hidden sm:inline">Copy</span>
          </Button>
        </div>
        <DialogFooter>
          <Button type="button" size="sm" onClick={onClose}>
            I have passed it on
          </Button>
        </DialogFooter>
      </div>
    </Dialog>
  )
}
