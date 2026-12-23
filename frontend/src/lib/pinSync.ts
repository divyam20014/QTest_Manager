import { useEffect } from 'react'

import { type PinKind, getPins, savePins } from '@/api/pins'
import { useAuth } from '@/lib/auth'
import {
  FAVOURITES_CAP,
  type PinnedItem,
  RECENT_CAP,
  pinKey,
  pinStorageKey,
  readPinned,
  subscribePinned,
  updatePinned,
} from '@/lib/pinnedItems'

/**
 * Favourites and recents follow the person between browsers (Wave 2.5, N12).
 *
 * The browser copy stays the working copy, so the sidebar and star buttons never wait on
 * the network. This hook mirrors it to the server:
 *  - the first time a browser syncs, its pins are merged with the server's, so nothing
 *    pinned before this feature existed is lost;
 *  - from then on the server list replaces the browser's on load, so something removed on
 *    another machine stays removed;
 *  - later changes are uploaded after a short pause. The last save wins; there is no
 *    per-item merge between two browsers open at once.
 * If the server cannot be reached the browser copy keeps working and nothing is uploaded.
 */

const KINDS: PinKind[] = ['favourites', 'recents']
const CAP: Record<PinKind, number> = { favourites: FAVOURITES_CAP, recents: RECENT_CAP }
const UPLOAD_DELAY_MS = 1500

/** Union by record, the newest copy of each winning, newest first, then capped. */
export function mergePins(local: readonly PinnedItem[], server: readonly PinnedItem[], cap: number): PinnedItem[] {
  const byKey = new Map<string, PinnedItem>()
  for (const item of [...local, ...server]) {
    const seen = byKey.get(pinKey(item))
    if (!seen || item.at > seen.at) byKey.set(pinKey(item), item)
  }
  return [...byKey.values()].sort((a, b) => b.at - a.at).slice(0, cap)
}

function signature(list: readonly PinnedItem[]): string {
  return list.map((i) => `${i.type}|${i.id}|${i.title}|${i.url}|${i.at}`).join('\n')
}

function syncedFlag(tenantId: string, userId: string): string {
  return `qvera.pinsSynced.${tenantId}.${userId}`
}

function flagSet(flag: string): boolean {
  try {
    return localStorage.getItem(flag) === '1'
  } catch {
    return false
  }
}

function setFlag(flag: string): void {
  try {
    localStorage.setItem(flag, '1')
  } catch {
    // Blocked storage: the next load merges again, which is harmless.
  }
}

export function usePinSync(): void {
  const { user } = useAuth()
  const tenantId = user?.tenant_id
  const userId = user?.user_id

  useEffect(() => {
    if (!tenantId || !userId) return
    let cancelled = false
    const keys: Record<PinKind, string> = {
      favourites: pinStorageKey('favourites', tenantId, userId),
      recents: pinStorageKey('recents', tenantId, userId),
    }
    const lastSynced: Partial<Record<PinKind, string>> = {}
    const timers: Partial<Record<PinKind, ReturnType<typeof setTimeout>>> = {}
    let unsubscribe: (() => void) | null = null

    const upload = (kind: PinKind) => {
      const items = readPinned(keys[kind])
      const sig = signature(items)
      if (sig === lastSynced[kind]) return
      savePins(kind, [...items]).then(
        () => {
          lastSynced[kind] = sig
        },
        () => {
          // Offline or refused: keep the browser copy; the next change tries again.
        },
      )
    }

    const onChange = () => {
      for (const kind of KINDS) {
        if (signature(readPinned(keys[kind])) === lastSynced[kind]) continue
        clearTimeout(timers[kind])
        timers[kind] = setTimeout(() => upload(kind), UPLOAD_DELAY_MS)
      }
    }

    getPins().then(
      (server) => {
        if (cancelled) return
        const flag = syncedFlag(tenantId, userId)
        const first = !flagSet(flag)
        for (const kind of KINDS) {
          const remote = server[kind] ?? []
          const local = readPinned(keys[kind])
          const next = first ? mergePins(local, remote, CAP[kind]) : remote.slice(0, CAP[kind])
          if (signature(next) !== signature(local)) updatePinned(keys[kind], () => next)
          lastSynced[kind] = signature(remote)
          if (signature(next) !== signature(remote)) upload(kind)
        }
        if (first) setFlag(flag)
        unsubscribe = subscribePinned(onChange)
      },
      () => {
        // Server unreachable: stay on the browser copy and upload nothing this session.
      },
    )

    return () => {
      cancelled = true
      unsubscribe?.()
      for (const kind of KINDS) clearTimeout(timers[kind])
    }
  }, [tenantId, userId])
}
