/**
 * 页面切换时保留组件状态（仅内存，不跨刷新）。
 *
 * 用于 EngineeringScanner：选中的目录 handle / 文件列表 / 上传进度都在
 * 组件本地 state 里，切换页面或 SWE.2↔SWE.3 时组件卸载，回来后这些内容
 * 会丢失。按 cacheKey + field 缓存在模块级 Map 中，重新挂载时恢复。
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import type { Dispatch, SetStateAction } from 'react'

const caches = new Map<string, Record<string, any>>()

function bucket(cacheKey: string): Record<string, any> {
  let b = caches.get(cacheKey)
  if (!b) {
    b = {}
    caches.set(cacheKey, b)
  }
  return b
}

export function clearCachedState(cacheKey: string) {
  caches.delete(cacheKey)
}

export function useCachedState<T>(
  cacheKey: string,
  field: string,
  initial: T | (() => T),
): [T, Dispatch<SetStateAction<T>>] {
  const resolveInitial = () =>
    typeof initial === 'function' ? (initial as () => T)() : initial

  const [value, setValue] = useState<T>(() => {
    const b = bucket(cacheKey)
    if (!(field in b)) b[field] = resolveInitial()
    return b[field] as T
  })

  const prevKeyRef = useRef(cacheKey)
  useEffect(() => {
    if (prevKeyRef.current === cacheKey) return
    prevKeyRef.current = cacheKey
    const b = bucket(cacheKey)
    if (!(field in b)) b[field] = resolveInitial()
    setValue(b[field] as T)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cacheKey, field])

  const set = useCallback<Dispatch<SetStateAction<T>>>((next) => {
    const b = bucket(cacheKey)
    const prev = (field in b ? b[field] : resolveInitial()) as T
    const nextValue = typeof next === 'function' ? (next as (p: T) => T)(prev) : next
    b[field] = nextValue
    setValue(nextValue)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cacheKey, field])

  return [value, set]
}
