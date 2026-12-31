import { LoadingBlock } from '@/components/ui/skeleton'
import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError } from '@/api/client'
import { changePlatformPassword, listPlatformSessions, revokePlatformSession, setStepUpHandler, stepUpPlatform, type PlatformSessionEntry, type SecondFactor } from '@/api/platformAdmin'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ErrorState } from '@/components/ui/empty-state'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { PasswordInput, PasswordStrengthMeter } from '@/components/ui/password-input'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useToast } from '@/lib/toast'
import { FormError } from '@/components/ui/form-field'
import { PASSWORD_HINT } from '@/routes/platformAdmin/adminShared'
import { formatWhen } from '@/lib/formatWhen'

export function shortUserAgent(ua: string | null): string {
  if (!ua) return 'Unknown device'
  const browser = /Edg\//.test(ua)
    ? 'Edge'
    : /Chrome\//.test(ua)
      ? 'Chrome'
      : /Firefox\//.test(ua)
        ? 'Firefox'
        : /Safari\//.test(ua)
          ? 'Safari'
          : null
  const os = /Windows/.test(ua)
    ? 'Windows'
    : /Android/.test(ua)
      ? 'Android'
      : /iPhone|iPad/.test(ua)
        ? 'iOS'
        : /Mac OS X/.test(ua)
          ? 'macOS'
          : /Linux/.test(ua)
            ? 'Linux'
            : null
  return browser && os ? `${browser} on ${os}` : browser || os || ua.slice(0, 60)
}

// ADR-083: the signed-in admin's own live sessions, each with a Sign out button
// (so a session on a lost laptop can be ended from this one).
export function MySessionsDialog({
  open,
  onClose,
  onCurrentRevoked,
}: {
  open: boolean
  onClose: () => void
  onCurrentRevoked: () => void
}) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const sessionsQuery = useQuery({
    queryKey: ['platform-sessions'],
    queryFn: listPlatformSessions,
    enabled: open,
    // A just-revoked row must disappear, and a session list is never worth caching.
    staleTime: 0,
  })
  const revokeMutation = useMutation({
    mutationFn: (id: string) => revokePlatformSession(id),
    onSuccess: (result) => {
      if (result.current) {
        onClose()
        onCurrentRevoked()
        return
      }
      queryClient.invalidateQueries({ queryKey: ['platform-sessions'] })
      showToast('success', 'Session signed out')
    },
    onError: (err) =>
      showToast('error', err instanceof ApiError ? err.message : 'Could not sign that session out'),
  })

  return (
    <Dialog open={open} onClose={onClose} title="My sessions">
      <div className="flex flex-col gap-3 text-sm">
        <p className="text-[var(--muted-foreground)]">
          Every browser currently signed in as you. Sign out any you do not recognise.
        </p>
        {sessionsQuery.isLoading && (
          <LoadingBlock label="Loading sessions…" />
        )}
        {sessionsQuery.isError && (
          <ErrorState
            message="Could not load your sessions."
            error={sessionsQuery.error}
            onRetry={() => sessionsQuery.refetch()}
          />
        )}
        <ul aria-label="Your signed-in sessions" className="flex flex-col gap-2">
          {(sessionsQuery.data ?? []).map((row: PlatformSessionEntry) => {
            const label = shortUserAgent(row.user_agent)
            return (
              <li
                key={row.id}
                className="flex flex-col gap-2 rounded-[var(--radius-card)] border border-[var(--border)] p-3 sm:flex-row sm:items-center sm:justify-between"
              >
                <div className="flex min-w-0 flex-col gap-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{label}</span>
                    {row.current && <Badge tone="positive">This session</Badge>}
                  </div>
                  <span className="break-all text-xs text-[var(--muted-foreground)]">
                    {row.ip_address ?? 'Unknown address'}
                  </span>
                  <span className="text-xs text-[var(--muted-foreground)]">
                    Signed in {formatWhen(row.created_at)}
                    {row.last_seen_at
                      ? ` · last active ${formatWhen(row.last_seen_at)}`
                      : ''}
                  </span>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="min-h-11 sm:min-h-0"
                  aria-label={row.current ? 'Sign out this session' : `Sign out session: ${label}`}
                  disabled={revokeMutation.isPending}
                  onClick={() => revokeMutation.mutate(row.id)}
                >
                  Sign out
                </Button>
              </li>
            )
          })}
        </ul>
        <DialogFooter>
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            Close
          </Button>
        </DialogFooter>
      </div>
    </Dialog>
  )
}

