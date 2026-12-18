import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import {
  createCustomFieldDefinition,
  createFieldOption,
  deleteCustomFieldDefinition,
  deleteFieldOption,
  listCustomFieldDefinitions,
  listFieldOptions,
  listStatusLabels,
  setStatusLabel,
  type CustomFieldEntityType,
  type CustomFieldType,
  type FieldKey,
} from '@/api/fieldCustomization'
import { LoadingBlock } from '@/components/ui/skeleton'
import { ErrorState } from '@/components/ui/empty-state'
import { ApiError } from '@/api/client'
import { Button } from '@/components/ui/button'
import { useConfirm } from '@/components/ui/useConfirm'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Label } from '@/components/ui/label'
import { useToast } from '@/lib/toast'
import { FormError } from '@/components/ui/form-field'

// Tier 5 / ADR-055: severity/priority are tenant-configurable value sets
// (not a fixed enum any more) -- status, by contrast, gets only the
// display-label overlay below, never a value-set conversion.
export function FieldOptionsCard({ fieldKey, title }: { fieldKey: FieldKey; title: string }) {
  const queryClient = useQueryClient()
  const optionsQuery = useQuery({
    queryKey: ['field-options', fieldKey],
    queryFn: () => listFieldOptions(fieldKey),
  })
  const forbidden = optionsQuery.error instanceof ApiError && optionsQuery.error.code === 'forbidden'
  const [code, setCode] = useState('')
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()

  const createMutation = useMutation({
    mutationFn: () => createFieldOption({ field_key: fieldKey, code, label: code }),
    onSuccess: () => {
      setCode('')
      queryClient.invalidateQueries({ queryKey: ['field-options', fieldKey] })
      showToast('success', `"${title}" option added`)
    },
    // No onError toast -- `serverError` below already renders this inline.
  })
  const deleteMutation = useMutation({
    mutationFn: deleteFieldOption,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['field-options', fieldKey] })
      showToast('success', `"${title}" option removed`)
    },
    // No onError toast -- `serverError` below already renders this inline.
  })

  if (forbidden) return null

  const serverError =
    (createMutation.error ?? deleteMutation.error) instanceof ApiError
      ? ((createMutation.error ?? deleteMutation.error) as ApiError).message
      : null

  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-sm flex-col gap-3 text-sm">
          {confirmDialog}
          {optionsQuery.isError && <ErrorState error={optionsQuery.error} onRetry={() => optionsQuery.refetch()} />}
          {optionsQuery.isLoading && <LoadingBlock label="Loading options" />}
          <ul className="flex flex-col gap-1.5">
            {optionsQuery.data?.map((option) => (
              <li
                key={option.id}
                className="flex items-center justify-between rounded-[var(--radius-card)] border border-[var(--border)] px-2 py-1"
              >
                <span>{option.label}</span>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={deleteMutation.isPending}
                  onClick={() =>
                    ask({
                      title: `Remove option “${option.label}”?`,
                      description: `It will no longer be offered for ${title.toLowerCase()}. Existing records that already use it are not changed.`,
                      confirmLabel: 'Remove option',
                      run: () => deleteMutation.mutateAsync(option.id),
                    })
                  }
                >
                  Remove
                </Button>
              </li>
            ))}
          </ul>
          <div className="flex items-center gap-2">
            <Input
              placeholder="New option name"
              aria-label="New option name"
              value={code}
              onChange={(e) => setCode(e.target.value)}
            />
            <Button
              type="button"
              size="sm"
              disabled={!code || createMutation.isPending}
              onClick={() => createMutation.mutate()}
            >
              Add
            </Button>
          </div>
          <FormError>{serverError}</FormError>
        </div>
      </CardContent>
    </Card>
  )
}

