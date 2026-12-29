import { useQuery } from '@tanstack/react-query'

import { checkCondition } from '@/api/aiKnowledge'
import { FormField } from '@/components/ui/form-field'
import { Textarea } from '@/components/ui/textarea'

import { parseJson, useDebounced } from './ruleHelpers'

// Shared by the insurance rules (ADR-230) and premium plans (ADR-232) screens: both have
// versions with the same maker-checker lifecycle and JSON conditions.

export function ConditionField({
  id,
  label,
  helper,
  value,
  onChange,
  required,
}: {
  id: string
  label: string
  helper: string
  value: string
  onChange: (text: string) => void
  required?: boolean
}) {
  const parsed = parseJson(value)
  const debounced = useDebounced(value)
  const debouncedParsed = parseJson(debounced)
  const check = useQuery({
    queryKey: ['ai-rule-condition-check', debounced],
    queryFn: () => checkCondition(debouncedParsed.value),
    enabled: !!debounced.trim() && !debouncedParsed.error,
  })
  const error = parsed.error ?? (check.data && !check.data.valid ? `${check.data.error} (at ${check.data.path})` : undefined)
  return (
    <FormField id={id} label={label} required={required} error={error} helper={helper}>
      {(field) => (
        <div className="flex flex-col gap-1">
          <Textarea {...field} rows={6} className="font-mono text-xs" value={value} onChange={(e) => onChange(e.target.value)} />
          {check.data?.valid && !parsed.error && (
            <p className="rounded-[var(--radius-control)] bg-[var(--muted)] p-2 font-mono text-xs" data-testid={`${id}-reads`}>
              Reads: {check.data.text}
            </p>
          )}
        </div>
      )}
    </FormField>
  )
}
