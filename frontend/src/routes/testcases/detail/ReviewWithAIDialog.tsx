import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'

import { reviewTestCase } from '@/api/ai'
import { ApiError } from '@/api/client'
import { AIProgressNote, AIWarnings } from '@/components/ai/AIProgressNote'
import {} from '@/routes/defects/DefectActionDialogs'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { FormError } from '@/components/ui/form-field'
import { CATEGORY_LABEL } from '@/routes/testcases/detail/detailShared'

export function ReviewWithAIDialog({ open, onClose, testCaseId }: { open: boolean; onClose: () => void; testCaseId: string }) {
  const [progress, setProgress] = useState<string | null>(null)
  const reviewMutation = useMutation({
    mutationFn: () => reviewTestCase(testCaseId, { onProgress: (e) => setProgress(e.progress) }),
  })

  const serverError = reviewMutation.error instanceof ApiError ? reviewMutation.error.message : null
  const result = reviewMutation.data

  return (
    <Dialog
      open={open}
      onClose={() => {
        reviewMutation.reset()
        onClose()
      }}
      title="Review Test Case with AI"
    >
      <div className="flex flex-col gap-3 text-sm">
        <p className="text-xs text-[var(--muted-foreground)]">
          Checks this test case's title, description, and steps for clarity, missing steps, and ambiguous expected
          results. This only surfaces suggestions — nothing here is applied to the test case automatically; you decide
          what to change.
        </p>
        <FormError>{serverError}</FormError>
        <AIProgressNote pending={reviewMutation.isPending} progress={progress} />
        {result && (
          <div className="flex flex-col gap-2">
            <AIWarnings warnings={result.warnings} />
            {result.suggestions.length === 0 ? (
              <p className="text-xs text-[var(--status-good)]">No issues found.</p>
            ) : (
              <ul className="flex flex-col gap-2">
                {result.suggestions.map((s, i) => (
                  <li key={i} className="rounded-[var(--radius-control)] border border-[var(--border)] p-2 text-xs">
                    <Badge tone="neutral">{CATEGORY_LABEL[s.category] ?? s.category}</Badge>
                    <p className="mt-1">{s.message}</p>
                  </li>
                ))}
              </ul>
            )}
            <p className="text-xs text-[var(--muted-foreground)]">{result.total_tokens} tokens used.</p>
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" size="sm" onClick={onClose}>
            Close
          </Button>
          <Button size="sm" disabled={reviewMutation.isPending} onClick={() => reviewMutation.mutate()}>
            {reviewMutation.isPending ? 'Reviewing…' : 'Review'}
          </Button>
        </DialogFooter>
      </div>
    </Dialog>
  )
}
