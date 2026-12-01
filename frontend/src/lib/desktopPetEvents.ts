const CHANNEL = 'tsp-desktop-pet-activity'
export type DesktopPetActivity = 'training.round_done' | 'research.journal_logged'

export function publishDesktopPetActivity(kind: DesktopPetActivity) {
  if (typeof BroadcastChannel === 'undefined') return
  const channel = new BroadcastChannel(CHANNEL)
  channel.postMessage(kind)
  channel.close()
}

export function subscribeDesktopPetActivity(onActivity: (kind: DesktopPetActivity) => void) {
  if (typeof BroadcastChannel === 'undefined') return
  const channel = new BroadcastChannel(CHANNEL)
  channel.onmessage = ({ data }) => {
    if (data === 'training.round_done' || data === 'research.journal_logged') onActivity(data)
  }
  return () => channel.close()
}
