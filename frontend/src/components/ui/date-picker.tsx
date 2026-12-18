import {
  type ChangeEvent,
  type InputHTMLAttributes,
  type KeyboardEvent,
  forwardRef,
  useCallback,
  useEffect,
  useId,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'
import { createPortal } from 'react-dom'
import { CalendarDays, ChevronLeft, ChevronRight } from 'lucide-react'

import { cn } from '@/lib/utils'

/**
 * DatePicker and DateTimePicker (ADR-202). They replace the native
 * <input type="date"> / <input type="datetime-local">, whose look, keyboard
 * model and locale format differ per browser. The value is always the same
 * string the native input used ("YYYY-MM-DD" or "YYYY-MM-DDTHH:mm"), and the
 * props are an <Input>'s (id, value, onChange(event), disabled, aria-*,
 * react-hook-form register / field spreads), so a call site only changes its tag.
 * The field is a real text input (typing works, tests can fill it) with a
 * calendar button that opens a keyboard-operable month grid.
 */

const DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/
const DATETIME_RE = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})$/
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const DOW = ['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su']

const pad = (n: number) => String(n).padStart(2, '0')
export const toIsoDate = (y: number, m: number, d: number) => `${y}-${pad(m + 1)}-${pad(d)}`

/** Parse "YYYY-MM-DD" strictly (rejects 2026-02-31). */
export function parseIsoDate(s: string): { y: number; m: number; d: number } | null {
  const mt = DATE_RE.exec(s)
  if (!mt) return null
  const [y, m, d] = [Number(mt[1]), Number(mt[2]) - 1, Number(mt[3])]
  const dt = new Date(y, m, d)
  return dt.getFullYear() === y && dt.getMonth() === m && dt.getDate() === d ? { y, m, d } : null
}

function parseDateTime(s: string): { y: number; m: number; d: number; hh: number; mm: number } | null {
  const mt = DATETIME_RE.exec(s)
  if (!mt) return null
  const date = parseIsoDate(`${mt[1]}-${mt[2]}-${mt[3]}`)
  const [hh, mm] = [Number(mt[4]), Number(mt[5])]
  return date && hh < 24 && mm < 60 ? { ...date, hh, mm } : null
}

