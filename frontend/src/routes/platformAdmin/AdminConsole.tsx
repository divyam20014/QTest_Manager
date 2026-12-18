import { useState } from 'react'
import { Link } from 'react-router-dom'
import { BookOpen, KeyRound, Laptop } from 'lucide-react'

import { PageHeader } from '@/components/ui/PageHeader'
import { Button, buttonVariants } from '@/components/ui/button'
import { Tabs } from '@/components/ui/tabs'
import { GlobalLibraryPanel } from './GlobalLibraryPanel'
import { ChangePasswordDialog, MySessionsDialog, StepUpHost } from '@/routes/platformAdmin/AccountDialogs'
import { AuditPanel } from '@/routes/platformAdmin/AuditPanel'
import { LeadsPanel } from '@/routes/platformAdmin/LeadsPanel'
import { PlatformAdminsPanel } from '@/routes/platformAdmin/PlatformAdminsPanel'
import { TenantsPanel } from '@/routes/platformAdmin/TenantsPanel'

export function AdminConsole({ email, onSignOut }: { email: string; onSignOut: () => void }) {
  const [changePasswordOpen, setChangePasswordOpen] = useState(false)
  const [sessionsOpen, setSessionsOpen] = useState(false)
  return (
    <main
      id="main-content"
      className="mx-auto flex max-w-5xl flex-col gap-6 p-4 pb-[calc(1rem+env(safe-area-inset-bottom))] md:p-6"
    >
      <PageHeader
        title="Platform Administration"
        description={<span className="break-all">Signed in as {email}</span>}
        actions={
          <div className="flex flex-wrap gap-2">
            <Button
              variant="outline"
              size="sm"
              className="max-md:min-h-11"
              onClick={() => setSessionsOpen(true)}
            >
              <Laptop aria-hidden="true" className="size-4" /> My sessions
            </Button>
            <Button
              variant="outline"
              size="sm"
              className="max-md:min-h-11"
              onClick={() => setChangePasswordOpen(true)}
            >
              <KeyRound aria-hidden="true" className="size-4" /> Change password
            </Button>
            <Link
              to="/platform-admin/docs"
              className={buttonVariants({ variant: 'outline', size: 'sm', className: 'max-md:min-h-11' })}
            >
              <BookOpen aria-hidden="true" className="size-4" /> Documentation
            </Link>
            <Button variant="outline" size="sm" className="max-md:min-h-11" onClick={onSignOut}>
              Sign out
            </Button>
          </div>
        }
      />
      <ChangePasswordDialog
        open={changePasswordOpen}
        onClose={() => setChangePasswordOpen(false)}
      />
      <MySessionsDialog
        open={sessionsOpen}
        onClose={() => setSessionsOpen(false)}
        onCurrentRevoked={onSignOut}
      />

      <Tabs
        defaultKey="tenants"
        items={[
          { key: 'tenants', label: 'Tenants', content: <TenantsPanel /> },
          {
            key: 'admins',
            label: 'Platform Admins',
            content: <PlatformAdminsPanel adminEmail={email} />,
          },
          { key: 'library', label: 'Global library', content: <GlobalLibraryPanel /> },
          { key: 'leads', label: 'Leads', content: <LeadsPanel /> },
          { key: 'audit', label: 'Audit', content: <AuditPanel /> },
        ]}
      />
      {/* Last in the DOM so it stacks above any confirm dialog whose action it interrupts. */}
      <StepUpHost />
    </main>
  )
}

// The local ConfirmActionDialog was promoted to the shared ConfirmDialog
// (components/ui/confirm-dialog.tsx) in design-system Phase B; behaviour and
// props are unchanged.
