import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'

import { changePassword, logout } from '@/api/auth'
import { ApiError } from '@/api/client'
import { Button } from '@/components/ui/button'
import { BrandMark } from '@/components/BrandMark'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { FormError } from '@/components/ui/form-field'
import { Label } from '@/components/ui/label'
import { PasswordInput, PasswordStrengthMeter } from '@/components/ui/password-input'
import { useAuth } from '@/lib/auth'

// ADR-216: shown in place of the app while the signed-in user must replace a password an admin
// set. The server refuses every other request until this succeeds, so nothing else would work.
export function ForcePasswordChange() {
  const { refresh } = useAuth()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')

  const change = useMutation({
    mutationFn: () => changePassword(current, next),
    onSuccess: () => refresh(),
  })
  const signOut = useMutation({
    mutationFn: logout,
    onSuccess: () => window.location.assign('/login'),
  })

  const error = change.error instanceof ApiError ? change.error : null

  return (
    <main id="main-content" className="qth-auth-bg flex min-h-svh items-center justify-center p-4">
      <Card className="qth-auth-card w-full max-w-sm">
        <CardHeader>
          <BrandMark className="mb-1 size-9" />
          <CardTitle as="h1" className="text-base text-[var(--foreground)]">
            Choose a new password
          </CardTitle>
          <p className="text-sm text-[var(--muted-foreground)]">
            An administrator set your current password. Replace it with one only you know to continue.
          </p>
        </CardHeader>
        <CardContent>
          <form
            className="flex flex-col gap-4"
            onSubmit={(e) => {
              e.preventDefault()
              change.mutate()
            }}
          >
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="force-current">Current (temporary) password</Label>
              <PasswordInput
                id="force-current"
                autoComplete="current-password"
                autoFocus
                value={current}
                onChange={(e) => setCurrent(e.target.value)}
              />
              <FormError>{error?.fields?.current_password}</FormError>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="force-new">New password</Label>
              <PasswordInput
                id="force-new"
                autoComplete="new-password"
                value={next}
                onChange={(e) => setNext(e.target.value)}
              />
              <p className="text-xs text-[var(--muted-foreground)]">
                At least 12 characters, with an uppercase letter, a lowercase letter, and a digit.
              </p>
              <PasswordStrengthMeter value={next} />
              <FormError>{error?.fields?.new_password}</FormError>
            </div>
            <FormError>{error && !error.fields ? error.message : null}</FormError>
            <Button type="submit" loading={change.isPending}>
              {change.isPending ? 'Saving…' : 'Change password'}
            </Button>
            <Button type="button" variant="ghost" onClick={() => signOut.mutate()}>
              Sign out
            </Button>
          </form>
        </CardContent>
      </Card>
    </main>
  )
}