/** Set the DOM value and fire the input event so React's onChange (and react-hook-form) sees it. */
function emit(input: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set
  setter?.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

function Calendar({
  selected,
  min,
  max,
  onPick,
  onClose,
}: {
  selected: { y: number; m: number; d: number } | null
  min?: string
  max?: string
  onPick: (iso: string) => void
  onClose: () => void
}) {
  const today = new Date()
  const start = selected ?? { y: today.getFullYear(), m: today.getMonth(), d: today.getDate() }
  const [view, setView] = useState({ y: start.y, m: start.m })
  const [focus, setFocus] = useState(toIsoDate(start.y, start.m, start.d))
  const gridRef = useRef<HTMLDivElement>(null)
  const heading = useId()

  const first = new Date(view.y, view.m, 1)
  const offset = (first.getDay() + 6) % 7 // Monday first
  const days = new Date(view.y, view.m + 1, 0).getDate()
  const cells: Array<number | null> = [...Array(offset).fill(null), ...Array.from({ length: days }, (_, i) => i + 1)]
  const selIso = selected ? toIsoDate(selected.y, selected.m, selected.d) : ''
  const todayIso = toIsoDate(today.getFullYear(), today.getMonth(), today.getDate())
  const outOfRange = (iso: string) => Boolean((min && iso < min) || (max && iso > max))

  const go = useCallback((deltaDays: number, deltaMonths = 0) => {
    const f = parseIsoDate(focus) ?? { y: view.y, m: view.m, d: 1 }
    const next = deltaMonths
      ? new Date(f.y, f.m + deltaMonths, Math.min(f.d, new Date(f.y, f.m + deltaMonths + 1, 0).getDate()))
      : new Date(f.y, f.m, f.d + deltaDays)
    setFocus(toIsoDate(next.getFullYear(), next.getMonth(), next.getDate()))
    setView({ y: next.getFullYear(), m: next.getMonth() })
  }, [focus, view])

  // Keep DOM focus on the roving day button after keyboard navigation.
  useEffect(() => {
    const el = gridRef.current?.querySelector<HTMLButtonElement>(`[data-iso="${focus}"]`)
    if (el && gridRef.current?.contains(document.activeElement)) el.focus()
  }, [focus, view])

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const map: Record<string, () => void> = {
      ArrowLeft: () => go(-1),
      ArrowRight: () => go(1),
      ArrowUp: () => go(-7),
      ArrowDown: () => go(7),
      PageUp: () => go(0, e.shiftKey ? -12 : -1),
      PageDown: () => go(0, e.shiftKey ? 12 : 1),
      Escape: onClose,
    }
    const fn = map[e.key]
    if (!fn) return
    e.preventDefault()
    e.stopPropagation()
    fn()
  }

  const nav = 'flex size-8 items-center justify-center rounded-md text-[var(--muted-foreground)] hover:bg-[var(--muted)] hover:text-[var(--foreground)] focus-visible:outline-2 focus-visible:outline-[var(--ring)] max-md:size-11'

  return (
    <div onKeyDown={onKeyDown} className="w-72 max-w-full">
      <div className="mb-2 flex items-center justify-between">
        <button type="button" aria-label="Previous month" className={nav} onClick={() => setView((v) => (v.m === 0 ? { y: v.y - 1, m: 11 } : { ...v, m: v.m - 1 }))}>
          <ChevronLeft aria-hidden="true" className="size-4" />
        </button>
        <div id={heading} aria-live="polite" className="text-sm font-semibold">
          {MONTHS[view.m]} {view.y}
        </div>
        <button type="button" aria-label="Next month" className={nav} onClick={() => setView((v) => (v.m === 11 ? { y: v.y + 1, m: 0 } : { ...v, m: v.m + 1 }))}>
          <ChevronRight aria-hidden="true" className="size-4" />
        </button>
      </div>
      <div ref={gridRef} role="grid" aria-labelledby={heading} className="grid grid-cols-7 gap-0.5">
        {DOW.map((d) => (
          <div key={d} role="columnheader" className="py-1 text-center text-xs font-medium text-[var(--muted-foreground)]">
            {d}
          </div>
        ))}
        {cells.map((day, i) => {
          if (day === null) return <div key={`b${i}`} role="gridcell" aria-hidden="true" />
          const iso = toIsoDate(view.y, view.m, day)
          const disabled = outOfRange(iso)
          const isSel = iso === selIso
          const isFocus = iso === focus || (!parseIsoDate(focus) && day === 1)
          return (
            <div key={iso} role="gridcell" aria-selected={isSel}>
              <button
                type="button"
                data-iso={iso}
                tabIndex={isFocus ? 0 : -1}
                disabled={disabled}
                aria-label={`${day} ${MONTHS[view.m]} ${view.y}${iso === todayIso ? ', today' : ''}`}
                aria-current={iso === todayIso ? 'date' : undefined}
                onClick={() => onPick(iso)}
                className={cn(
                  'flex size-9 w-full items-center justify-center rounded-md text-sm tabular-nums transition-colors motion-reduce:transition-none max-md:size-11',
                  'hover:bg-[var(--muted)] focus-visible:outline-2 focus-visible:outline-[var(--ring)] disabled:cursor-not-allowed disabled:opacity-40',
                  iso === todayIso && !isSel && 'border border-[var(--border-strong)]',
                  isSel && 'bg-[var(--primary)] font-semibold text-[var(--primary-foreground)] hover:bg-[var(--primary)]',
                )}
              >
                {day}
              </button>
            </div>
          )
        })}
      </div>
      <div className="mt-2 flex justify-between border-t border-[var(--border)] pt-2">
        <button type="button" onClick={() => onPick(todayIso)} disabled={outOfRange(todayIso)} className="rounded-md px-2 py-1 text-sm text-[var(--link)] hover:bg-[var(--muted)] focus-visible:outline-2 focus-visible:outline-[var(--ring)] disabled:opacity-40 max-md:min-h-11">
          Today
        </button>
        <button type="button" onClick={() => onPick('')} className="rounded-md px-2 py-1 text-sm text-[var(--muted-foreground)] hover:bg-[var(--muted)] focus-visible:outline-2 focus-visible:outline-[var(--ring)] max-md:min-h-11">
          Clear
        </button>
      </div>
    </div>
  )
}

type PickerProps = Omit<InputHTMLAttributes<HTMLInputElement>, 'type' | 'value' | 'defaultValue' | 'min' | 'max'> & {
  value?: string
  defaultValue?: string
  min?: string | number
  max?: string | number
}

