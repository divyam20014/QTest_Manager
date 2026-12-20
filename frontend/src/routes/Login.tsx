import { useState } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation } from '@tanstack/react-query'
import { useForm } from 'react-hook-form'
import { Link, useNavigate } from 'react-router-dom'
import { z } from 'zod'

import { type TenantMatch, login, resendVerification, verifyMfa } from '@/api/auth'
import { ApiError } from '@/api/client'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { PasswordInput } from '@/components/ui/password-input'
import { Input } from '@/components/ui/input'
import { BrandMark } from '@/components/BrandMark'
import { Label } from '@/components/ui/label'
import { useAuth } from '@/lib/auth'
import { FormError } from '@/components/ui/form-field'

// ADR-067: tenant-less login. "remember last tenant" is keyed per-email
// (lowercased) in a single JSON blob rather than one localStorage key per
// email -- different emails can belong to different tenants on a shared
// device, but scanning/managing many discrete keys buys nothing a single
// parsed object doesn't already give.
const REMEMBERED_TENANTS_KEY = 'qth_remembered_tenants'

interface RememberedTenant {
  tenantId: string
  tenantName: string
}

function readRememberedTenant(email: string): RememberedTenant | null {
  try {
    const raw = localStorage.getItem(REMEMBERED_TENANTS_KEY)
    if (!raw) return null
    const all = JSON.parse(raw) as Record<string, RememberedTenant>
    return all[email.toLowerCase()] ?? null
  } catch {
    return null
  }
}

function rememberTenant(email: string, tenant: RememberedTenant): void {
  try {
    const raw = localStorage.getItem(REMEMBERED_TENANTS_KEY)
    const all = raw ? (JSON.parse(raw) as Record<string, RememberedTenant>) : {}
    all[email.toLowerCase()] = tenant
    localStorage.setItem(REMEMBERED_TENANTS_KEY, JSON.stringify(all))
  } catch {
    // localStorage unavailable (private window, blocked site data, etc.) --
    // this is a pure UX convenience, never required for login to work.
  }
}

function forgetRememberedTenant(email: string): void {
  try {
    const raw = localStorage.getItem(REMEMBERED_TENANTS_KEY)
    if (!raw) return
    const all = JSON.parse(raw) as Record<string, RememberedTenant>
    delete all[email.toLowerCase()]
    localStorage.setItem(REMEMBERED_TENANTS_KEY, JSON.stringify(all))
  } catch {
    // Same as above -- best-effort only.
  }
}

const emailSchema = z.object({ email: z.string().email() })
type EmailForm = z.infer<typeof emailSchema>

const passwordSchema = z.object({ password: z.string().min(1, 'Password is required') })
type PasswordForm = z.infer<typeof passwordSchema>

const codeSchema = z.object({ code: z.string().length(6, 'Enter the 6-digit code') })
type CodeForm = z.infer<typeof codeSchema>

type Step = 'email' | 'org-picker' | 'password' | 'mfa'