// ADR-083: sensitive actions need a TOTP / recovery code verified in the last few
// minutes. This registers itself as the API layer's step-up handler, so ANY
// platform request that answers 403 `step_up_required` opens this dialog and is
// retried automatically once the code is accepted -- no per-action wiring.
export function StepUpHost() {
  const [open, setOpen] = useState(false)
  const [useRecovery, setUseRecovery] = useState(false)
  const [code, setCode] = useState('')
  const [recovery, setRecovery] = useState('')
  const pending = useRef<Promise<boolean> | null>(null)
  const settle = useRef<((ok: boolean) => void) | null>(null)

  useEffect(() => {
    setStepUpHandler(() => {
      if (!pending.current) {
        pending.current = new Promise<boolean>((resolve) => {
          settle.current = (ok) => {
            pending.current = null
            settle.current = null
            resolve(ok)
          }
        })
        setOpen(true)
      }
      return pending.current
    })
    return () => {
      setStepUpHandler(null)
      settle.current?.(false)
    }
  }, [])

  const reset = () => {
    setCode('')
    setRecovery('')
    setUseRecovery(false)
  }

  const stepUpMutation = useMutation({
    mutationFn: () => stepUpPlatform(useRecovery ? { recovery_code: recovery } : { code }),
    onSuccess: () => {
      reset()
      setOpen(false)
      settle.current?.(true)
    },
    // The code is single-use whether it was right or wrong: always clear it.
    onError: () => {
      setCode('')
      setRecovery('')
    },
  })

  const cancel = () => {
    reset()
    stepUpMutation.reset()
    setOpen(false)
    settle.current?.(false)
  }

  const ready = useRecovery ? recovery.replace(/[^A-Za-z0-9]/g, '').length >= 16 : code.length === 6
  const error = stepUpMutation.isError
    ? stepUpMutation.error instanceof ApiError
      ? stepUpMutation.error.message
      : 'Could not verify the code'
    : null

  return (
    <Dialog open={open} onClose={cancel} title="Confirm it's you">
      <form
        className="flex flex-col gap-3 text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          if (ready && !stepUpMutation.isPending) stepUpMutation.mutate()
        }}
      >
        <p className="text-[var(--muted-foreground)]">
          This action needs a fresh authenticator code. Enter one to continue; it stays valid for a
          few minutes.
        </p>
        {useRecovery ? (
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="step-up-recovery-code">Recovery code</Label>
            <Input
              id="step-up-recovery-code"
              value={recovery}
              onChange={(e) => setRecovery(e.target.value)}
              autoComplete="off"
              autoCapitalize="characters"
              spellCheck={false}
              autoFocus
              placeholder="XXXX-XXXX-XXXX-XXXX"
              className="min-h-11 font-mono md:min-h-0"
            />
          </div>
        ) : (
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="step-up-code">Authentication code</Label>
            <Input
              id="step-up-code"
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
              inputMode="numeric"
              pattern="[0-9]*"
              maxLength={6}
              autoComplete="one-time-code"
              autoFocus
              placeholder="123456"
              aria-describedby="step-up-code-hint"
              className="min-h-11 font-mono tracking-[0.3em] md:min-h-0"
            />
            <p id="step-up-code-hint" className="text-xs text-[var(--muted-foreground)]">
              A code that has already been used cannot be used again; if you just signed in, wait
              for the next one.
            </p>
          </div>
        )}
        <button
          type="button"
          className="min-h-11 self-start text-left underline-offset-4 hover:underline md:min-h-0"
          onClick={() => {
            setUseRecovery((v) => !v)
            stepUpMutation.reset()
          }}
        >
          {useRecovery ? 'Use an authenticator code instead' : 'Use a recovery code instead'}
        </button>
        <FormError>{error}</FormError>
        <DialogFooter>
          <Button type="button" variant="outline" size="sm" onClick={cancel}>
            Cancel
          </Button>
          <Button type="submit" size="sm" loading={stepUpMutation.isPending} disabled={!ready}>
            {stepUpMutation.isPending ? 'Verifying…' : 'Confirm identity'}
          </Button>
        </DialogFooter>
      </form>
    </Dialog>
  )
}