function usePicker(kind: 'date' | 'datetime', props: PickerProps, fwd: React.ForwardedRef<HTMLInputElement>) {
  const { value, onChange, onBlur, disabled, className, min: minProp, max: maxProp, id, placeholder, ...rest } = props
  const min = minProp === undefined ? undefined : String(minProp)
  const max = maxProp === undefined ? undefined : String(maxProp)
  const inputRef = useRef<HTMLInputElement>(null)
  useImperativeHandle(fwd, () => inputRef.current as HTMLInputElement)
  const controlled = value !== undefined
  const display = (v: string) => (kind === 'datetime' ? v.replace('T', ' ') : v)
  const [draft, setDraft] = useState(display(value ?? ''))
  const [open, setOpen] = useState(false)
  const [pos, setPos] = useState<{ left: number; top: number; bottom: number; above: boolean } | null>(null)
  const wrapRef = useRef<HTMLDivElement>(null)
  const popRef = useRef<HTMLDivElement>(null)
  const btnRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (controlled) setDraft(display(value ?? ''))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, controlled])

  const valid = kind === 'date' ? (s: string) => parseIsoDate(s) !== null : (s: string) => parseDateTime(s) !== null
  const current = controlled ? value : inputRef.current?.value ?? ''
  const parsed = kind === 'date' ? parseIsoDate(current ?? '') : parseDateTime(current ?? '')

  function handleChange(e: ChangeEvent<HTMLInputElement>) {
    const text = e.target.value
    if (!controlled) {
      onChange?.(e)
      return
    }
    setDraft(text)
    if (text === '' || valid(text)) {
      // Emit the canonical (native-compatible) string.
      if (kind === 'datetime' && text.includes(' ')) e.target.value = text.replace(' ', 'T')
      onChange?.(e)
    }
  }

  useEffect(() => {
    if (!open) return
    function onDown(e: MouseEvent) {
      const t = e.target as Node
      if (popRef.current?.contains(t) || wrapRef.current?.contains(t)) return
      setOpen(false)
    }
    document.addEventListener('mousedown', onDown)
    return () => document.removeEventListener('mousedown', onDown)
  }, [open])

  useLayoutEffect(() => {
    if (!open) {
      setPos(null)
      return
    }
    function place() {
      const r = wrapRef.current?.getBoundingClientRect()
      if (!r) return
      const wanted = kind === 'datetime' ? 380 : 340
      const below = window.innerHeight - r.bottom
      const flip = below < wanted && r.top > below
      setPos({
        left: Math.max(8, Math.min(r.left, window.innerWidth - 304)),
        top: r.bottom + 4,
        bottom: window.innerHeight - r.top + 4,
        above: flip,
      })
    }
    place()
    window.addEventListener('resize', place)
    window.addEventListener('scroll', place, true)
    return () => {
      window.removeEventListener('resize', place)
      window.removeEventListener('scroll', place, true)
    }
  }, [open, kind])

  // Focus the grid when the popup opens.
  useEffect(() => {
    if (open && pos) popRef.current?.querySelector<HTMLButtonElement>('[role="grid"] button[tabindex="0"]')?.focus()
  }, [open, pos])

  function commit(next: string) {
    if (inputRef.current) emit(inputRef.current, kind === 'datetime' ? next.replace('T', ' ') : next)
  }

  return {
    rest, id, placeholder, disabled, className, min, max, onBlur, inputRef, wrapRef, popRef, btnRef,
    controlled, value, draft, setDraft, open, setOpen, pos, parsed, handleChange, commit, valid, display,
  }
}

const fieldClass =
  'flex h-9 w-full rounded-md border border-[var(--control-border,var(--border))] bg-transparent py-1 pl-3 pr-10 text-sm tabular-nums placeholder:text-[var(--muted-foreground)] focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--ring)] disabled:cursor-not-allowed disabled:opacity-50 max-md:h-11 max-md:text-base aria-[invalid=true]:border-[var(--destructive)]'

