import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { ApiError } from '@/api/client'
import { getBranding, updateBranding, uploadLogo, useLogoUrl, type TenantBranding } from '@/api/settings'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useToast } from '@/lib/toast'
import { FormError } from '@/components/ui/form-field'

// Tier 4 / ADR-054: tenant branding (PV-11.4) -- reuses this same
// settings mechanism and Tier 1's storage abstraction for the logo.
export function BrandingCard() {
  const brandingQuery = useQuery({ queryKey: ['branding'], queryFn: getBranding })
  const forbidden = brandingQuery.error instanceof ApiError && brandingQuery.error.code === 'forbidden'
  if (forbidden || brandingQuery.isLoading || !brandingQuery.data) return null
  return <BrandingForm initial={brandingQuery.data} />
}

export function BrandingForm({ initial }: { initial: TenantBranding }) {
  const queryClient = useQueryClient()
  const [displayName, setDisplayName] = useState(initial.display_name ?? '')
  const [primaryColor, setPrimaryColor] = useState(initial.primary_color ?? '')
  const { show: showToast } = useToast()
  const logoUrl = useLogoUrl()

  const [logoFile, setLogoFile] = useState<File | null>(null)
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)

  // Local preview of the chosen file, shown before anything is submitted.
  useEffect(() => {
    if (!logoFile) {
      setPreviewUrl(null)
      return
    }
    const url = URL.createObjectURL(logoFile)
    setPreviewUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [logoFile])

  const canRename = initial.can_rename === true

  const saveMutation = useMutation({
    // A locked name is never sent, so saving the colour cannot trip the server-side rename check.
    mutationFn: async () => {
      if (logoFile) await uploadLogo(logoFile)
      return updateBranding({ ...(canRename ? { display_name: displayName } : {}), primary_color: primaryColor })
    },
    onSuccess: (data) => {
      queryClient.setQueryData(['branding'], data)
      setLogoFile(null)
      showToast('success', 'Branding saved')
    },
    // No onError toast -- `serverError` below already renders this inline.
  })

  const serverError =
    saveMutation.error instanceof ApiError ? saveMutation.error.message : null

  return (
    <Card>
      <CardHeader>
        <CardTitle>Branding</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-sm flex-col gap-3 text-sm">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="brand-name">Display Name</Label>
            <Input
              id="brand-name"
              value={displayName}
              disabled={!canRename}
              aria-describedby="brand-name-help"
              placeholder="Q-Vera"
              onChange={(e) => setDisplayName(e.target.value)}
            />
            <p id="brand-name-help" className="text-xs text-[var(--muted-foreground)]">
              {canRename
                ? 'Shown in the sidebar instead of Q-Vera.'
                : 'The application name is set by the platform. Ask a platform administrator to allow renaming for your organization.'}
            </p>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="brand-color">Primary Color</Label>
            <Input
              id="brand-color"
              type="color"
              className="h-9 w-16 p-1"
              value={primaryColor || '#1a2b3c'}
              onChange={(e) => setPrimaryColor(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="brand-logo">Logo</Label>
            {previewUrl ? (
              <img src={previewUrl} alt="New logo preview" height={40} className="h-10 w-auto object-contain" />
            ) : (
              initial.has_logo && (
                <img src={logoUrl} alt="Organization logo" height={40} decoding="async" className="h-10 w-auto" />
              )
            )}
            <input
              id="brand-logo"
              type="file"
              className="block h-11 w-full cursor-pointer text-sm file:mr-3 file:h-9 file:cursor-pointer file:rounded-[var(--radius-control)] file:border file:border-input file:bg-transparent file:px-3 file:text-sm"
              accept="image/png,image/jpeg,image/svg+xml,image/webp"
              onChange={(e) => {
                setLogoFile(e.target.files?.[0] ?? null)
              }}
            />
            {logoFile && (
              <p className="text-xs text-[var(--muted-foreground)]">Click Save Branding to apply this logo.</p>
            )}
          </div>
          <FormError>{serverError}</FormError>
          <div className="flex items-center gap-3">
            <Button type="button" size="sm" disabled={saveMutation.isPending} onClick={() => saveMutation.mutate()}>
              {saveMutation.isPending ? 'Saving…' : 'Save Branding'}
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  )
}
