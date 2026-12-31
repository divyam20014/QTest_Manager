import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { ApiError } from '@/api/client'
import { createModule } from '@/api/modules'
import { Button } from '@/components/ui/button'
import { FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { MODULE_LEVELS, childModules, modulePathIds, type ModuleNode } from '@/lib/testCaseForm'
import { useToast } from '@/lib/toast'

/** Module / Sub-module / Feature: one select per level of the project's module tree; the deepest choice is saved. */
export function ModulePicker({
  modules,
  value,
  onChange,
  error,
  projectId,
  loading,
}: {
  modules: ModuleNode[]
  value: string
  onChange: (id: string) => void
  error?: string
  projectId: string
  loading: boolean
}) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [newName, setNewName] = useState('')
  const path = value ? modulePathIds(modules, value) : []
  const levels: { parent: string | null; options: ModuleNode[] }[] = []
  let parent: string | null = null
  for (let i = 0; i <= path.length; i++) {
    const options = childModules(modules, parent)
    if (options.length === 0) break
    levels.push({ parent, options })
    parent = path[i] ?? null
    if (!parent) break
  }
  const addRoot = useMutation({
    mutationFn: () => createModule(projectId, { name: newName.trim() }),
    onSuccess: (created) => {
      setNewName('')
      queryClient.invalidateQueries({ queryKey: ['test-modules', projectId] })
      onChange(created.id)
      showToast('success', `Module "${created.name}" created`)
    },
    onError: (err) => showToast('error', err instanceof ApiError ? err.message : 'Could not create the module'),
  })

  if (!loading && modules.length === 0) {
    return (
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="tc-new-module" required>
          Module
        </Label>
        <p className="text-xs text-[var(--muted-foreground)]">This project has no modules yet. Add the first one here; a module is needed to submit a test case for review.</p>
        <div className="flex gap-2">
          <Input id="tc-new-module" value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="Module name" />
          <Button type="button" variant="outline" disabled={!newName.trim() || addRoot.isPending} onClick={() => addRoot.mutate()}>
            Add module
          </Button>
        </div>
        {error && <p role="alert" className="text-xs text-[var(--destructive)]">{error}</p>}
      </div>
    )
  }

  return (
    <fieldset className="flex flex-col gap-1.5">
      <legend className="sr-only">Module, sub-module and feature</legend>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {levels.map((level, i) => {
          const name = MODULE_LEVELS[i] ?? `Level ${i + 1}`
          const id = `tc-module-${i}`
          return (
            <FormField
              key={`${level.parent}-${i}`}
              id={id}
              label={name}
              required={i === 0}
              error={i === 0 ? error : undefined}
            >
              {(f) => (
                <Select
                  {...f}
                  value={path[i] ?? ''}
                  onChange={(e) => onChange(e.target.value || (i > 0 ? path[i - 1] : ''))}
                >
                  <option value="">{i === 0 ? 'Select a module…' : `No ${name.toLowerCase()}`}</option>
                  {level.options.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name}
                    </option>
                  ))}
                </Select>
              )}
            </FormField>
          )
        })}
      </div>
    </fieldset>
  )
}
