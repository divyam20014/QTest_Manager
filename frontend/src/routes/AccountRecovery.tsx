import { useEffect, useState, type ReactNode } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router-dom'

import { forgotPassword, resetPassword, verifyEmail } from '@/api/auth'
import { ApiError } from '@/api/client'
import { Button } from '@/components/ui/button'
import { BrandMark } from '@/components/BrandMark'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { FormError } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { PasswordInput, PasswordStrengthMeter } from '@/components/ui/password-input'

// ADR-216: public pages behind the emailed single-use links. The token in the URL is the only
// credential; none of these pages say anything about which addresses have accounts.

function AuthCard({ title, subtitle, children }: { title: string; subtitle?: string; children: ReactNode }) {
  return (
    <main id="main-content" className="qth-auth-bg flex min-h-svh items-center justify-center p-4">
      <Card className="qth-auth-card w-full max-w-sm">
        <CardHeader>
          <BrandMark className="mb-1 size-9" />
          <CardTitle as="h1" className="text-base text-[var(--foreground)]">
            {title}
          </CardTitle>
          {subtitle && <p className="text-sm text-[var(--muted-foreground)]">{subtitle}</p>}
        </CardHeader>
        <CardContent>{children}</CardContent>
      </Card>
    </main>
  )
}

function BackToSignIn() {
  return (
    <p className="mt-2 text-center text-xs">
      <Link to="/login" className="underline hover:text-[var(--foreground)]">
        Back to sign in
      </Link>
    </p>
  )
}

export function ForgotPassword() {
  const [email, setEmail] = useState('')
  const mutation = useMutation({ mutationFn: () => forgotPassword(email) })

  return (
    <AuthCard title="Reset your password" subtitle="Enter the email address you sign in with.">
      {mutation.isSuccess ? (
        <p className="text-sm text-[var(--foreground)]">
          If an account uses that address, a reset link is on its way. It works once and expires in 30
          minutes.
        </p>
      ) : (
        <form
          className="flex flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            mutation.mutate()
          }}
        >
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="forgot-email">Email</Label>
            <Input
              id="forgot-email"
              type="email"
              inputMode="email"
              autoComplete="username"
              autoCapitalize="off"
              spellCheck={false}
              autoFocus
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>
          <FormError>
            {mutation.error instanceof ApiError ? mutation.error.message : null}
          </FormError>
          <Button type="submit" loading={mutation.isPending}>
            {mutation.isPending ? 'Sending…' : 'Send reset link'}
          </Button>
        </form>
      )}
      <BackToSignIn />
    </AuthCard>
  )
}

export function ResetPassword() {
  const { token } = useParams<{ token: string }>()
  const navigate = useNavigate()
  const [password, setPassword] = useState('')
  const mutation = useMutation({ mutationFn: () => resetPassword(token ?? '', password) })

  useEffect(() => {
    if (!mutation.isSuccess) return
    const timer = setTimeout(() => navigate('/login', { replace: true }), 1800)
    return () => clearTimeout(timer)
  }, [mutation.isSuccess, navigate])

  const error = mutation.error instanceof ApiError ? mutation.error : null
  const fieldError = error?.fields?.new_password

  return (
    <AuthCard title="Choose a new password">
      {mutation.isSuccess ? (
        <p className="text-sm text-[var(--status-good)]">Password changed. Redirecting to sign in…</p>
      ) : (
        <form
          className="flex flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            mutation.mutate()
          }}
        >
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="reset-password">New password</Label>
            <PasswordInput
              id="reset-password"
              autoComplete="new-password"
              autoFocus
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            <p className="text-xs text-[var(--muted-foreground)]">
              At least 12 characters, with an uppercase letter, a lowercase letter, and a digit.
            </p>
            <PasswordStrengthMeter value={password} />
          </div>
          <FormError>{fieldError ?? error?.message}</FormError>
          <Button type="submit" loading={mutation.isPending} disabled={!token}>
            {mutation.isPending ? 'Saving…' : 'Change password'}
          </Button>
        </form>
      )}
      {error && (
        <p className="mt-2 text-center text-xs">
          <Link to="/forgot-password" className="underline hover:text-[var(--foreground)]">
            Request a new link
          </Link>
        </p>
      )}
      <BackToSignIn />
    </AuthCard>
  )
}

export function VerifyEmail() {
  const { token } = useParams<{ token: string }>()
  const mutation = useMutation({ mutationFn: () => verifyEmail(token ?? '') })
  const { mutate } = mutation

  useEffect(() => {
    if (token) mutate()
  }, [token, mutate])

  const error = mutation.error instanceof ApiError ? mutation.error.message : null

  return (
    <AuthCard title="Confirm your email">
      {mutation.isSuccess && (
        <p className="text-sm text-[var(--status-good)]">
          Email confirmed. You can sign in now.
        </p>
      )}
      {mutation.isPending && <p className="text-sm text-[var(--muted-foreground)]">Confirming…</p>}
      <FormError>{error}</FormError>
      {error && (
        <p className="mt-2 text-xs text-[var(--muted-foreground)]">
          Sign in to request a new confirmation link.
        </p>
      )}
      <BackToSignIn />
    </AuthCard>
  )
}
