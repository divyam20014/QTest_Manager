import { apiFetch } from '@/api/client'
import type { PinnedItem } from '@/lib/pinnedItems'

export type PinKind = 'favourites' | 'recents'

export interface PinLists {
  favourites: PinnedItem[]
  recents: PinnedItem[]
}

/** The signed-in user's favourites and recents, as stored on the server (Wave 2.5). */
export function getPins(): Promise<PinLists> {
  return apiFetch<PinLists>('/me/pins')
}

/** Replace one whole list. */
export function savePins(kind: PinKind, items: PinnedItem[]): Promise<{ items: PinnedItem[] }> {
  return apiFetch<{ items: PinnedItem[] }>(`/me/pins/${kind}`, {
    method: 'PUT',
    body: JSON.stringify({ items }),
  })
}
