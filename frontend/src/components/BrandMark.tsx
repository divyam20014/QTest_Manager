/** The Q-Vera logo mark: a Q whose bowl holds a verification tick. Single source for app and marketing. */
export function BrandMark({ className = 'size-8' }: { className?: string }) {
  return (
    <svg viewBox="0 0 64 64" className={className} aria-hidden="true">
      <defs>
        <linearGradient id="qv-brand-g" x1="0" y1="0" x2="64" y2="64" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="var(--logo-start)" />
          <stop offset="1" stopColor="var(--logo-end)" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="16" fill="url(#qv-brand-g)" />
      <circle cx="30" cy="30" r="14" fill="none" stroke="var(--logo-ink)" strokeWidth="5.5" />
      <path d="M23.5 30.5 l5 5 l8.5-9.5" fill="none" stroke="var(--logo-tick)" strokeWidth="4.5" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M40 40 L50 50" stroke="var(--logo-ink)" strokeWidth="6" strokeLinecap="round" />
    </svg>
  )
}