export function Login() {
  const [step, setStep] = useState<Step>('email')
  const [email, setEmail] = useState('')
  const [tenantMatches, setTenantMatches] = useState<TenantMatch[]>([])
  const [pendingPassword, setPendingPassword] = useState('')
  const [resolvedTenant, setResolvedTenant] = useState<RememberedTenant | null>(null)
  const [debugCode, setDebugCode] = useState<string | null>(null)
  const navigate = useNavigate()
  const { refresh } = useAuth()

  const emailForm = useForm<EmailForm>({ resolver: zodResolver(emailSchema) })
  const passwordForm = useForm<PasswordForm>({ resolver: zodResolver(passwordSchema) })
  const codeForm = useForm<CodeForm>({ resolver: zodResolver(codeSchema) })

  const loginMutation = useMutation({
    mutationFn: login,
    onSuccess: (data, variables) => {
      if (data.choose_tenant && data.choose_tenant.length > 0) {
        // Only returned once the password was right for more than one organization (ADR-216).
        setPendingPassword(variables.password)
        setTenantMatches(data.choose_tenant)
        setStep('org-picker')
        return
      }
      setPendingPassword('')
      setDebugCode(data.debug_code ?? null)
      // Belt-and-suspenders against the "prefilled code" report -- genuinely
      // blank on every entry into this step, not whatever a previous
      // attempt (or aggressive browser autofill) left behind.
      codeForm.reset({ code: '' })
      setStep('mfa')
    },
  })

  const resendMutation = useMutation({ mutationFn: () => resendVerification(email) })

  const verifyMutation = useMutation({
    mutationFn: (code: string) => verifyMfa(code),
    onSuccess: async () => {
      await refresh()
      navigate('/', { replace: true })
    },
  })

  function submitEmail(values: EmailForm) {
    setEmail(values.email)
    // A remembered organization is sent along; otherwise the server works it out from the
    // password (ADR-216), so nothing about the address is looked up at this step.
    setResolvedTenant(readRememberedTenant(values.email))
    loginMutation.reset()
    setStep('password')
  }

  function pickTenant(match: TenantMatch) {
    const tenant = { tenantId: match.tenant_id, tenantName: match.tenant_name }
    setResolvedTenant(tenant)
    rememberTenant(email, tenant)
    loginMutation.mutate({ tenant_id: match.tenant_id, email, password: pendingPassword })
  }

  function switchOrganization() {
    forgetRememberedTenant(email)
    setResolvedTenant(null)
    loginMutation.reset()
    passwordForm.reset({ password: '' })
  }

  function backToEmail() {
    setStep('email')
    setPendingPassword('')
    loginMutation.reset()
    passwordForm.reset({ password: '' })
  }

  const credentialsError =
    loginMutation.error instanceof ApiError ? loginMutation.error.message : null
  const needsVerification =
    loginMutation.error instanceof ApiError && loginMutation.error.code === 'email_not_verified'
  const codeError = verifyMutation.error instanceof ApiError ? verifyMutation.error.message : null

  return (
    <main id="main-content" className="qth-auth-bg flex min-h-svh flex-col items-center justify-center p-4">
      <div className="mb-5 flex flex-col items-center gap-1 text-center">
        <BrandMark className="size-12" />
        <p className="text-sm font-medium text-[var(--muted-foreground)]">Quality you can verify.</p>
      </div>
      <Card className="qth-auth-card w-full max-w-sm">
        <CardHeader>
          <CardTitle as="h1" className="text-base text-[var(--foreground)]">
            Q-Vera
          </CardTitle>
          <p className="text-sm text-[var(--muted-foreground)]">
            {step === 'email' && 'Sign in to your organization'}
            {step === 'org-picker' && 'Choose your organization'}
            {step === 'password' && 'Enter your password'}
            {step === 'mfa' && 'Enter your verification code'}
          </p>
        </CardHeader>
        <CardContent>
          {step === 'email' && (
            <form
              className="flex flex-col gap-4"
              onSubmit={emailForm.handleSubmit(submitEmail)}
            >
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="email">Email</Label>
                <Input
                  id="email"
                  type="email"
                  inputMode="email"
                  autoComplete="username"
                  autoCapitalize="off"
                  autoCorrect="off"
                  spellCheck={false}
                  autoFocus
                  aria-invalid={emailForm.formState.errors.email ? true : undefined}
                  aria-describedby={emailForm.formState.errors.email ? 'email-error' : undefined}
                  {...emailForm.register('email')}
                />
                {emailForm.formState.errors.email && (
                  <p id="email-error" role="alert" className="text-xs text-[var(--destructive)]">
                    {emailForm.formState.errors.email.message}
                  </p>
                )}
              </div>
              <Button type="submit">Continue to password</Button>
            </form>
          )}

          {step === 'org-picker' && (
            <div className="flex flex-col gap-3">
              <p className="text-xs text-[var(--muted-foreground)]">
                Your details match more than one organization. Choose which one to sign in to.
              </p>
              {tenantMatches.map((match) => (
                <Button
                  key={match.tenant_id}
                  type="button"
                  variant="outline"
                  className="justify-start"
                  onClick={() => pickTenant(match)}
                >
                  {match.tenant_name}
                </Button>
              ))}
              <Button type="button" variant="ghost" onClick={backToEmail}>
                Back
              </Button>
              <FormError>{credentialsError}</FormError>
            </div>
          )}

          {step === 'password' && (
            <form
              className="flex flex-col gap-4"
              onSubmit={passwordForm.handleSubmit((values) =>
                loginMutation.mutate({
                  ...(resolvedTenant ? { tenant_id: resolvedTenant.tenantId } : {}),
                  email,
                  password: values.password,
                })
              )}
            >
              <p className="text-xs text-[var(--muted-foreground)]">
                {resolvedTenant ? (
                  <>
                    Signing in to <span className="font-medium">{resolvedTenant.tenantName}</span> as{' '}
                    {email}.{' '}
                    <button
                      type="button"
                      className="underline hover:text-[var(--foreground)]"
                      onClick={switchOrganization}
                    >
                      Not you? Switch organization
                    </button>
                  </>
                ) : (
                  <>Signing in as {email}.</>
                )}
              </p>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="password">Password</Label>
                <PasswordInput
                  id="password"
                  autoComplete="current-password"
                  autoFocus
                  {...passwordForm.register('password')}
                />
              </div>
              <FormError>{credentialsError}</FormError>
              {needsVerification && (
                <p className="text-xs text-[var(--muted-foreground)]">
                  {resendMutation.isSuccess ? (
                    'If that address needs confirming, a new link is on its way.'
                  ) : (
                    <button
                      type="button"
                      className="underline hover:text-[var(--foreground)]"
                      onClick={() => resendMutation.mutate()}
                    >
                      Send the confirmation link again
                    </button>
                  )}
                </p>
              )}
              <Button type="submit" loading={loginMutation.isPending}>
                {loginMutation.isPending ? 'Signing in…' : 'Sign in'}
              </Button>
              <p className="text-center text-xs">
                <Link to="/forgot-password" className="underline hover:text-[var(--foreground)]">
                  Forgot your password?
                </Link>
              </p>
              <Button type="button" variant="ghost" onClick={backToEmail}>
                Back
              </Button>
            </form>
          )}

          {step === 'mfa' && (
            <form
              className="flex flex-col gap-4"
              onSubmit={codeForm.handleSubmit((values) => verifyMutation.mutate(values.code))}
            >
              {debugCode && (
                <p className="rounded-[var(--radius-control)] bg-[var(--muted)] p-2 text-xs text-[var(--muted-foreground)]">
                  Dev mode code: <span className="font-mono">{debugCode}</span>
                </p>
              )}
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="code">Verification code</Label>
                <Input
                  id="code"
                  inputMode="numeric"
                  maxLength={6}
                  autoComplete="one-time-code"
                  autoCorrect="off"
                  autoCapitalize="off"
                  spellCheck={false}
                  {...codeForm.register('code')}
                />
                {codeForm.formState.errors.code && (
                  <p className="text-xs text-[var(--destructive)]">{codeForm.formState.errors.code.message}</p>
                )}
              </div>
              <FormError>{codeError}</FormError>
              <Button type="submit" disabled={verifyMutation.isPending}>
                {verifyMutation.isPending ? 'Verifying…' : 'Verify'}
              </Button>
              <Button
                type="button"
                variant="ghost"
                onClick={() => {
                  codeForm.reset({ code: '' })
                  setStep('email')
                }}
              >
                Back
              </Button>
            </form>
          )}
        </CardContent>
      </Card>
      <p className="mt-4 text-center text-xs text-[var(--muted-foreground)]">
        New here?{' '}
        <a href="/signup" className="underline hover:text-[var(--foreground)]">
          Start a free trial
        </a>
      </p>
      <p className="mt-2 text-center text-xs text-[var(--muted-foreground)]">
        <a href="/platform-admin" className="hover:text-[var(--foreground)]">
          Platform Administrator sign-in
        </a>
      </p>
    </main>
  )
}
