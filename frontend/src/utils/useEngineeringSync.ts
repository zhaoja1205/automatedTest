/**
 * 工程代码共享状态同步：
 * - 上传/清空/finish 后广播，同源其它标签页重新拉 engineering/state
 * - 进入 swe2/swe3、窗口重新获得焦点/可见时刷新
 * - 只回填 push_d.engineering / scan_indices，不整包重载 aspice
 */
import { useEffect } from 'react'
import { getEngineeringState } from '../api/aspiceApi'
import { useAspiceStore } from '../stores/useAspiceStore'
import type { EngineeringState } from '../types/aspice'

const channelName = (projectId: string) => `engineering:${projectId}`
const storageKey = (projectId: string) => `engineering:${projectId}:ping`

export function notifyEngineeringChanged(projectId: string) {
  if (!projectId) return
  try {
    if (typeof BroadcastChannel !== 'undefined') {
      const ch = new BroadcastChannel(channelName(projectId))
      ch.postMessage({ type: 'changed', at: Date.now() })
      ch.close()
    }
  } catch { /* ignore */ }
  try {
    localStorage.setItem(storageKey(projectId), String(Date.now()))
  } catch { /* ignore */ }
}

function subscribeEngineeringChanged(projectId: string, cb: () => void) {
  let ch: BroadcastChannel | null = null
  try {
    if (typeof BroadcastChannel !== 'undefined') {
      ch = new BroadcastChannel(channelName(projectId))
      ch.onmessage = () => cb()
    }
  } catch { /* ignore */ }
  const onStorage = (e: StorageEvent) => {
    if (e.key === storageKey(projectId)) cb()
  }
  window.addEventListener('storage', onStorage)
  return () => {
    try { ch?.close() } catch { /* ignore */ }
    window.removeEventListener('storage', onStorage)
  }
}

/** 拉取最新工程状态并回填 store（不整体重载 aspice） */
export async function refreshEngineeringState(
  projectId: string,
): Promise<EngineeringState | null> {
  if (!projectId) return null
  const res = await getEngineeringState(projectId)
  useAspiceStore.getState().applyEngineeringState(res.data)
  return res.data
}

/** swe2/swe3 阶段挂载：进入阶段、跨标签页事件、窗口重新聚焦时同步工程状态 */
export function useEngineeringSync(projectId: string | null | undefined) {
  useEffect(() => {
    if (!projectId) return
    let alive = true
    const run = () => {
      refreshEngineeringState(projectId)
        .catch(() => { /* 状态刷新失败不打断编辑 */ })
    }
    run()
    const unsub = subscribeEngineeringChanged(projectId, () => {
      if (alive) run()
    })
    const onVisible = () => {
      if (document.visibilityState === 'visible') run()
    }
    const onFocus = () => run()
    document.addEventListener('visibilitychange', onVisible)
    window.addEventListener('focus', onFocus)
    return () => {
      alive = false
      unsub()
      document.removeEventListener('visibilitychange', onVisible)
      window.removeEventListener('focus', onFocus)
    }
  }, [projectId])
}