// Tier 5 / ADR-055: additive display-label overlay only -- the fixed
// status codes and their transition logic are never touched here.
export function StatusLabelsCard({
  entityType,
  title,
}: {
  entityType: 'test_case' | 'defect'
  title: string
}) {
  const queryClient = useQueryClient()
  const labelsQuery = useQuery({
    queryKey: ['status-labels', entityType],
    queryFn: () => listStatusLabels(entityType),
  })
  const forbidden = labelsQuery.error instanceof ApiError && labelsQuery.error.code === 'forbidden'
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const { show: showToast } = useToast()

  const saveMutation = useMutation({
    mutationFn: (statusCode: string) => setStatusLabel(entityType, statusCode, drafts[statusCode] ?? null),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['status-labels', entityType] })
      showToast('success', 'Status label saved')
    },
    onError: () => showToast('error', 'Could not save that status label'),
  })

  if (forbidden) return null

  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-sm flex-col gap-2 text-sm">
          {labelsQuery.isError && <ErrorState error={labelsQuery.error} onRetry={() => labelsQuery.refetch()} />}
          {labelsQuery.isLoading && <LoadingBlock label="Loading status labels" />}
          {labelsQuery.data?.map((entry) => (
            <div key={entry.status_code} className="flex items-center gap-2">
              <span className="w-32 shrink-0 text-xs text-[var(--muted-foreground)]">
                {entry.status_code}
              </span>
              <Input
                aria-label={`Label for ${entry.status_code}`}
                value={drafts[entry.status_code] ?? entry.label}
                onChange={(e) =>
                  setDrafts((prev) => ({ ...prev, [entry.status_code]: e.target.value }))
                }
              />
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={saveMutation.isPending}
                onClick={() => saveMutation.mutate(entry.status_code)}
              >
                Save
              </Button>
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  )
}

export const CUSTOM_FIELD_TYPES: CustomFieldType[] = [
  'text',
  'number',
  'boolean',
  'date',
  'select',
  'multi_select',
]

// Tier 5 / ADR-055: tenant-defined custom fields. Values are read inline
// on the owning entity's own GET response and written through a dedicated
// endpoint -- there is no value-editing UI here, only field definitions.
export function CustomFieldsCard({
  entityType,
  title,
}: {
  entityType: CustomFieldEntityType
  title: string
}) {
  const queryClient = useQueryClient()
  const definitionsQuery = useQuery({
    queryKey: ['custom-field-definitions', entityType],
    queryFn: () => listCustomFieldDefinitions(entityType),
  })
  const forbidden =
    definitionsQuery.error instanceof ApiError && definitionsQuery.error.code === 'forbidden'

  const [fieldKey, setFieldKey] = useState('')
  const [label, setLabel] = useState('')
  const [fieldType, setFieldType] = useState<CustomFieldType>('text')
  const [optionsText, setOptionsText] = useState('')
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()

  const createMutation = useMutation({
    mutationFn: () =>
      createCustomFieldDefinition({
        entity_type: entityType,
        field_key: fieldKey,
        label,
        field_type: fieldType,
        options:
          fieldType === 'select' || fieldType === 'multi_select'
            ? optionsText
                .split(',')
                .map((o) => o.trim())
                .filter(Boolean)
            : undefined,
      }),
    onSuccess: () => {
      setFieldKey('')
      setLabel('')
      setOptionsText('')
      queryClient.invalidateQueries({ queryKey: ['custom-field-definitions', entityType] })
      showToast('success', 'Custom field added')
    },
    // No onError toast -- `serverError` below already renders this inline.
  })
  const deleteMutation = useMutation({
    mutationFn: deleteCustomFieldDefinition,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['custom-field-definitions', entityType] })
      showToast('success', 'Custom field removed')
    },
    // No onError toast -- `serverError` below already renders this inline.
  })

  if (forbidden) return null

  const serverError =
    (createMutation.error ?? deleteMutation.error) instanceof ApiError
      ? ((createMutation.error ?? deleteMutation.error) as ApiError).message
      : null

  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-md flex-col gap-3 text-sm">
          {confirmDialog}
          {definitionsQuery.isError && <ErrorState error={definitionsQuery.error} onRetry={() => definitionsQuery.refetch()} />}
          {definitionsQuery.isLoading && <LoadingBlock label="Loading custom fields" />}
          <ul className="flex flex-col gap-1.5">
            {definitionsQuery.data?.map((def) => (
              <li
                key={def.id}
                className="flex items-center justify-between rounded-[var(--radius-card)] border border-[var(--border)] px-2 py-1"
              >
                <span>
                  {def.label} <span className="text-xs text-[var(--muted-foreground)]">({def.field_type}{def.required ? ', required' : ''})</span>
                </span>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={deleteMutation.isPending}
                  onClick={() =>
                    ask({
                      title: `Remove custom field “${def.label}”?`,
                      description:
                        'The field definition is removed, and the values people entered for it on existing records are no longer shown. This cannot be undone.',
                      confirmLabel: 'Remove field',
                      run: () => deleteMutation.mutateAsync(def.id),
                    })
                  }
                >
                  Remove
                </Button>
              </li>
            ))}
          </ul>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${entityType}-field-key`}>Field Key (lowercase, no spaces)</Label>
            <Input
              id={`${entityType}-field-key`}
              value={fieldKey}
              onChange={(e) => setFieldKey(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${entityType}-field-label`}>Label</Label>
            <Input
              id={`${entityType}-field-label`}
              value={label}
              onChange={(e) => setLabel(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${entityType}-field-type`}>Type</Label>
            <Select
              id={`${entityType}-field-type`}
              value={fieldType}
              onChange={(e) => setFieldType(e.target.value as CustomFieldType)}
            >
              {CUSTOM_FIELD_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </Select>
          </div>
          {(fieldType === 'select' || fieldType === 'multi_select') && (
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={`${entityType}-field-options`}>Options (comma-separated)</Label>
              <Input
                id={`${entityType}-field-options`}
                value={optionsText}
                onChange={(e) => setOptionsText(e.target.value)}
              />
            </div>
          )}
          <FormError>{serverError}</FormError>
          <Button
            type="button"
            size="sm"
            disabled={!fieldKey || !label || createMutation.isPending}
            onClick={() => createMutation.mutate()}
          >
            Add Field
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}
