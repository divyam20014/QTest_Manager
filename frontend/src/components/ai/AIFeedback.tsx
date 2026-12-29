import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ThumbsDown, ThumbsUp } from 'lucide-react'
import { useId, useState } from 'react'

import { type AIFeedback as Feedback, type FeedbackReason, getExecution } from '@/api/ai'
import { FEEDBACK_REASONS, removeFeedback, setFeedback } from '@/api/aiQuality'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'

// ADR-234: "Was this helpful?" on a finished AI result. One rating per person per run; the
// same button again removes it. "Not helpful" saves at once, then offers a reason and a
// comment. Ratings feed AI › Analytics as counts; nobody else sees who rated what.

const RATABLE = new Set(['completed', 'completed_with_warnings', 'partially_completed', 'failed'])

export function AIFeedback({
  executionId,
  status,
  initial,
  className,
}: {
  executionId: string
  /** The run's status, when the caller knows it; unfinished runs show nothing. */
  status?: string
  /** The caller's rating from the run detail, when already loaded. */
  initial?: Feedback | null
  className?: string
}) {
  const detail = useQuery({
    queryKey: ['ai-execution', executionId],
    queryFn: () => getExecution(executionId),
    enabled: initial === undefined,
    staleTime: 30_000,
  })
  const runStatus = status ?? detail.data?.status
  if (!runStatus || !RATABLE.has(runStatus)) return null
  if (initial === undefined && !detail.data) return null
  const loaded = initial !== undefined ? initial : (detail.data?.my_feedback ?? null)
  // Mounted once the rating is known, so later refetches never overwrite what is being typed.
  return <FeedbackControls key={executionId} executionId={executionId} loaded={loaded} className={className} />
}

function FeedbackControls({
  executionId,
  loaded,
  className,
}: {
  executionId: string
  loaded: Feedback | null
  className?: string
}) {
  const queryClient = useQueryClient()
  const [mine, setMine] = useState<Feedback | null>(loaded)
  const [reason, setReason] = useState<FeedbackReason | null>(loaded?.reason ?? null)
  const [comment, setComment] = useState(loaded?.comment ?? '')
  const [saved, setSaved] = useState(false)
  const commentId = useId()

  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['ai-execution', executionId] })
  const save = useMutation({
    mutationFn: (body: Parameters<typeof setFeedback>[1]) => setFeedback(executionId, body),
    onSuccess: (data) => {
      setMine(data)
      setSaved(true)
      refresh()
    },
  })
  const remove = useMutation({
    mutationFn: () => removeFeedback(executionId),
    onSuccess: () => {
      setMine(null)
      setReason(null)
      setComment('')
      setSaved(false)
      refresh()
    },
  })

  const busy = save.isPending || remove.isPending

  const choose = (rating: Feedback['rating']) => {
    setSaved(false)
    if (mine?.rating === rating) {
      remove.mutate()
      return
    }
    if (rating === 'helpful') {
      setReason(null)
      setComment('')
      save.mutate({ rating })
    } else {
      save.mutate({ rating, reason, comment: comment.trim() || null })
    }
  }

  return (
    <div className={cn('flex flex-col gap-2 text-xs', className)} data-testid="ai-feedback">
      <div role="group" aria-label="Was this AI result helpful?" className="flex flex-wrap items-center gap-2">
        <span className="text-[var(--muted-foreground)]">Was this helpful?</span>
        <Button
          size="sm"
          variant={mine?.rating === 'helpful' ? 'default' : 'outline'}
          aria-pressed={mine?.rating === 'helpful'}
          disabled={busy}
          onClick={() => choose('helpful')}
        >
          <ThumbsUp aria-hidden="true" className="size-4" /> Helpful
        </Button>
        <Button
          size="sm"
          variant={mine?.rating === 'not_helpful' ? 'default' : 'outline'}
          aria-pressed={mine?.rating === 'not_helpful'}
          disabled={busy}
          onClick={() => choose('not_helpful')}
        >
          <ThumbsDown aria-hidden="true" className="size-4" /> Not helpful
        </Button>
        {saved && !busy && (
          <span role="status" className="text-[var(--muted-foreground)]">
            Thanks, saved.
          </span>
        )}
      </div>
      {mine?.rating === 'not_helpful' && (
        <div className="flex flex-col gap-2 rounded-[var(--radius-card)] border border-[var(--border)] p-2">
          <div role="group" aria-label="What was wrong?" className="flex flex-wrap gap-1">
            {FEEDBACK_REASONS.map((r) => (
              <Button
                key={r.value}
                size="sm"
                variant={reason === r.value ? 'default' : 'ghost'}
                aria-pressed={reason === r.value}
                onClick={() => setReason(reason === r.value ? null : r.value)}
              >
                {r.label}
              </Button>
            ))}
          </div>
          <label htmlFor={commentId} className="text-[var(--muted-foreground)]">
            Comment (optional)
          </label>
          <Textarea
            id={commentId}
            rows={2}
            maxLength={1000}
            value={comment}
            onChange={(e) => setComment(e.target.value)}
          />
          <div>
            <Button
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => save.mutate({ rating: 'not_helpful', reason, comment: comment.trim() || null })}
            >
              Save details
            </Button>
          </div>
        </div>
      )}
      {(save.isError || remove.isError) && (
        <p role="alert" className="text-[var(--destructive)]">
          Could not save your rating. Try again.
        </p>
      )}
    </div>
  )
}
