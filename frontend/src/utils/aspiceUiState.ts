/**
 * ASPICE 阶段 UI 展开状态持久化。
 *
 * 阶段组件在切换页面 / 切换阶段时会卸载，Collapse 的 activeKey 若只放
 * 组件本地 state，回来后会回到默认值（之前展开的下拉全部合上）。
 * 这里按「项目 + 作用域」存到 sessionStorage，切回来仍保持展开状态。
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import type { Dispatch, SetStateAction } from 'react'

const STORAGE_PREFIX = 'aspice:ui:collapse:'

function readKeys(scopeKey: string, fallback: string[]): string[] {
  try {
    const raw = sessionStorage.getItem(STORAGE_PREFIX + scopeKey)
    if (raw != null) {
      const parsed = JSON.parse(raw)
      if (Array.isArray(parsed)) {
        return parsed.filter((k): k is string => typeof k === 'string')
      }
    }
  } catch { /* 隐私模式 / 存储不可用时静默降级 */ }
  return fallback
}

function writeKeys(scopeKey: string, keys: string[]) {
  try {
    sessionStorage.setItem(STORAGE_PREFIX + scopeKey, JSON.stringify(keys))
  } catch { /* ignore */ }
}

/** antd Collapse onChange 的 key 可能是 string 或 string[]，统一成数组。 */
export function toKeyArray(key: string | string[]): string[] {
  return Array.isArray(key) ? key : key ? [key] : []
}

export function useCollapseKeys(
  scopeKey: string,
  fallback: string[] = [],
): [string[], Dispatch<SetStateAction<string[]>>] {
  const fallbackRef = useRef(fallback)
  const [keys, setKeys] = useState<string[]>(() => readKeys(scopeKey, fallbackRef.current))
  const prevScopeRef = useRef(scopeKey)

  // 切换项目时 scopeKey 变化，重新读取对应项目的展开状态
  useEffect(() => {
    if (prevScopeRef.current === scopeKey) return
    prevScopeRef.current = scopeKey
    setKeys(readKeys(scopeKey, fallbackRef.current))
  }, [scopeKey])

  const update = useCallback<Dispatch<SetStateAction<string[]>>>((next) => {
    setKeys((prev) => {
      const value = typeof next === 'function' ? next(prev) : next
      writeKeys(scopeKey, value)
      return value
    })
  }, [scopeKey])

  return [keys, update]
}
