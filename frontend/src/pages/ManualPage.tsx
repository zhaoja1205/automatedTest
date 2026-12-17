/**
 * 说明书页面
 *
 * 一个页面承载多个条目（YUV 抓图、测试步骤编写规则、热插拔自动化、工作区配置、日志草稿箱），后续新增条目
 * 只需在 ENTRY_ITEMS 里追加一项，条目内容放到 components/manual/ 下。
 *
 * 选中的页签与各页签的滚动位置保存在 sessionStorage，切换页面后重新进入或刷新页面时恢复，
 * 避免每次进入都被复位到第一个页签与顶部。
 */
import { useEffect, useRef, useState } from 'react'
import { Card, Tabs, Typography } from 'antd'
import { sessionId } from '../api/axios'
import YuvCaptureManual from '../components/manual/YuvCaptureManual'
import HotplugAutomationManual from '../components/manual/HotplugAutomationManual'
import WorkspaceConfigManual from '../components/manual/WorkspaceConfigManual'
import LogDraftBoxManual from '../components/manual/LogDraftBoxManual'
import { TestStepRulesContent } from '../components/TestStepRulesModal'

const { Title } = Typography

const ENTRY_ITEMS = [
  { key: 'yuv', label: 'YUV 抓图', children: <YuvCaptureManual /> },
  {
    key: 'step-rules',
    label: '测试步骤编写',
    children: <TestStepRulesContent />,
  },
  {
    key: 'hotplug',
    label: '热插拔自动化',
    children: <HotplugAutomationManual />,
  },
  {
    key: 'workspace',
    label: '工作区配置',
    children: <WorkspaceConfigManual />,
  },
  {
    key: 'log-draft',
    label: '日志草稿箱',
    children: <LogDraftBoxManual />,
  },
]

/**
 * 选中页签与各页签滚动位置存放在 sessionStorage，切换页面后重新进入或刷新页面时恢复。
 * key 带上 sessionId：与当前标签页会话同生命周期，新标签页不会套用旧的视图状态。
 */
const MANUAL_VIEW_STORAGE_KEY = `automatedTest.manualView.${sessionId}`

const DEFAULT_ACTIVE_KEY = ENTRY_ITEMS[0].key

interface ManualViewState {
  /** 当前选中的条目页签 key */
  activeKey: string
  /** 条目页签 key → 内容区（.page-content）的纵向滚动距离 */
  scrollTopByTab: Record<string, number>
}

/** 读取滚动距离：只接受有限非负数 */
const parseScrollTop = (value: unknown): number =>
  typeof value === 'number' && Number.isFinite(value) ? Math.max(0, Math.floor(value)) : 0

/** 读取上次选中的页签与各页签滚动位置；无数据或损坏时回退到默认值 */
const loadManualViewState = (): ManualViewState => {
  const fallback: ManualViewState = { activeKey: DEFAULT_ACTIVE_KEY, scrollTopByTab: {} }
  try {
    if (typeof sessionStorage === 'undefined') return fallback
    const raw = sessionStorage.getItem(MANUAL_VIEW_STORAGE_KEY)
    if (!raw) return fallback
    const parsed = JSON.parse(raw) as Partial<ManualViewState>
    const validKeys = new Set(ENTRY_ITEMS.map(item => item.key))
    const activeKey = typeof parsed.activeKey === 'string' && validKeys.has(parsed.activeKey)
      ? parsed.activeKey
      : DEFAULT_ACTIVE_KEY
    const scrollTopByTab: Record<string, number> = {}
    const rawScroll = parsed.scrollTopByTab
    if (rawScroll && typeof rawScroll === 'object' && !Array.isArray(rawScroll)) {
      for (const [key, value] of Object.entries(rawScroll)) {
        if (validKeys.has(key)) scrollTopByTab[key] = parseScrollTop(value)
      }
    }
    return { activeKey, scrollTopByTab }
  } catch {
    return fallback
  }
}

/** 写回选中页签与滚动位置（隐私模式/存储已满等场景静默降级） */
const saveManualViewState = (state: ManualViewState) => {
  try {
    if (typeof sessionStorage === 'undefined') return
    sessionStorage.setItem(MANUAL_VIEW_STORAGE_KEY, JSON.stringify(state))
  } catch {
    // 忽略存储失败，不影响页面使用
  }
}

