import { Dialog } from '@/components/ui/dialog'
import { GO_SHORTCUTS } from '@/lib/shortcuts'

const KEY = 'rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--muted)] px-1.5 py-0.5 font-mono text-xs'

function Row({ keys, label }: { keys: string[]; label: string }) {
  return (
    <li className="flex items-center justify-between gap-4 py-1.5">
      <span>{label}</span>
      <span className="flex items-center gap-1">
        {keys.map((k, i) => (
          <span key={i} className="flex items-center gap-1">
            {i > 0 && <span className="text-xs text-[var(--muted-foreground)]">then</span>}
            <kbd className={KEY}>{k}</kbd>
          </span>
        ))}
      </span>
    </li>
  )
}

// ADR-186: the "?" help. Lists the global shortcuts; the list is built from lib/shortcuts.ts so the
// help can never drift from what the keys really do.
export function ShortcutsDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Dialog open={open} onClose={onClose} title="Keyboard shortcuts">
      <ul className="flex flex-col divide-y divide-[var(--border)] text-sm">
        <Row keys={['Ctrl / ⌘', 'K']} label="Search and commands" />
        <Row keys={['?']} label="Show this help" />
        {GO_SHORTCUTS.map((s) => (
          <Row key={s.key} keys={['g', s.key]} label={`Go to ${s.label}`} />
        ))}
        <Row keys={['Esc']} label="Close a pop-up or menu" />
      </ul>
      <p className="mt-3 text-xs text-[var(--muted-foreground)]">Shortcuts are off while you are typing in a field.</p>
    </Dialog>
  )
}
