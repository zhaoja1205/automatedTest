/**
 * 单条用例的多终端执行日志组件。
 *
 * 多个终端的日志支持两种查看方式：
 * - 页签切换：顶部页签选择要查看的终端，一次只看一个终端；
 * - 并列展示：各终端面板并排（自动换行）同时展示。
 *
 * 与用例表格的日志弹窗保持一致的证据行高亮：
 * - 默认高亮 AI 判定摘录的证据行（按内容宽松匹配）；
 * - 支持「手动选择高亮行」：点击或按住拖拽选择连续日志行（按行号精确匹配），
 *   手动选择非空时覆盖 AI 证据，选择结果通过 onManualEvidenceChange 保存。
 *
 * 实时执行时自动跟随最新输出，用户向上滚动后暂停跟随并给出「回到最新」；
 * 每个终端可单独复制 / 下载日志。
 */
import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import {
  Alert, Button, Empty, Segmented, Space, Spin, Tabs, Tag, Tooltip, Typography, message,
} from 'antd'
import {
  CopyOutlined, DownloadOutlined, HighlightOutlined, LoadingOutlined, RollbackOutlined,
} from '@ant-design/icons'
import type { ManualEvidencePayload } from '../api/axios'
import type { TerminalLogPane } from '../types'
import { stripTerminalControl } from '../utils/terminalLogFormat'

export type TerminalLayoutMode = 'tabs' | 'split'

/** 终端展示方式持久化到浏览器，刷新后沿用上次的选择 */
const LAYOUT_STORAGE_KEY = 'automatedTest.caseTerminalLayout'

const loadLayoutMode = (): TerminalLayoutMode => {
  try {
    if (typeof localStorage === 'undefined') return 'tabs'
    return localStorage.getItem(LAYOUT_STORAGE_KEY) === 'split' ? 'split' : 'tabs'
  } catch {
    return 'tabs'
  }
}

const saveLayoutMode = (mode: TerminalLayoutMode) => {
  try {
    if (typeof localStorage === 'undefined') return
    localStorage.setItem(LAYOUT_STORAGE_KEY, mode)
  } catch {
    // 隐私模式 / 存储已满时静默降级
  }
}

/** 并列展示时各终端的宽度占比（按终端数量分别记忆），单位为比例，总和为 1 */
const SPLIT_WIDTHS_STORAGE_KEY = 'automatedTest.caseTerminalSplitWidths'
const MIN_PANE_RATIO = 0.12
/** 并列终端之间拖动分隔条的宽度（px），与 CSS 中 .case-terminal-splitter 一致 */
const SPLITTER_WIDTH = 10

const equalRatios = (count: number): number[] =>
  Array.from({ length: count }, () => (count > 0 ? 1 / count : 0))

const normalizeRatios = (ratios: number[], count: number): number[] => {
  if (count <= 0) return []
  if (ratios.length !== count) return equalRatios(count)
  const valid = ratios.every((value) => Number.isFinite(value) && value > 0)
  if (!valid) return equalRatios(count)
  const total = ratios.reduce((sum, value) => sum + value, 0)
  return total > 0 ? ratios.map((value) => value / total) : equalRatios(count)
}

const loadSplitRatios = (count: number): number[] => {
  try {
    if (typeof localStorage === 'undefined' || count <= 1) return equalRatios(count)
    const raw = localStorage.getItem(SPLIT_WIDTHS_STORAGE_KEY)
    if (!raw) return equalRatios(count)
    const parsed = JSON.parse(raw) as Record<string, unknown>
    const saved = parsed?.[String(count)]
    if (!Array.isArray(saved)) return equalRatios(count)
    return normalizeRatios(saved.map((value) => Number(value)), count)
  } catch {
    return equalRatios(count)
  }
}

const saveSplitRatios = (count: number, ratios: number[]) => {
  try {
    if (typeof localStorage === 'undefined' || count <= 1) return
    const raw = localStorage.getItem(SPLIT_WIDTHS_STORAGE_KEY)
    const parsed = raw ? JSON.parse(raw) as Record<string, unknown> : {}
    parsed[String(count)] = ratios
    localStorage.setItem(SPLIT_WIDTHS_STORAGE_KEY, JSON.stringify(parsed))
  } catch {
    // 隐私模式 / 存储已满时静默降级
  }
}

