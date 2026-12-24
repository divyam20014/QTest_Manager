import { FolderPlus } from 'lucide-react'
import { Link } from 'react-router-dom'

import { buttonVariants } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'

/**
 * 3.9: a new organization has nothing to count yet, so the Dashboard leads with the one thing to do
 * instead of a wall of zero-value cards. It goes away on its own once a project exists or the
 * getting-started checklist is complete.
 */
export function isFirstRun({
  projectsLoaded,
  projectCount,
  checklistComplete,
  canCreateProject,
}: {
  projectsLoaded: boolean
  projectCount: number
  checklistComplete: boolean
  canCreateProject: boolean
}): boolean {
  return projectsLoaded && projectCount === 0 && !checklistComplete && canCreateProject
}

export function FirstRunHero() {
  return (
    <Card>
      <CardContent className="flex flex-col items-center gap-3 py-10 text-center">
        <FolderPlus className="size-10 text-[var(--brand)]" aria-hidden="true" />
        <h2 className="text-lg font-semibold">Create your first project</h2>
        <p className="max-w-md text-sm text-[var(--muted-foreground)]">
          A project holds the test cases, runs and defects of one product. Once you have one, this page shows how
          its testing is going.
        </p>
        <Link to="/projects?action=create" className={buttonVariants({})}>
          Create your first project
        </Link>
      </CardContent>
    </Card>
  )
}
