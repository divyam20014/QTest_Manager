import { useCallback } from 'react'

import { type Verdict, recordVerdict, undoVerdict } from '@/api/execution'
import { useToast } from '@/lib/toast'

/** One word for "not applicable" everywhere a person reads it (code keeps `ignore` / `ignored`). */
const VERDICT_WORD: Record<Verdict, string> = { pass: 'Pass', fail: 'Fail', ignore: 'N/A' }

export interface PreviousVerdict {
  verdict: Verdict | null
  actual_result: string | null | undefined
}

/**
 * "Marked Pass · Undo" after a one-key verdict (Wave 3.2). Returns `announce(stepId, verdict,
 * previous)`, called once a verdict was recorded. Undo puts the step back as it was: cleared when
 * it had no verdict, or the earlier verdict again when one was replaced. A Fail gets no Undo: it
 * required an actual result and opens the defect form, so it is not a one-key slip.
 * `onChanged` refreshes the console after an Undo.
 */
export function useVerdictUndo(onChanged: () => void) {
  const { show } = useToast()
  return useCallback(
    (stepId: string, verdict: Verdict, previous: PreviousVerdict) => {
      if (verdict === 'fail') return
      show('success', `Marked ${VERDICT_WORD[verdict]}`, {
        action: {
          label: 'Undo',
          onClick: () => {
            const restore = previous.verdict
              ? recordVerdict(stepId, previous.verdict, previous.actual_result)
              : undoVerdict(stepId)
            restore.then(
              () => onChanged(),
              (error: unknown) =>
                show('error', error instanceof Error && error.message ? error.message : 'Could not undo that verdict.'),
            )
          },
        },
      })
    },
    [show, onChanged],
  )
}