export function ChangePasswordDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { show: showToast } = useToast()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [useRecovery, setUseRecovery] = useState(false)
  const [code, setCode] = useState('')
  const [recovery, setRecovery] = useState('')

  const clear = () => {
    setCurrent('')
    setNext('')
    setConfirm('')
    setCode('')
    setRecovery('')
    setUseRecovery(false)
  }

  const mismatch = confirm.length > 0 && next !== confirm
  const factor: SecondFactor = useRecovery ? { recovery_code: recovery } : { code }
  const factorReady = useRecovery
    ? recovery.replace(/[^A-Za-z0-9]/g, '').length >= 16
    : code.length === 6
  const ready = current.length > 0 && next.length > 0 && next === confirm && factorReady

  const changeMutation = useMutation({
    mutationFn: () => changePlatformPassword(current, next, factor),
    onSuccess: () => {
      clear()
      onClose()
      showToast('success', 'Password changed; your other sessions were signed out')
    },
    // Wrong password / code: keep the typed new password, drop the secrets that
    // were rejected (the authenticator code is single-use anyway).
    onError: () => {
      setCurrent('')
      setCode('')
      setRecovery('')
    },
  })
  const error = changeMutation.isError
    ? changeMutation.error instanceof ApiError
      ? changeMutation.error.message
      : 'Could not change the password'
    : null

  const close = () => {
    clear()
    changeMutation.reset()
    onClose()
  }

  return (
    <Dialog open={open} onClose={close} title="Change password">
      <form
        className="flex flex-col gap-3 text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          if (ready && !changeMutation.isPending) changeMutation.mutate()
        }}
      >
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="change-current-password">Current password</Label>
          <PasswordInput
            id="change-current-password"
            autoComplete="current-password"
            value={current}
            onChange={(e) => setCurrent(e.target.value)}
            className="min-h-11 md:min-h-0"
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="change-new-password">New password</Label>
          <PasswordInput
            id="change-new-password"
            autoComplete="new-password"
            aria-describedby="change-new-password-hint"
            value={next}
            onChange={(e) => setNext(e.target.value)}
            className="min-h-11 md:min-h-0"
          />
          <p id="change-new-password-hint" className="text-xs text-[var(--muted-foreground)]">
            {PASSWORD_HINT} It must differ from the current password.
          </p>
<PasswordStrengthMeter value={next} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="change-confirm-password">Confirm new password</Label>
          <PasswordInput
            id="change-confirm-password"
            autoComplete="new-password"
            aria-invalid={mismatch}
            aria-describedby={mismatch ? 'change-confirm-error' : undefined}
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            className="min-h-11 md:min-h-0"
          />
          {mismatch && (
            <p id="change-confirm-error" role="alert" className="text-xs text-[var(--destructive)]">
              The two new passwords do not match
            </p>
          )}
        </div>
        {useRecovery ? (
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="change-recovery-code">Recovery code</Label>
            <Input
              id="change-recovery-code"
              value={recovery}
              onChange={(e) => setRecovery(e.target.value)}
              autoComplete="off"
              autoCapitalize="characters"
              spellCheck={false}
              placeholder="XXXX-XXXX-XXXX-XXXX"
              className="min-h-11 font-mono md:min-h-0"
            />
          </div>
        ) : (
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="change-auth-code">Authentication code</Label>
            <Input
              id="change-auth-code"
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
              inputMode="numeric"
              pattern="[0-9]*"
              maxLength={6}
              autoComplete="one-time-code"
              placeholder="123456"
              aria-describedby="change-auth-code-hint"
              className="min-h-11 font-mono tracking-[0.3em] md:min-h-0"
            />
            <p id="change-auth-code-hint" className="text-xs text-[var(--muted-foreground)]">
              A fresh code from your authenticator app. If you just signed in, wait for the next
              code.
            </p>
          </div>
        )}
        <button
          type="button"
          className="min-h-11 self-start text-left underline-offset-4 hover:underline md:min-h-0"
          onClick={() => {
            setUseRecovery((v) => !v)
            changeMutation.reset()
          }}
        >
          {useRecovery ? 'Use an authenticator code instead' : 'Use a recovery code instead'}
        </button>
        <FormError>{error}</FormError>
        <DialogFooter>
          <Button type="button" variant="outline" size="sm" onClick={close}>
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={!ready || changeMutation.isPending}>
            {changeMutation.isPending ? 'Changing…' : 'Change password'}
          </Button>
        </DialogFooter>
      </form>
    </Dialog>
  )
}
