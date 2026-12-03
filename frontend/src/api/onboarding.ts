import { apiFetch } from '@/api/client'

// The role-based getting-started checklist. Each step is derived by the server from what
// the signed-in user has actually done, so nothing is ticked by hand.
export interface OnboardingStep {
  key: string
  title: string
  hint: string
  /** Front-end route that takes the user to where the step is done. */
  path: string
  done: boolean
}

export interface OnboardingChecklist {
  role: string
  steps: OnboardingStep[]
  completed: number
  total: number
  is_complete: boolean
}

export function getOnboardingChecklist(): Promise<OnboardingChecklist> {
  return apiFetch<OnboardingChecklist>('/onboarding/checklist')
}
