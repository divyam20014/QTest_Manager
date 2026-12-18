import { useEffect, useRef, useState } from 'react'

/** Splits "1,234.5%" into prefix / number / suffix so only the digits animate. */
const NUM = /^([^0-9-]*)(-?[\d,]*\.?\d+)(.*)$/

function format(n: number, decimals: number, grouped: boolean): string {
  const fixed = n.toFixed(decimals)
  if (!grouped) return fixed
  const [i, d] = fixed.split('.')
  return i.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (d ? `.${d}` : '')
}

/**
 * Counts a numeric string up from 0 on mount (ease-out, ~900ms). Non-numeric values, reduced
 * motion and environments without matchMedia (tests, SSR) render the final text immediately.
 */
export function CountUp({ value, duration = 900 }: { value: string; duration?: number }) {
  const m = NUM.exec(value)
  const [shown, setShown] = useState(value)
  const done = useRef<string | null>(null)

  useEffect(() => {
    if (!m || typeof window === 'undefined' || !window.matchMedia) {
      setShown(value)
      return
    }
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches || done.current === value) {
      setShown(value)
      return
    }
    const [, pre, num, post] = m
    const target = Number(num.replace(/,/g, ''))
    if (!Number.isFinite(target)) {
      setShown(value)
      return
    }
    const decimals = num.includes('.') ? num.split('.')[1].length : 0
    const grouped = num.includes(',')
    let raf = 0
    const start = performance.now()
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / duration)
      const eased = 1 - Math.pow(1 - t, 3)
      setShown(`${pre}${format(target * eased, decimals, grouped)}${post}`)
      if (t < 1) raf = requestAnimationFrame(tick)
      else done.current = value
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value])

  return <>{shown}</>
}