function Shell({
  p,
  kind,
  children,
}: {
  p: ReturnType<typeof usePicker>
  kind: 'date' | 'datetime'
  children: React.ReactNode
}) {
  const label = kind === 'date' ? 'Choose date' : 'Choose date and time'
  return (
    <div ref={p.wrapRef} className={cn('relative', p.className)}>
      <input
        {...p.rest}
        id={p.id}
        ref={p.inputRef}
        type="text"
        inputMode="numeric"
        autoComplete="off"
        placeholder={p.placeholder ?? (kind === 'date' ? 'YYYY-MM-DD' : 'YYYY-MM-DD HH:mm')}
        {...(p.controlled ? { value: p.draft } : { defaultValue: p.rest.defaultValue as string | undefined })}
        disabled={p.disabled}
        onChange={p.handleChange}
        onBlur={(e) => {
          // Revert text that never became a valid date.
          if (p.controlled && p.draft !== '' && !p.valid(p.draft)) p.setDraft(p.display(p.value ?? ''))
          p.onBlur?.(e)
        }}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown' && e.altKey) {
            e.preventDefault()
            p.setOpen(true)
          }
          p.rest.onKeyDown?.(e)
        }}
        className={fieldClass}
      />
      <button
        ref={p.btnRef}
        type="button"
        aria-label={label}
        aria-haspopup="dialog"
        aria-expanded={p.open}
        disabled={p.disabled}
        onClick={() => p.setOpen((o) => !o)}
        className="absolute right-1 top-1/2 flex size-8 -translate-y-1/2 items-center justify-center rounded-md text-[var(--muted-foreground)] hover:bg-[var(--muted)] hover:text-[var(--foreground)] focus-visible:outline-2 focus-visible:outline-[var(--ring)] disabled:cursor-not-allowed disabled:opacity-50 max-md:right-0 max-md:size-11"
      >
        <CalendarDays aria-hidden="true" className="size-4" />
      </button>
      {p.open &&
        p.pos &&
        createPortal(
          <div
            ref={p.popRef}
            role="dialog"
            aria-label={label}
            data-overlay-popup
            style={{ position: 'fixed', left: p.pos.left, ...(p.pos.above ? { bottom: p.pos.bottom } : { top: p.pos.top }) }}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                e.stopPropagation()
                p.setOpen(false)
                p.btnRef.current?.focus()
              }
            }}
            className="z-[var(--z-popover)] rounded-[var(--radius-card)] border border-[var(--border)] bg-[var(--surface-raised)] p-3 shadow-lg"
          >
            {children}
          </div>,
          document.body,
        )}
    </div>
  )
}

export const DatePicker = forwardRef<HTMLInputElement, PickerProps>((props, fwd) => {
  const p = usePicker('date', props, fwd)
  return (
    <Shell p={p} kind="date">
      <Calendar
        selected={p.parsed as { y: number; m: number; d: number } | null}
        min={p.min}
        max={p.max}
        onClose={() => p.setOpen(false)}
        onPick={(iso) => {
          p.commit(iso)
          p.setOpen(false)
          p.inputRef.current?.focus()
        }}
      />
    </Shell>
  )
})
DatePicker.displayName = 'DatePicker'

export const DateTimePicker = forwardRef<HTMLInputElement, PickerProps>((props, fwd) => {
  const p = usePicker('datetime', props, fwd)
  const dt = p.parsed as { y: number; m: number; d: number; hh: number; mm: number } | null
  const [time, setTime] = useState({ hh: dt?.hh ?? 9, mm: dt?.mm ?? 0 })
  const hhId = useId()
  const mmId = useId()
  const compose = (iso: string, t = time) => (iso ? `${iso}T${pad(t.hh)}:${pad(t.mm)}` : '')
  const num = 'h-8 w-14 rounded-md border border-[var(--control-border,var(--border))] bg-transparent px-2 text-center text-sm tabular-nums focus-visible:outline-2 focus-visible:outline-[var(--ring)] max-md:h-11 max-md:text-base'
  function setPart(part: 'hh' | 'mm', raw: string) {
    const n = Math.max(0, Math.min(part === 'hh' ? 23 : 59, Number(raw.replace(/\D/g, '')) || 0))
    const next = { ...time, [part]: n }
    setTime(next)
    if (dt) p.commit(compose(toIsoDate(dt.y, dt.m, dt.d), next))
  }
  return (
    <Shell p={p} kind="datetime">
      <Calendar
        selected={dt}
        min={p.min?.slice(0, 10)}
        max={p.max?.slice(0, 10)}
        onClose={() => p.setOpen(false)}
        onPick={(iso) => {
          p.commit(compose(iso))
          if (!iso) p.setOpen(false)
        }}
      />
      <div className="mt-2 flex items-center gap-2 border-t border-[var(--border)] pt-2">
        <label htmlFor={hhId} className="text-xs text-[var(--muted-foreground)]">Hour</label>
        <input id={hhId} inputMode="numeric" className={num} value={pad(time.hh)} onChange={(e) => setPart('hh', e.target.value)} />
        <span aria-hidden="true">:</span>
        <label htmlFor={mmId} className="text-xs text-[var(--muted-foreground)]">Minute</label>
        <input id={mmId} inputMode="numeric" className={num} value={pad(time.mm)} onChange={(e) => setPart('mm', e.target.value)} />
        <button
          type="button"
          onClick={() => {
            p.setOpen(false)
            p.inputRef.current?.focus()
          }}
          className="ml-auto rounded-md bg-[var(--primary)] px-3 py-1 text-sm font-medium text-[var(--primary-foreground)] hover:brightness-110 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ring)] max-md:min-h-11"
        >
          Done
        </button>
      </div>
    </Shell>
  )
})
DateTimePicker.displayName = 'DateTimePicker'
