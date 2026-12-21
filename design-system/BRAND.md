# Q-Vera brand guide

**Q-Vera** (say "kyoo-VEER-ah") is the product formerly named QTestHub (ADR-218). *Vera* is Latin for "true": a test result is evidence, and the product exists to make quality something a team can verify, not assume.

**Tagline:** Quality you can verify.
**Descriptor:** Enterprise quality engineering and test management, from requirements to release.
**Voice:** plain, precise, evidence-first. Say what was checked and what the result was. No hype words ("revolutionary", "supercharge"). Active voice, short sentences.

## Name usage
- Written **Q-Vera**: capital Q, hyphen, capital V, no space, never "QVera", "Qvera" or "Q Vera".
- Hyphen is dropped only where it cannot be used (domain, handle, file name): `qvera`.
- Internal identifiers keep their old `qtesthub` spelling on purpose (database and role names, Docker service and volume names, `qtesthub:` browser-storage keys, `qtesthub-api` log service names, `QTESTHUB_*` docs file names) so no data, deployment or saved preference breaks. They are not user-facing.

## Logo
The mark is a rounded square holding a **Q whose bowl contains a verification tick**; the Q's tail is the "quality" stroke.
- Files (`frontend/public/`): `favicon.svg` and `logo-mark.svg` (mark), `logo.svg` (mark + wordmark), `favicon.ico`, `favicon-16/32/48.png`, `apple-touch-icon.png`, `android-chrome-192/512.png`. Source in code: `frontend/src/components/BrandMark.tsx`.
- Clear space: at least a quarter of the mark's width on every side. Minimum size 16px (mark), 96px wide (logo with wordmark).
- Do not recolour outside the palette, rotate, stretch, add shadows to the file itself, or put the gradient mark on a teal or blue background (use the white-on-dark version: white mark outline on `#0b1f24`).
- Wordmark type: Plus Jakarta Sans ExtraBold, tracking -0.5px; the hyphen takes the brand teal.

## Palette
| Role | Light | Dark | Use |
|---|---|---|---|
| **Vera Teal** (primary) | `#0F766E` | `#5EEAD4` | primary action, links, focus ring, active nav. White on `#0F766E` is 5.5:1. |
| **Vera Blue** (gradient end) | `#0369A1` | `#0E7490` | gradient partner only, never text on its own |
| Brand gradient | `#0F766E → #0369A1` (135°) | `#0D9488 → #0E7490` | logo, primary button, active-nav bar, auth glow |
| Brand tint | `#E0F5F1` | `#0F3A36` | active rows, selection, soft surfaces |
| Tick mint | `#99F6E4` | `#99F6E4` | the tick inside the logo, dark-mode links |
| Ink | `#0F172A` | `#E7E9F1` | text |
| Accent amber | `#F59E0B` | `#F5A623` | rare highlight, never text |
| Status | green / amber / red / blue | | state only, always with icon + label; teal is never used for status |

All values are CSS tokens in `frontend/src/index.css` (`--primary`, `--brand`, `--brand-muted`, `--ring`, `--gradient-brand`). Other selectable themes (Indigo & Aqua, Sage, Ocean, ...) are unchanged and remain user choices; Q-Vera Teal is the default.

## Applying the brand
- Browser: title `Q-Vera | ...` (`usePageTitle`), `theme-color #0F766E`, manifest name "Q-Vera".
- Signed-in app: sidebar mark + tenant display name (a tenant may upload its own logo; Q-Vera is the fallback).
- Sign-in: mark and tagline above the card.
- Email and PDF subjects use "Q-Vera"; MFA authenticator issuer is "Q-Vera" (existing authenticator entries keep their old label until re-enrolled).
- Architecture portal: same mark and teal accent.
- Application name: fixed as Q-Vera. An organization can set its own display name only when a platform admin ticks **App rename** for it (ADR-219).
- Marketing screenshots (`frontend/public/marketing/`) are real captures of the demo tenant; re-shoot them when the UI changes (see ADR-219 for how).