export default function ManualPage() {
  const [initialState] = useState(loadManualViewState)
  const [activeKey, setActiveKey] = useState(initialState.activeKey)
  const viewStateRef = useRef<ManualViewState>({
    activeKey: initialState.activeKey,
    scrollTopByTab: { ...initialState.scrollTopByTab },
  })
  const activeKeyRef = useRef(initialState.activeKey)
  // 最近一次确认过的滚动位置。离开页面时 DOM 内容可能已被下一个页面替换、scrollTop 被浏览器截断，
  // 写回时使用这个缓存值，而不是卸载瞬间读取的实时值
  const lastScrollTopRef = useRef(initialState.scrollTopByTab[initialState.activeKey] ?? 0)
  // 页面根节点：用于判断当前内容是否仍在页面中（路由切换时旧内容先被移除）
  const wrapperRef = useRef<HTMLDivElement | null>(null)
  // 恢复滚动期间忽略滚动事件，避免布局尚未稳定时把被截断的位置写回
  const restoringRef = useRef(false)
  // 每次恢复递增：切换页签时取消上一次尚未执行的恢复
  const restoreTokenRef = useRef(0)
  // 滚动写回的防抖定时器：切换页签前先清掉，避免把上一个页签的位置写到新页签
  const scrollTimerRef = useRef<number | undefined>(undefined)
  // 内容区滚动容器（页面挂载时查找一次，卸载时移除监听）
  const pageContentRef = useRef<HTMLElement | null>(null)

  /** 把某个页签的滚动位置写回视图状态与 sessionStorage */
  const saveScrollForTab = (key: string, top: number) => {
    const next = Math.max(0, Math.floor(top))
    if (viewStateRef.current.scrollTopByTab[key] === next) return
    viewStateRef.current.scrollTopByTab[key] = next
    saveManualViewState(viewStateRef.current)
  }

  /** 等内容区布局完成后，恢复指定页签上次的滚动位置（未记录过的页签回到顶部） */
  const restoreScroll = (key: string, pageContent: HTMLElement | null) => {
    const token = ++restoreTokenRef.current
    const target = viewStateRef.current.scrollTopByTab[key] ?? 0
    lastScrollTopRef.current = target
    if (!pageContent) return
    restoringRef.current = true
    // 最多尝试若干帧：页签内容刚渲染时高度可能还在变化，滚动会被截断，需要再试
    const maxAttempts = 8
    let attempts = 0
    const apply = () => {
      if (token !== restoreTokenRef.current) return
      pageContent.scrollTop = target
      attempts += 1
      const maxScrollable = Math.max(0, pageContent.scrollHeight - pageContent.clientHeight)
      const applied = Math.min(target, maxScrollable)
      const settled = Math.abs(pageContent.scrollTop - applied) <= 1
      // 内容高度足够且已滚动到目标位置（或目标本身超出最大可滚动距离）后，再等一帧释放屏蔽，
      // 因为编程式设置 scrollTop 触发的 scroll 事件在下一帧派发
      if ((settled && applied >= target) || attempts >= maxAttempts) {
        requestAnimationFrame(() => {
          if (token !== restoreTokenRef.current) return
          restoringRef.current = false
        })
        return
      }
      requestAnimationFrame(apply)
    }
    requestAnimationFrame(() => {
      if (token !== restoreTokenRef.current) return
      requestAnimationFrame(apply)
    })
  }

  // 首次进入 / 刷新：恢复上次选中的页签对应的滚动位置；离开时保存当前滚动位置
  useEffect(() => {
    const pageContent = document.querySelector<HTMLElement>('.page-content')
    if (!pageContent) return
    pageContentRef.current = pageContent

    const handleScroll = () => {
      if (restoringRef.current) return
      // 内容已被移除（路由切换中）：此时的 scrollTop 是浏览器截断后的值，不能写回
      if (!wrapperRef.current?.isConnected) return
      const key = activeKeyRef.current
      const top = Math.max(0, Math.floor(pageContent.scrollTop))
      lastScrollTopRef.current = top
      window.clearTimeout(scrollTimerRef.current)
      scrollTimerRef.current = window.setTimeout(() => saveScrollForTab(key, top), 150)
    }
    const flushScroll = () => {
      window.clearTimeout(scrollTimerRef.current)
      // 恢复尚未完成时不写回，存储里的值仍是目标位置
      if (restoringRef.current) return
      // 页面仍在时（如 pagehide）读实时值；卸载时内容已被替换，退回最后一次观测到的位置
      if (wrapperRef.current?.isConnected) {
        lastScrollTopRef.current = Math.max(0, Math.floor(pageContent.scrollTop))
      }
      saveScrollForTab(activeKeyRef.current, lastScrollTopRef.current)
    }

    restoreScroll(activeKeyRef.current, pageContent)

    pageContent.addEventListener('scroll', handleScroll, { passive: true })
    window.addEventListener('pagehide', flushScroll)
    return () => {
      window.clearTimeout(scrollTimerRef.current)
      // 先保存当前滚动位置，再解除恢复屏蔽
      flushScroll()
      restoreTokenRef.current += 1
      restoringRef.current = false
      pageContentRef.current = null
      pageContent.removeEventListener('scroll', handleScroll)
      window.removeEventListener('pagehide', flushScroll)
    }
    // 仅在页面挂载 / 卸载时执行一次
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const handleTabChange = (key: string) => {
    if (key === activeKeyRef.current) return
    const pageContent = pageContentRef.current
    // 切换前先清掉待执行的防抖写回，并记录当前页签的滚动位置
    window.clearTimeout(scrollTimerRef.current)
    if (!restoringRef.current) {
      if (pageContent && wrapperRef.current?.isConnected) {
        lastScrollTopRef.current = Math.max(0, Math.floor(pageContent.scrollTop))
      }
      saveScrollForTab(activeKeyRef.current, lastScrollTopRef.current)
    }
    activeKeyRef.current = key
    viewStateRef.current.activeKey = key
    saveManualViewState(viewStateRef.current)
    setActiveKey(key)
    // 等新页签内容渲染后再恢复该页签上次的滚动位置
    restoreScroll(key, pageContent)
  }

  return (
    <div ref={wrapperRef} style={{ maxWidth: 1180 }}>
      <Title level={4} style={{ margin: '0 0 12px' }}>说明书</Title>

      <Card size="small" styles={{ body: { padding: '4px 12px 12px' } }}>
        <Tabs activeKey={activeKey} onChange={handleTabChange} items={ENTRY_ITEMS} />
      </Card>
    </div>
  )
}
