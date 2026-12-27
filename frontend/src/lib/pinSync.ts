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
 *    another machine stays removed, except for a change this browser has not uploaded yet
 *    (a reload inside the upload delay), which is merged in instead of dropped;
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

/** Set while a change has not reached the server, so a reload inside the upload delay cannot lose it. */
function dirtyFlag(kind: PinKind, tenantId: string, userId: string): string {
  return `qvera.pinsDirty.${kind}.${tenantId}.${userId}`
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

function clearFlag(flag: string): void {
  try {
    localStorage.removeItem(flag)
  } catch {
    // Blocked storage: the next load merges once more, which is harmless.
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
    // What this browser held when the hook started, to tell a change made while the first
    // load is still pending from the copy that was already there.
    const initial: Record<PinKind, string> = {
      favourites: signature(readPinned(keys.favourites)),
      recents: signature(readPinned(keys.recents)),
    }
    let loaded = false

    const upload = (kind: PinKind) => {
      const items = readPinned(keys[kind])
      const sig = signature(items)
      if (sig === lastSynced[kind]) return
      savePins(kind, [...items]).then(
        () => {
          lastSynced[kind] = sig
          if (signature(readPinned(keys[kind])) === sig) clearFlag(dirtyFlag(kind, tenantId, userId))
        },
        () => {
          // Offline or refused: keep the browser copy; the next change tries again.
        },
      )
    }

    const onChange = () => {
      for (const kind of KINDS) {
        const sig = signature(readPinned(keys[kind]))
        if (loaded ? sig === lastSynced[kind] : sig === initial[kind]) continue
        setFlag(dirtyFlag(kind, tenantId, userId))
        // Before the first load there is nothing to compare with; the load merges and uploads.
        if (!loaded) continue
        clearTimeout(timers[kind])
        timers[kind] = setTimeout(() => upload(kind), UPLOAD_DELAY_MS)
      }
    }
    const unsubscribe = subscribePinned(onChange)

    getPins().then(
      (server) => {
        if (cancelled) return
        const flag = syncedFlag(tenantId, userId)
        const first = !flagSet(flag)
        for (const kind of KINDS) {
          const remote = server[kind] ?? []
          const local = readPinned(keys[kind])
          const unsaved = flagSet(dirtyFlag(kind, tenantId, userId)) || signature(local) !== initial[kind]
          const next = first || unsaved ? mergePins(local, remote, CAP[kind]) : remote.slice(0, CAP[kind])
          if (signature(next) !== signature(local)) updatePinned(keys[kind], () => next)
          lastSynced[kind] = signature(remote)
          if (signature(next) !== signature(remote)) upload(kind)
        }
        if (first) setFlag(flag)
        loaded = true
      },
      () => {
        // Server unreachable: stay on the browser copy and upload nothing this session.
      },
    )

    return () => {
      cancelled = true
      unsubscribe()
      for (const kind of KINDS) clearTimeout(timers[kind])
    }
  }, [tenantId, userId])
}