interface PaneItem {
  key: string
  label: string
  content: string
  index: number
}

interface HighlightTheme {
  label: string
  color: string
  background: string
  border: string
}

/** 归一化文本，便于把证据行与实际日志行做宽松匹配 */
function normalizeLine(value: string): string {
  return value.replace(/\s+/g, ' ').trim()
}

/** 按行号选择时使用的行标识：JSON [终端标签, 1 起始行号] */
function makeLineId(label: string, index: number): string {
  return JSON.stringify([label || '', index + 1])
}

function parseLineId(id: string): { label: string; index: number } | null {
  try {
    const parsed: unknown = JSON.parse(id)
    if (!Array.isArray(parsed) || parsed.length < 2) return null
    const lineNo = Number(parsed[1])
    if (!Number.isFinite(lineNo) || lineNo < 1) return null
    return { label: String(parsed[0] ?? ''), index: lineNo - 1 }
  } catch {
    return null
  }
}

/** 日志文本按行拆分（与日志弹窗一致：剔除终端控制序列并归一换行） */
const splitLines = (text: string) =>
  stripTerminalControl(text).replace(/\r\n?/g, '\n').split('\n')

/** 单个终端面板：标题栏（标签 / 字符数 / 复制 / 下载）+ 自动滚动的输出区 */
function TerminalPaneView({
  label,
  text,
  running,
  active = true,
  isHighlighted,
  highlightTheme,
  manualMode,
  selectable,
  onLineMouseDown,
  onLineMouseEnter,
}: {
  label: string
  text: string
  running: boolean
  /** 页签模式下当前页签是否可见：切到该页签时重新滚动到最新 */
  active?: boolean
  isHighlighted: (line: string, lineId: string) => boolean
  highlightTheme: HighlightTheme
  manualMode: boolean
  selectable: boolean
  onLineMouseDown?: (
    event: React.MouseEvent<HTMLDivElement>,
    label: string,
    lineId: string,
    index: number,
    lineIds: string[],
  ) => void
  onLineMouseEnter?: (label: string, index: number) => void
}) {
  const bodyRef = useRef<HTMLDivElement>(null)
  const [follow, setFollow] = useState(true)

  useEffect(() => {
    if (!running || !follow || !active) return
    const el = bodyRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [text, running, follow, active])

  const handleScroll = () => {
    const el = bodyRef.current
    if (!el) return
    setFollow(el.scrollHeight - el.scrollTop - el.clientHeight < 48)
  }

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      message.success(`已复制 ${label} 日志`)
    } catch {
      message.error('复制失败，请手动选择文本')
    }
  }

  const handleDownload = () => {
    const blob = new Blob([text], { type: 'text/plain;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `${label}.term.log`
    link.click()
    URL.revokeObjectURL(url)
  }

  const lines = splitLines(text)
  const lineIds = lines.map((_, index) => makeLineId(label, index))
  const showLineNumbers = manualMode

  return (
    <div className="case-terminal-pane">
      <div className="case-terminal-pane-header">
        <Space size={6} style={{ minWidth: 0 }}>
          <span
            className="case-terminal-dot"
            style={{
              background: running ? '#36b37e' : '#6b7280',
              boxShadow: running ? '0 0 6px #36b37e' : undefined,
            }}
          />
          <span className="case-terminal-label">{label}</span>
          <span className="case-terminal-chars">{text.length.toLocaleString()} 字符</span>
        </Space>
        <Space size={2}>
          <Tooltip title="复制该终端日志">
            <Button
              type="text"
              size="small"
              icon={<CopyOutlined />}
              disabled={!text}
              onClick={() => void handleCopy()}
              style={{ color: '#9aa4b2' }}
            />
          </Tooltip>
          <Tooltip title="下载该终端日志">
            <Button
              type="text"
              size="small"
              icon={<DownloadOutlined />}
              disabled={!text}
              onClick={handleDownload}
              style={{ color: '#9aa4b2' }}
            />
          </Tooltip>
        </Space>
      </div>
      <div
        ref={bodyRef}
        onScroll={handleScroll}
        className="case-terminal-body"
        // 手动选择模式下禁用原生文本选择，避免拖拽时选中整段日志文本
        style={manualMode ? { userSelect: 'none' } : undefined}
      >
        {!text ? (
          <span style={{ color: '#5c6773' }}>
            {running ? '等待该终端输出...' : '该终端暂无日志输出'}
          </span>
        ) : lines.map((line, index) => {
          const lineId = lineIds[index]
          const highlighted = isHighlighted(line, lineId)
          const clickable = manualMode && selectable
          return (
            <div
              key={index}
              className={clickable ? 'case-log-select-line' : undefined}
              onMouseDown={clickable
                ? (event) => onLineMouseDown?.(event, label, lineId, index, lineIds)
                : undefined}
              onMouseEnter={clickable ? () => onLineMouseEnter?.(label, index) : undefined}
              style={{
                ...(highlighted
                  ? {
                      color: highlightTheme.color,
                      background: highlightTheme.background,
                      boxShadow: `inset 2px 0 0 ${highlightTheme.border}`,
                    }
                  : {}),
                ...(showLineNumbers ? { display: 'flex', gap: 8 } : {}),
              }}
            >
              {showLineNumbers && (
                <span className="case-log-line-no">{index + 1}</span>
              )}
              <span style={showLineNumbers ? { flex: 1, minWidth: 0 } : undefined}>
                {line || ' '}
              </span>
            </div>
          )
        })}
      </div>
      {running && !follow && (
        <div className="case-terminal-follow">
          <Button
            type="link"
            size="small"
            icon={<RollbackOutlined />}
            onClick={() => setFollow(true)}
            style={{ color: '#69b1ff', padding: 0 }}
          >
            回到最新
          </Button>
        </div>
      )}
    </div>
  )
}

interface Props {
  /** 各终端日志（label 为终端标签，content 为日志文本） */
  panes: TerminalLogPane[]
  loading?: boolean
  error?: string
  /** 用例正在执行：实时日志会自动跟随最新输出 */
  running?: boolean
  title?: React.ReactNode
  /** 标题栏右侧的额外操作按钮（刷新等） */
  extra?: React.ReactNode
  /** 没有任何终端日志时的空状态文案 */
  emptyText?: string
  /** 辅助提示（例如后端返回的说明） */
  note?: string
  /** AI 判定状态（Pass / Fail / Review 等），决定证据行高亮颜色 */
  status?: string
  /** AI 判定时摘录的证据行，用于高亮 */
  evidence?: string[]
  /** 用户手动选择的高亮行内容快照（旧记录兼容，用于转换为行号标识） */
  manualEvidence?: string[]
  /** 按行号选择的行标识（JSON [终端标签, 行号]） */
  manualEvidenceLines?: string[]
  /** 提供时允许手动选择高亮行并保存选择结果 */
  onManualEvidenceChange?: (payload: ManualEvidencePayload) => void | Promise<void>
  /** 执行进行中禁止手动选择高亮行 */
  manualDisabled?: boolean
}

export default function CaseTerminalLog({
  panes,
  loading = false,
  error = '',
  running = false,
  title = '执行日志',
  extra,
  emptyText = '该用例暂无执行日志',
  note = '',
  status = '',
  evidence,
  manualEvidence,
  manualEvidenceLines,
  onManualEvidenceChange,
  manualDisabled = false,
}: Props) {
  const [mode, setMode] = useState<TerminalLayoutMode>(loadLayoutMode)
  const [activeKey, setActiveKey] = useState('')
  /** 并列展示时各终端的宽度占比，按终端数量记忆 */
  const [splitRatios, setSplitRatios] = useState<number[]>(() => equalRatios(panes.length))
  const splitContainerRef = useRef<HTMLDivElement>(null)
  const splitDragRef = useRef<(() => void) | null>(null)
  const [splitResizing, setSplitResizing] = useState(false)
  const splitCount = panes.length

  // ===== 高亮行状态 =====
  /** 按行号选择的高亮行标识（JSON [终端标签, 行号]） */
  const [manualLineIds, setManualLineIds] = useState<string[]>([])
  /** 是否处于「点击日志行选择高亮」模式 */
  const [manualMode, setManualMode] = useState(false)
  const [manualDirty, setManualDirty] = useState(false)
  const [manualSaving, setManualSaving] = useState(false)
  /** 拖拽选择区间：记录起点所在终端、起点行、区间内所有行的标识，以及按下时的选择基线 */
  const dragSelectionRef = useRef<{
    label: string
    startIndex: number
    lineIds: string[]
    remove: boolean
    baseLineIds: string[]
  } | null>(null)

  const items = useMemo<PaneItem[]>(
    () => panes.map((pane, index) => ({
      key: `terminal-${index}`,
      label: pane.label || '',
      content: pane.content || '',
      index,
    })),
    [panes],
  )

  // 当前选中的页签不存在（切换用例 / 终端列表变化）时回退到第一个终端
  const effectiveActiveKey = items.some((item) => item.key === activeKey)
    ? activeKey
    : (items[0]?.key || '')

  const changeMode = (next: TerminalLayoutMode) => {
    setMode(next)
    saveLayoutMode(next)
  }

  // 终端数量变化（切换用例 / 终端增减）时读取对应数量的宽度记忆，否则恢复均分
  useEffect(() => {
    setSplitRatios(loadSplitRatios(splitCount))
  }, [splitCount])

  // 组件卸载时清理并列终端的拖动监听
  useEffect(() => () => {
    splitDragRef.current?.()
  }, [])

  /** 拖动相邻两个终端之间的分隔条：只调整这两个终端的宽度，其余保持不变 */
  const startSplitDrag = (
    event: React.MouseEvent<HTMLDivElement>,
    index: number,
  ) => {
    if (event.button !== 0) return
    event.preventDefault()
    const container = splitContainerRef.current
    if (!container || splitRatios.length !== splitCount) return
    const rect = container.getBoundingClientRect()
    // 分隔条本身占用的宽度不计入可分配宽度
    const splittersWidth = Math.max(0, splitCount - 1) * SPLITTER_WIDTH
    const available = Math.max(rect.width - splittersWidth, 1)
    const startX = event.clientX
    const startRatios = [...splitRatios]
    const pairTotal = startRatios[index] + startRatios[index + 1]
    setSplitResizing(true)

    let latestRatios = startRatios
    const handleMove = (moveEvent: MouseEvent) => {
      const delta = (moveEvent.clientX - startX) / available
      const minRatio = Math.min(MIN_PANE_RATIO, pairTotal / 2)
      const nextLeft = Math.min(
        pairTotal - minRatio,
        Math.max(minRatio, startRatios[index] + delta),
      )
      latestRatios = [...startRatios]
      latestRatios[index] = nextLeft
      latestRatios[index + 1] = pairTotal - nextLeft
      setSplitRatios(latestRatios)
    }
    const handleUp = () => {
      setSplitResizing(false)
      splitDragRef.current = null
      window.removeEventListener('mousemove', handleMove)
      window.removeEventListener('mouseup', handleUp)
      document.body.style.removeProperty('cursor')
      document.body.style.removeProperty('user-select')
      saveSplitRatios(splitCount, latestRatios)
    }
    splitDragRef.current = handleUp
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
    window.addEventListener('mousemove', handleMove)
    window.addEventListener('mouseup', handleUp)
  }

  /** 键盘调整分隔条：左右方向键每次移动 2%，双击恢复均分 */
  const handleSplitterKeyDown = (
    event: React.KeyboardEvent<HTMLDivElement>,
    index: number,
  ) => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
    event.preventDefault()
    if (splitRatios.length !== splitCount) return
    const delta = event.key === 'ArrowRight' ? 0.02 : -0.02
    const startRatios = [...splitRatios]
    const pairTotal = startRatios[index] + startRatios[index + 1]
    const minRatio = Math.min(MIN_PANE_RATIO, pairTotal / 2)
    const nextLeft = Math.min(
      pairTotal - minRatio,
      Math.max(minRatio, startRatios[index] + delta),
    )
    const next = [...startRatios]
    next[index] = nextLeft
    next[index + 1] = pairTotal - nextLeft
    setSplitRatios(next)
    saveSplitRatios(splitCount, next)
  }

  const resetSplitRatios = () => {
    const next = equalRatios(splitCount)
    setSplitRatios(next)
    saveSplitRatios(splitCount, next)
  }

  // 切换用例 / 保存后同步手动高亮行，避免残留上一条用例的选择
  useEffect(() => {
    setManualLineIds(
      (manualEvidenceLines || []).map((line) => line.trim()).filter(Boolean),
    )
    setManualMode(false)
    setManualDirty(false)
    dragSelectionRef.current = null
  }, [manualEvidence, manualEvidenceLines])

  // 鼠标在组件外松开时也要结束拖拽，避免下一次进入日志行误扩展区间
  useEffect(() => {
    const finishDrag = () => {
      dragSelectionRef.current = null
    }
    window.addEventListener('mouseup', finishDrag)
    window.addEventListener('blur', finishDrag)
    return () => {
      window.removeEventListener('mouseup', finishDrag)
      window.removeEventListener('blur', finishDrag)
    }
  }, [])

  // 旧记录按内容保存的手动高亮：日志加载完成后把命中的行转换为行号标识，
  // 之后统一按行号展示与保存，不再保留按内容匹配的选择方式。
  // 保存过行号后不再转换，避免覆盖用户新选择的行；同一份旧记录只转换一次，
  // 避免实时日志刷新（items 变化）时反复重置用户刚做的选择。
  const legacyConvertedRef = useRef('')
  useEffect(() => {
    if ((manualEvidenceLines || []).some((line) => line.trim())) return
    if ((manualEvidence?.length || 0) === 0) return
    const legacyKey = (manualEvidence || []).join('\n')
    if (legacyConvertedRef.current === legacyKey) return
    const panesWithContent = items.filter((item) => (item.content || '').trim())
    // 日志尚未加载时等待下一次终端 / 聚合日志更新
    if (panesWithContent.length === 0) return
    const contents = new Set(
      (manualEvidence || []).map(normalizeLine).filter((line) => line.length > 0),
    )
    const lineIds: string[] = []
    panesWithContent.forEach((item) => {
      splitLines(item.content).forEach((line, index) => {
        if (contents.has(normalizeLine(line))) {
          lineIds.push(makeLineId(item.label, index))
        }
      })
    })
    legacyConvertedRef.current = legacyKey
    setManualLineIds(Array.from(new Set(lineIds)))
  }, [manualEvidence, manualEvidenceLines, items])

  const evidenceKeys = useMemo(
    () =>
      Array.from(
        new Set(
          (evidence || [])
            .map((item) => normalizeLine(item))
            .filter((item) => item.length >= 4),
        ),
      ),
    [evidence],
  )
  const manualLineKeys = useMemo(
    () => new Set((manualLineIds || []).map((item) => item.trim()).filter(Boolean)),
    [manualLineIds],
  )
  /** 手动选择非空时覆盖 AI 证据 */
  const usingManual = manualLineKeys.size > 0
  const isHighlightedLine = (line: string, lineId: string) => {
    const normalized = normalizeLine(line)
    // 按行号精确匹配，内容相同的其它行不会一起高亮
    if (manualLineKeys.size > 0) return manualLineKeys.has(lineId)
    if (!normalized || normalized.length < 4) return false
    // 只允许「日志行包含证据」：证据行若只是日志行的一小段（如公共前缀
    // ``nvsipl_camera: ERROR:``）不再命中，避免牵连同前缀的其它日志行。
    return evidenceKeys.some((item) => normalized.includes(item))
  }
  const highlightedCount = items.reduce(
    (sum, item) => sum + splitLines(item.content).filter(
      (line, index) => isHighlightedLine(line, makeLineId(item.label, index)),
    ).length,
    0,
  )

  const statusText = (status || '').toLowerCase()
  const isPass = statusText.includes('pass')
  const isFail = statusText.includes('fail')
  const highlightTheme: HighlightTheme = isFail
    ? {
        label: '红色',
        color: '#ffb3a7',
        background: 'rgba(255, 107, 107, 0.16)',
        border: '#ff6b6b',
      }
    : isPass
      ? {
          label: '绿色',
          color: '#9ff5c8',
          background: 'rgba(54, 179, 126, 0.16)',
          border: '#36b37e',
        }
      : {
          label: '黄色',
          color: '#ffe082',
          background: 'rgba(255, 213, 79, 0.16)',
          border: '#ffd54f',
        }

  /** 按行号标识取原始行内容，作为下载日志图片高亮的内容快照 */
  const resolveLineContent = (lineId: string): string => {
    const parsed = parseLineId(lineId)
    if (!parsed) return ''
    const pane = items.find((item) => item.label === parsed.label)
    if (!pane) return ''
    return normalizeLine(splitLines(pane.content)[parsed.index] || '')
  }

  const buildManualPayload = (lines: string[]): ManualEvidencePayload => ({
    lines,
    contents: Array.from(new Set(lines.map(resolveLineContent).filter(Boolean))),
  })

  const saveManualSelections = async (
    lines: string[] = manualLineIds,
  ): Promise<void> => {
    if (!onManualEvidenceChange) return
    setManualSaving(true)
    try {
      await onManualEvidenceChange(buildManualPayload(lines))
      setManualDirty(false)
    } finally {
      setManualSaving(false)
    }
  }

  const toggleManualMode = () => {
    if (manualMode && manualDirty) {
      void saveManualSelections().catch(() => {})
    }
    setManualMode((value) => !value)
  }

  /** 鼠标按下：单击切换单行，按住拖动则从起点扩展/收缩连续区间 */
  const startManualDrag = (
    event: React.MouseEvent<HTMLDivElement>,
    label: string,
    lineId: string,
    index: number,
    lineIds: string[],
  ) => {
    if (!manualMode || !onManualEvidenceChange) return
    if (event.button !== 0) return
    event.preventDefault()
    const selected = manualLineKeys.has(lineId)
    dragSelectionRef.current = {
      label,
      startIndex: index,
      lineIds,
      remove: selected,
      baseLineIds: [...manualLineIds],
    }
    setManualLineIds(
      selected
        ? manualLineIds.filter((item) => item !== lineId)
        : [...manualLineIds, lineId],
    )
    setManualDirty(true)
  }

  /** 拖拽经过某行：按起点到当前行的连续区间更新选择，基于按下时的基线计算；仅在同一终端内生效 */
  const extendManualDrag = (label: string, index: number) => {
    const drag = dragSelectionRef.current
    if (!drag) return
    if (drag.label !== label) return
    const start = Math.min(drag.startIndex, index)
    const end = Math.max(drag.startIndex, index)
    const rangeIds = drag.lineIds.slice(start, end + 1)
    if (drag.remove) {
      const rangeSet = new Set(rangeIds)
      setManualLineIds(drag.baseLineIds.filter((item) => !rangeSet.has(item)))
    } else {
      const next = new Set(drag.baseLineIds)
      rangeIds.forEach((item) => next.add(item))
      setManualLineIds(Array.from(next))
    }
    setManualDirty(true)
  }

  const clearManualLines = () => {
    setManualMode(false)
    setManualLineIds([])
    void saveManualSelections([]).catch(() => {})
  }

  const multiTerminal = items.length > 1
  const canManualSelect = !!onManualEvidenceChange && !manualDisabled && items.length > 0

  const manualToolbar = onManualEvidenceChange ? (
    <div className="case-terminal-toolbar">
      <Button
        size="small"
        type={manualMode ? 'primary' : 'default'}
        icon={<HighlightOutlined />}
        disabled={!canManualSelect && !manualMode}
        onClick={toggleManualMode}
      >
        {manualMode ? '完成选择' : '手动选择高亮行'}
      </Button>
      {manualMode && (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          点击或按住拖拽选择连续日志行（按行号匹配）
        </Typography.Text>
      )}
      {usingManual && (
        <Typography.Text style={{ fontSize: 12, color: '#2f54eb' }}>
          已手动选择 {manualLineKeys.size} 行（覆盖 AI 证据）
        </Typography.Text>
      )}
      {manualDirty && (
        <Typography.Text style={{ fontSize: 12, color: '#d46b08' }}>
          未保存
        </Typography.Text>
      )}
      {(manualDirty || manualSaving) && (
        <Button
          size="small"
          loading={manualSaving}
          onClick={() => { void saveManualSelections().catch(() => {}) }}
        >
          保存高亮
        </Button>
      )}
      {usingManual && (
        <Button size="small" danger disabled={manualDisabled} onClick={clearManualLines}>
          清除手动高亮
        </Button>
      )}
    </div>
  ) : null

  const evidenceLegend = (usingManual || evidenceKeys.length > 0) && (
    <div className="case-terminal-legend">
      <span
        style={{
          display: 'inline-block',
          width: 10,
          height: 10,
          marginRight: 6,
          verticalAlign: 'middle',
          background: highlightTheme.background,
          boxShadow: `inset 2px 0 0 ${highlightTheme.border}`,
        }}
      />
      {usingManual
        ? `手动高亮 ${highlightedCount} 行（按行号匹配，已覆盖 AI 证据${evidenceKeys.length > 0 ? `；AI 证据 ${evidenceKeys.length} 条` : ''}）`
        : `${highlightTheme.label}高亮为 AI 判定证据行（已高亮 ${highlightedCount} 行）`}
    </div>
  )

  const renderPane = (item: PaneItem, active = true) => (
    <TerminalPaneView
      label={item.label || '执行日志'}
      text={item.content}
      running={running}
      active={active}
      isHighlighted={isHighlightedLine}
      highlightTheme={highlightTheme}
      manualMode={manualMode}
      selectable={canManualSelect}
      onLineMouseDown={startManualDrag}
      onLineMouseEnter={extendManualDrag}
    />
  )

  return (
    <div className="case-terminal">
      <div className="case-terminal-header">
        <Space size={8} wrap>
          <span className="case-terminal-title">{title}</span>
          {running && (
            <Tag color="processing" icon={<LoadingOutlined />} style={{ marginInlineEnd: 0 }}>
              实时
            </Tag>
          )}
          {multiTerminal && (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              共 {items.length} 个终端
            </Typography.Text>
          )}
        </Space>
        <Space size={8} wrap>
          {items.length > 0 && (
            <Tooltip title={multiTerminal ? '切换多终端日志的展示方式' : '仅有一个终端'}>
              <Segmented
                size="small"
                value={mode}
                disabled={!multiTerminal}
                onChange={(value) => changeMode(value as TerminalLayoutMode)}
                options={[
                  { value: 'tabs', label: '页签切换' },
                  { value: 'split', label: '并列展示' },
                ]}
              />
            </Tooltip>
          )}
          {extra}
        </Space>
      </div>

      {note && !error && (
        <Alert type="warning" showIcon message={note} style={{ marginBottom: 8 }} />
      )}

      {!loading && !error && items.length > 0 && (
        <>
          {manualToolbar}
          {evidenceLegend}
        </>
      )}

      <div className="case-terminal-content">
        {loading ? (
          <div className="case-terminal-center">
            <Spin tip="读取执行日志..." />
          </div>
        ) : error ? (
          <Alert type="error" showIcon message={error} />
        ) : items.length === 0 ? (
          <div className="case-terminal-center">
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={emptyText} />
          </div>
        ) : mode === 'split' ? (
          <div
            ref={splitContainerRef}
            className={`case-terminal-split${splitResizing ? ' case-terminal-split-resizing' : ''}`}
          >
            {items.map((item, index) => {
              const ratio = splitRatios.length === items.length
                ? splitRatios[index]
                : 1 / items.length
              return (
                <Fragment key={item.key}>
                  <div
                    className="case-terminal-split-pane"
                    style={{ flexGrow: ratio }}
                  >
                    <TerminalPaneView
                      label={item.label || '执行日志'}
                      text={item.content}
                      running={running}
                      isHighlighted={isHighlightedLine}
                      highlightTheme={highlightTheme}
                      manualMode={manualMode}
                      selectable={canManualSelect}
                      onLineMouseDown={startManualDrag}
                      onLineMouseEnter={extendManualDrag}
                    />
                  </div>
                  {index < items.length - 1 && (
                    <div
                      className="case-terminal-splitter"
                      role="separator"
                      aria-orientation="vertical"
                      aria-label={`拖动调整第 ${index + 1} 与第 ${index + 2} 个终端的宽度`}
                      tabIndex={0}
                      title="拖动调整两个终端的宽度（双击恢复均分）"
                      onMouseDown={(event) => startSplitDrag(event, index)}
                      onKeyDown={(event) => handleSplitterKeyDown(event, index)}
                      onDoubleClick={resetSplitRatios}
                    >
                      <span className="case-terminal-splitter-grip" />
                    </div>
                  )}
                </Fragment>
              )
            })}
          </div>
        ) : (
          <Tabs
            className="case-terminal-tabs"
            size="small"
            activeKey={effectiveActiveKey}
            onChange={setActiveKey}
            items={items.map((item) => ({
              key: item.key,
              label: item.label || '执行日志',
              children: renderPane(item, item.key === effectiveActiveKey),
            }))}
          />
        )}
      </div>
    </div>
  )
}
