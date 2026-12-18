import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'

import { ApiError } from '@/api/client'
import { createModule, deleteModule, type TestModule } from '@/api/modules'
import { type Project } from '@/api/projects'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { useConfirm } from '@/components/ui/useConfirm'
import { useToast } from '@/lib/toast'

export function ManageModulesDialog({
  open,
  onClose,
  projectId,
  modules,
}: {
  open: boolean
  onClose: () => void
  projectId?: string
  modules: TestModule[]
}) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()
  const [newModuleName, setNewModuleName] = useState('')
  const createModuleMutation = useMutation({
    mutationFn: () => createModule(projectId!, { name: newModuleName }),
    onSuccess: () => {
      setNewModuleName('')
      queryClient.invalidateQueries({ queryKey: ['test-modules', projectId] })
    },
    onError: (err) => showToast('error', err instanceof ApiError ? err.message : 'Could not create module'),
  })

  const deleteModuleMutation = useMutation({
    mutationFn: (id: string) => deleteModule(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['test-modules', projectId] })
      queryClient.invalidateQueries({ queryKey: ['test-cases'] })
      showToast('success', 'Module deleted')
    },
    onError: (err) => showToast('error', err instanceof ApiError ? err.message : 'Could not delete that module'),
  })

  return (
    <>
      <Dialog open={open} onClose={onClose} title="Manage Modules">
        <div className="flex flex-col gap-3 text-sm">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="new-module-name">New module name</Label>
            <div className="flex gap-2">
              <Input id="new-module-name" value={newModuleName} onChange={(e) => setNewModuleName(e.target.value)} />
              <Button
                size="sm"
                disabled={createModuleMutation.isPending || newModuleName.trim().length === 0}
                onClick={() => createModuleMutation.mutate()}
              >
                Add
              </Button>
            </div>
          </div>
          <ul className="flex flex-col gap-1">
            {modules.length === 0 && <li className="text-xs text-[var(--muted-foreground)]">No modules yet.</li>}
            {modules.map((m) => (
              <li key={m.id} className="flex items-center justify-between rounded-[var(--radius-control)] border border-[var(--border)] px-3 py-2">
                <span>
                  {m.name}{' '}
                  <span className="text-xs text-[var(--muted-foreground)]">
                    ({m.test_case_count} test case{m.test_case_count === 1 ? '' : 's'})
                  </span>
                </span>
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={deleteModuleMutation.isPending}
                  onClick={() =>
                    ask({
                      title: `Delete module “${m.name}”?`,
                      description: `The module is deleted. Its ${m.test_case_count} test case${m.test_case_count === 1 ? '' : 's'} are not deleted, but they lose this module grouping.`,
                      confirmLabel: 'Delete module',
                      run: () => deleteModuleMutation.mutateAsync(m.id),
                    })
                  }
                >
                  Delete
                </Button>
              </li>
            ))}
          </ul>
        </div>
      </Dialog>
      {confirmDialog}
    </>
  )
}

export function PickProjectDialog({
  open,
  onClose,
  projects,
  value,
  onChange,
}: {
  open: boolean
  onClose: () => void
  projects: Project[]
  value: string
  onChange: (id: string) => void
}) {
  const navigate = useNavigate()
  return (
      <Dialog open={open} onClose={onClose} title="New Test Case">
        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault()
            if (value) navigate(`/projects/${value}/test-cases/new`)
          }}
        >
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="create-project" required>
              Project
            </Label>
            <Select id="create-project" required value={value} onChange={(e) => onChange(e.target.value)}>
              <option value="" disabled>
                Select a project…
              </option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </Select>
          </div>
          <p className="text-sm text-[var(--muted-foreground)]">The test case form opens for that project.</p>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => onClose()}>
              Cancel
            </Button>
            <Button type="submit" disabled={!value}>
              Continue
            </Button>
          </div>
        </form>
      </Dialog>
  )
}
