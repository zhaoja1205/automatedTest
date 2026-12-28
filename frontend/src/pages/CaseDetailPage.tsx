/**
 * 单条用例详情页。
 *
 * 从执行测试页的用例表格点击某一行进入：在单独页面展示该用例的全部信息，
 * 左侧纵向排列「用例编号 / 用例描述 / 状态 / 测试步骤 / 预期结果 / 实际结果」
 * （以及前置条件、测试类型、优先级、耗时等），每一项都支持就地编辑；
 * 右侧为终端组件，展示该用例的执行日志，多个终端可页签切换或并列展示。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import {
  Button, Empty, Input, Select, Space, Tag, Tooltip, Typography, message,
} from 'antd'
import {
  ArrowLeftOutlined, CloseOutlined, DownloadOutlined, EditOutlined, LeftOutlined,
  PictureOutlined, ReloadOutlined, RightOutlined, RobotOutlined, SaveOutlined, UndoOutlined,
} from '@ant-design/icons'
import { useStore } from '../stores/useStore'
import {
  downloadCaseLogsZip,
  getCaseLog,
  getLiveTerminalLogs,
  getTerminalLogs,
  updateCaseExpected,
  updateCaseInfo,
  updateCaseManualEvidence,
  updateCaseResultLog,
  updateCaseStatus,
  updateCaseSteps,
} from '../api/axios'
import type { ManualEvidencePayload } from '../api/axios'
import CaseImagesModal from '../components/CaseImagesModal'
import CaseTerminalLog from '../components/CaseTerminalLog'
import { useCaseImageAvailability } from '../hooks/useCaseImageAvailability'
import { canShowCaseImages, isYuvCase } from '../utils/caseImages'
import {
  STATUS_EDIT_LABELS,
  STATUS_EDIT_OPTIONS,
  STATUS_TAG_COLORS,
  canonicalCaseStatus,
  getCaseResultText,
  normalizeCaseStatus,
  resolveCaseKey,
} from '../utils/caseDisplay'
import { formatDurationSeconds } from '../utils/duration'
import { extractAiEvidence, extractLogText, parseRemark } from '../utils/remarkDisplay'
import { parseTerminalLog, toTerminalSections } from '../utils/terminalLogFormat'
import { syncCaseEditToDrafts } from '../utils/executionDraft'
import { getOrderedVisibleCases, loadDashboardViewState } from '../utils/dashboardView'
import type { TerminalLogPane, TestCase } from '../types'

const { Text } = Typography

const getErrorMessage = (error: unknown, fallback: string): string => {
  const detail = (error as { response?: { data?: { detail?: string } } })
    ?.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  if (error instanceof Error && error.message) return error.message
  return fallback
}

/** 左右分栏拖动调宽：默认 46%，范围 25% ~ 75%，偏好持久化到浏览器 */
const SPLIT_STORAGE_KEY = 'automatedTest.caseDetailSplit'
const DEFAULT_SPLIT_PERCENT = 46
const MIN_SPLIT_PERCENT = 25
const MAX_SPLIT_PERCENT = 75

const loadSplitPercent = (): number => {
  try {
    const saved = Number(localStorage.getItem(SPLIT_STORAGE_KEY))
    if (Number.isFinite(saved) && saved >= MIN_SPLIT_PERCENT && saved <= MAX_SPLIT_PERCENT) {
      return saved
    }
  } catch {
    // 忽略存储异常
  }
  return DEFAULT_SPLIT_PERCENT
}

const saveSplitPercent = (percent: number) => {
  try {
    localStorage.setItem(SPLIT_STORAGE_KEY, String(Math.round(percent * 10) / 10))
  } catch {
    // 忽略存储异常
  }
}

/** 可编辑文本区块：查看态展示文本，点击编辑后变为多行输入框 */
function EditableSection({
  title,
  value,
  emptyText = '暂无',
  monospace = false,
  icon,
  disabled = false,
  loading = false,
  hint,
  placeholder,
  allowEmpty = true,
  onSave,
  extra,
}: {
  title: string
  value: string
  emptyText?: string
  monospace?: boolean
  icon?: React.ReactNode
  /** 执行进行中禁止编辑 */
  disabled?: boolean
  loading?: boolean
  hint?: string
  placeholder?: string
  /** 是否允许保存为空文本（例如实际结果可以清空） */
  allowEmpty?: boolean
  onSave: (next: string) => void | Promise<void>
  extra?: React.ReactNode
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(value)

  // 切换用例 / 外部内容变化时退出编辑并同步为最新值
  useEffect(() => {
    setEditing(false)
    setDraft(value)
  }, [value])

  const startEdit = () => {
    if (disabled) return
    setDraft(value)
    setEditing(true)
  }

  const cancelEdit = () => {
    setDraft(value)
    setEditing(false)
  }

  const save = async () => {
    if (!allowEmpty && !draft.trim()) {
      message.warning(`${title}不能为空`)
      return
    }
    try {
      await onSave(draft)
      setEditing(false)
    } catch {
      // 保存失败时保留编辑态，便于用户修正后重试（错误提示由 onSave 负责）
    }
  }

  return (
    <div className="case-detail-section">
      <div className="case-detail-section-header">
        <Space size={6}>
          <span className="case-detail-section-title">{title}</span>
          {icon}
        </Space>
        <Space size={4}>
          {extra}
          {editing ? (
            <>
              <Button
                size="small"
                type="primary"
                icon={<SaveOutlined />}
                loading={loading}
                onClick={() => void save()}
              >
                保存
              </Button>
              <Button
                size="small"
                icon={<CloseOutlined />}
                disabled={loading}
                onClick={cancelEdit}
              >
                取消
              </Button>
            </>
          ) : (
            <Tooltip title={disabled ? '执行进行中，暂不能编辑' : `编辑${title}`}>
              <Button
                size="small"
                type="text"
                icon={<EditOutlined />}
                disabled={disabled}
                onClick={startEdit}
                style={{ color: '#2f54eb' }}
              />
            </Tooltip>
          )}
        </Space>
      </div>
      <div className="case-detail-section-body">
        {editing ? (
          <>
            {hint && (
              <Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 6 }}>
                {hint}
              </Text>
            )}
            <Input.TextArea
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              autoSize={{ minRows: 4, maxRows: 18 }}
              placeholder={placeholder}
              style={{
                fontFamily: monospace ? 'Consolas, "Courier New", monospace' : undefined,
                fontSize: monospace ? 12.5 : 13,
              }}
            />
          </>
        ) : (
          <div
            className={[
              'case-detail-text',
              monospace ? 'case-detail-mono' : '',
              value ? '' : 'case-detail-text-empty',
            ].join(' ')}
          >
            {value || emptyText}
          </div>
        )}
      </div>
    </div>
  )
}

export default function CaseDetailPage() {
  const { caseKey: routeCaseKey } = useParams<{ caseKey: string }>()
  const navigate = useNavigate()
  const store = useStore()

  const testCases = store.testCases
  const sourceFileName = store.sourceFileName
  const [downloadingLogs, setDownloadingLogs] = useState(false)

  // 路由参数是 URL 编码后的 case_key；兼容「用例编号」直接传入
  const decodedKey = useMemo(() => {
    try {
      return decodeURIComponent(routeCaseKey || '')
    } catch {
      return routeCaseKey || ''
    }
  }, [routeCaseKey])

  const testCase: TestCase | undefined = useMemo(() => {
    if (!decodedKey) return undefined
    return testCases.find((c) => resolveCaseKey(c) === decodedKey)
      || testCases.find((c) => c.case_id === decodedKey)
  }, [testCases, decodedKey])

  const caseKey = testCase ? resolveCaseKey(testCase) : ''

  // ===== 保存状态 =====
  const [savingField, setSavingField] = useState('')
  const [savingStatus, setSavingStatus] = useState(false)

  // ===== 终端日志 =====
  const [panes, setPanes] = useState<TerminalLogPane[]>([])
  const [logLoading, setLogLoading] = useState(false)
  const [logError, setLogError] = useState('')
  const [logNote, setLogNote] = useState('')
  const [reloadToken, setReloadToken] = useState(0)

  // ===== 图片弹窗 =====
  const [imageModalOpen, setImageModalOpen] = useState(false)

  // ===== 左右分栏拖动调宽 =====
  // 左侧默认占 46%，拖动中间分隔条可在 25% ~ 75% 之间调整，并持久化到浏览器
  const [splitPercent, setSplitPercent] = useState<number>(loadSplitPercent)
  const [resizing, setResizing] = useState(false)
  const splitDragRef = useRef<(() => void) | null>(null)
  const bodyRef = useRef<HTMLDivElement>(null)

  const handleSplitterDown = (event: React.MouseEvent<HTMLDivElement>) => {
    if (event.button !== 0) return
    event.preventDefault()
    const body = bodyRef.current
    if (!body) return
    const rect = body.getBoundingClientRect()
    const startX = event.clientX
    const startPercent = splitPercent
    setResizing(true)

    // 拖动过程中用 ref 记录百分比，释放时一次写入，避免频繁触发保存
    let latestPercent = startPercent
    const handleMove = (moveEvent: MouseEvent) => {
      const deltaX = moveEvent.clientX - startX
      const next = startPercent + (deltaX / Math.max(rect.width, 1)) * 100
      latestPercent = Math.min(MAX_SPLIT_PERCENT, Math.max(MIN_SPLIT_PERCENT, next))
      setSplitPercent(latestPercent)
    }
    const handleUp = () => {
      setResizing(false)
      splitDragRef.current = null
      window.removeEventListener('mousemove', handleMove)
      window.removeEventListener('mouseup', handleUp)
      document.body.style.removeProperty('cursor')
      document.body.style.removeProperty('user-select')
      saveSplitPercent(latestPercent)
    }
    splitDragRef.current = () => {
      handleUp()
    }
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
    window.addEventListener('mousemove', handleMove)
    window.addEventListener('mouseup', handleUp)
  }

  // 组件卸载（切换到其他页面）时清理拖动监听
  useEffect(() => () => {
    splitDragRef.current?.()
  }, [])

  const adjustSplitPercent = (delta: number) => {
    setSplitPercent((value) => {
      const next = Math.min(MAX_SPLIT_PERCENT, Math.max(MIN_SPLIT_PERCENT, value + delta))
      saveSplitPercent(next)
      return next
    })
  }

  /** 键盘调整分隔条：左右方向键每次移动 2%，双击恢复默认 */
  const handleSplitterKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
    event.preventDefault()
    adjustSplitPercent(event.key === 'ArrowRight' ? 2 : -2)
  }

  // 是否正在执行当前用例（实时板端日志来自 store）
  const currentCaseKey = store.currentCaseInfo?.case_key
    || store.progress?.case_key
    || ''
  const liveCaseKey = store.boardTerminal.caseKey || currentCaseKey
  // 只有执行进行中、且实时缓冲属于当前用例时才展示实时日志；
  // 执行结束后改读按终端落盘的已保存日志，避免展示上一轮的残留缓冲
  const isLiveCase = store.isRunning && !!caseKey && !!liveCaseKey && caseKey === liveCaseKey

  // 只查询当前用例是否需要展示 YUV 出图入口
  const imageAvailability = useCaseImageAvailability(
    testCase && isYuvCase(testCase.expected_result)
      ? [{
          case_key: caseKey,
          case_id: testCase.case_id,
          source_sheet: testCase.source_sheet || '',
        }]
      : [],
    '',
    sourceFileName || '',
    store.projectId || '',
  )

  const updateField = useCallback((patch: Partial<TestCase>) => {
    if (!caseKey) return
    useStore.getState().updateCaseFields(caseKey, patch)
  }, [caseKey])

  // ===== 各字段保存 =====
  const handleSaveCaseId = async (next: string) => {
    if (!testCase) return
    const value = next.trim()
    if (!value) {
      message.warning('用例编号不能为空')
      return
    }
    if (value === testCase.case_id) return
    setSavingField('case_id')
    try {
      const res = await updateCaseInfo(caseKey, { case_id: value })
      const updated = res.data.case
      updateField({ case_id: updated?.case_id ?? value })
      if (updated) {
        await syncCaseEditToDrafts({ ...testCase, ...updated }, sourceFileName)
      }
      message.success('用例编号已更新')
    } catch (error) {
      message.error(getErrorMessage(error, '保存用例编号失败'))
      throw error
    } finally {
      setSavingField('')
    }
  }

  const handleSaveDescription = async (next: string) => {
    if (!testCase) return
    if (next === (testCase.description || '')) return
    setSavingField('description')
    try {
      const res = await updateCaseInfo(caseKey, { description: next })
      const updated = res.data.case
      updateField({ description: updated?.description ?? next })
      if (updated) {
        await syncCaseEditToDrafts({ ...testCase, ...updated }, sourceFileName)
      }
      message.success('用例描述已更新')
    } catch (error) {
      message.error(getErrorMessage(error, '保存用例描述失败'))
      throw error
    } finally {
      setSavingField('')
    }
  }

  const handleSaveStatus = async (status: string) => {
    if (!testCase) return
    const current = canonicalCaseStatus(testCase.status)
    const target = canonicalCaseStatus(status)
    if (!target || target === current || savingStatus) return
    if (store.isRunning) {
      message.warning('执行进行中，暂不能修改测试状态')
      return
    }
    setSavingStatus(true)
    try {
      const res = await updateCaseStatus(caseKey, target)
      const updated = res.data.case
      const nextStatus = updated?.status || target
      updateField({ status: nextStatus })
      if (updated) {
        await syncCaseEditToDrafts(
          { ...testCase, ...updated, status: nextStatus },
          sourceFileName,
        )
      }
      message.success(`测试状态已更新为 ${STATUS_EDIT_LABELS[nextStatus] || nextStatus}`)
    } catch (error) {
      message.error(getErrorMessage(error, '更新测试状态失败'))
    } finally {
      setSavingStatus(false)
    }
  }

  const handleSaveSteps = async (next: string) => {
    if (!testCase) return
    if (next === (testCase.test_steps || '')) return
    setSavingField('test_steps')
    try {
      await updateCaseSteps(caseKey, next)
      updateField({ test_steps: next })
      // 步骤已变化，旧的 AI 解析结果失效
      useStore.getState().removeAIParsedCase(caseKey)
      message.success('测试步骤已更新')
    } catch (error) {
      message.error(getErrorMessage(error, '保存测试步骤失败'))
      throw error
    } finally {
      setSavingField('')
    }
  }

  const handleSaveExpected = async (next: string) => {
    if (!testCase) return
    if (next === (testCase.expected_result || '')) return
    setSavingField('expected_result')
    try {
      await updateCaseExpected(caseKey, next)
      updateField({ expected_result: next })
      message.success('预期结果已更新')
    } catch (error) {
      message.error(getErrorMessage(error, '保存预期结果失败'))
      throw error
    } finally {
      setSavingField('')
    }
  }

  const handleSaveResult = async (next: string) => {
    if (!testCase) return
    const currentText = getCaseResultText(testCase)
    if (next === currentText) return
    setSavingField('actual_result')
    try {
      const res = await updateCaseResultLog(caseKey, next)
      const updated = res.data.case
      updateField({
        judgment: updated?.judgment ?? next,
        remarks: updated?.remarks ?? testCase.remarks,
        ai_evidence: updated?.ai_evidence ?? testCase.ai_evidence,
        manual_evidence: updated?.manual_evidence ?? testCase.manual_evidence,
        manual_evidence_lines: updated?.manual_evidence_lines ?? testCase.manual_evidence_lines,
        manual_evidence_mode: updated?.manual_evidence_mode ?? testCase.manual_evidence_mode,
      })
      if (updated) {
        await syncCaseEditToDrafts({ ...testCase, ...updated }, sourceFileName)
      }
      message.success('实际结果已更新')
    } catch (error) {
      message.error(getErrorMessage(error, '保存实际结果失败'))
      throw error
    } finally {
      setSavingField('')
    }
  }

  // 手动高亮选择：保存后覆盖 AI 证据，并同步到当前工作簿草稿
  const handleSaveManualEvidence = async (payload: ManualEvidencePayload) => {
    if (!testCase) return
    try {
      const res = await updateCaseManualEvidence(caseKey, payload)
      const updated = res.data.case
      const manual = updated?.manual_evidence ?? payload.contents
      const lines = updated?.manual_evidence_lines ?? payload.lines
      // 手动高亮只支持按行号选择，保存后统一使用 line 匹配方式
      const mode = 'line' as const
      updateField({
        manual_evidence: manual,
        manual_evidence_lines: lines,
        manual_evidence_mode: mode,
      })
      await syncCaseEditToDrafts(
        {
          ...testCase,
          ...updated,
          manual_evidence: manual,
          manual_evidence_lines: lines,
          manual_evidence_mode: mode,
        },
        sourceFileName,
      )
      const count = lines.length
      message.success(
        count > 0
          ? `已保存 ${count} 行手动高亮（按行号），将覆盖 AI 证据`
          : '已清除手动高亮，恢复使用 AI 证据',
      )
    } catch (error) {
      message.error(getErrorMessage(error, '保存手动高亮失败'))
      throw error
    }
  }

  // ===== 读取终端日志 =====
  // 实时执行中：直接使用 store 中的实时多终端输出，随 WS 推送更新
  const livePanes: TerminalLogPane[] = useMemo(() => {
    if (!isLiveCase) return []
    const order = store.boardTerminal.order.length > 0
      ? store.boardTerminal.order
      : (store.currentCaseInfo?.terminals || [])
    return order.map((label) => ({
      label,
      content: store.boardTerminal.texts[label] || '',
    }))
  }, [isLiveCase, store.boardTerminal, store.currentCaseInfo])

  // 非实时：从后端按终端读取已保存的日志；没有终端级日志时回退备注 / 聚合日志
  useEffect(() => {
    if (!testCase || !caseKey) return
    if (isLiveCase) {
      setLogLoading(false)
      setLogError('')
      setLogNote('')
      setPanes([])
      return
    }

    let cancelled = false
    setLogLoading(true)
    setLogError('')
    setLogNote('')

    const remarkLog = extractLogText(testCase.remarks)
    const fromRemark = (): TerminalLogPane[] => {
      if (!remarkLog.trim()) return []
      return parseTerminalLog(remarkLog).map((section) => ({
        label: section.label,
        content: section.content,
      }))
    }

    const load = async () => {
      try {
        const res = await getTerminalLogs({
          case_key: caseKey,
          path: testCase.log_file || '',
        })
        if (cancelled) return
        const saved = (res.data.terminals || [])
          .filter((pane) => (pane.content || '').trim())
          .map((pane) => ({ label: pane.label, content: pane.content }))
        if (saved.length > 0) {
          setPanes(saved)
          return
        }
        // 备注中的日志按终端分段（日志草稿恢复的用例）
        const remarkPanes = fromRemark()
        if (remarkPanes.length > 0) {
          setPanes(remarkPanes)
          setLogNote(res.data.message || '')
          return
        }
        // 旧执行记录没有终端级日志：回退聚合日志
        try {
          const logRes = await getCaseLog({
            case_key: caseKey,
            path: testCase.log_file || '',
          })
          if (cancelled) return
          const content = logRes.data.content || ''
          if (content.trim()) {
            const sections = parseTerminalLog(content)
            setPanes(
              sections.length > 0
                ? sections.map((section) => ({ label: section.label, content: section.content }))
                : toTerminalSections(content).map((section) => ({
                    label: section.label || '执行日志',
                    content: section.content,
                  })),
            )
          } else {
            setPanes([])
          }
        } catch {
          if (!cancelled) setPanes([])
        }
      } catch (error) {
        if (cancelled) return
        // 没有日志文件时不算错误：展示空状态
        const detail = getErrorMessage(error, '')
        const remarkPanes = fromRemark()
        if (remarkPanes.length > 0) {
          setPanes(remarkPanes)
          return
        }
        setPanes([])
        const status = (error as { response?: { status?: number } })?.response?.status
        if (status && status !== 404) setLogError(detail || '读取执行日志失败')
      } finally {
        if (!cancelled) setLogLoading(false)
      }
    }

    void load()
    return () => {
      cancelled = true
    }
    // 日志内容 / 日志文件变化（例如编辑实际结果与日志后）时重新读取
  }, [
    testCase?.case_key,
    caseKey,
    isLiveCase,
    reloadToken,
    testCase?.log_file,
    testCase?.remarks,
  ])

  // 进入页面且用例正在执行时，先拉取一次实时快照补齐 WS 之前的内容
  const liveRefreshRequested = useRef(false)
  useEffect(() => {
    if (!isLiveCase || liveRefreshRequested.current) return
    liveRefreshRequested.current = true
    getLiveTerminalLogs()
      .then((res) => {
        const data = res.data
        if (data.running && data.terminals?.length) {
          useStore.getState().loadBoardTerminalSnapshot({
            caseId: data.case_id,
            caseKey: data.case_key,
            terminals: data.terminals,
          })
        }
      })
      .catch(() => {
        // 快照拉取失败不影响 WS 实时日志
      })
  }, [isLiveCase])

  // 切换用例时重置实时快照标记
  useEffect(() => {
    liveRefreshRequested.current = false
  }, [caseKey])

  const displayPanes: TerminalLogPane[] = isLiveCase ? livePanes : panes
  const displayLogLoading = isLiveCase ? false : logLoading
  const displayLogError = isLiveCase ? '' : logError
  const displayLogNote = isLiveCase ? '' : logNote

  const runningThisCase = isLiveCase

  // ===== 上一条 / 下一条：按执行测试页表格当前的筛选与顺序切换 =====
  const orderedCases = useMemo(() => {
    const viewState = loadDashboardViewState()
    return getOrderedVisibleCases(
      store.testCases,
      store.currentSheet,
      { typeFilter: viewState.typeFilter, statusFilter: viewState.statusFilter },
    )
  }, [store.testCases, store.currentSheet])
  const currentIndex = testCase
    ? orderedCases.findIndex((item) => resolveCaseKey(item) === caseKey)
    : -1
  const prevCase = currentIndex > 0 ? orderedCases[currentIndex - 1] : undefined
  const nextCase = currentIndex >= 0 && currentIndex < orderedCases.length - 1
    ? orderedCases[currentIndex + 1]
    : undefined

  const goToCase = (target: TestCase) => {
    // 使用 replace：连续切换不堆积历史记录，「返回用例列表」仍回到表格页
    navigate(`/cases/${encodeURIComponent(resolveCaseKey(target))}`, { replace: true })
  }

  // ===== 顶部工具栏 =====
  const handleBack = () => {
    if (window.history.length > 1) navigate(-1)
    else navigate('/')
  }

  if (!testCase) {
    return (
      <div className="case-detail-page">
        <div className="case-detail-toolbar">
          <Button icon={<ArrowLeftOutlined />} onClick={handleBack}>返回</Button>
        </div>
        <div style={{ background: '#fff', border: '1px solid #dfe1e6', borderRadius: 6, padding: 48 }}>
          <Empty
            description={
              decodedKey
                ? `未找到对应用例（${decodedKey}），请确认用例文件已上传，或从用例列表重新进入`
                : '缺少用例标识，请从用例列表点击某一行进入'
            }
          >
            <Button type="primary" onClick={() => navigate('/')}>返回用例列表</Button>
          </Empty>
        </div>
      </div>
    )
  }

  const statusValue = canonicalCaseStatus(testCase.status)
  const statusColor = STATUS_TAG_COLORS[statusValue] || 'default'
  const statusLabel = STATUS_EDIT_LABELS[statusValue] || testCase.status || 'NT'
  const editingDisabled = store.isRunning
  const parsedRemark = parseRemark(testCase.judgment || testCase.remarks)
  const canShowImages = canShowCaseImages(testCase.expected_result, imageAvailability[caseKey])

  /** 下载该用例保存在后端的全部日志（zip，含各次执行的完整日志与终端日志） */
  const handleDownloadLogs = async () => {
    if (!testCase || downloadingLogs) return
    setDownloadingLogs(true)
    try {
      const res = await downloadCaseLogsZip(
        testCase.case_id,
        testCase.source_sheet || '',
        sourceFileName || '',
        testCase.log_file || '',
        store.projectId || '',
      )
      const url = URL.createObjectURL(res.data)
      const link = document.createElement('a')
      link.href = url
      link.download = `${testCase.case_id || 'case'}_logs.zip`
      document.body.appendChild(link)
      link.click()
      link.remove()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (error) {
      const detail = (error as { response?: { data?: { detail?: string } }; message?: string })
        ?.response?.data?.detail || (error as Error)?.message
      message.error(detail || '下载日志失败')
    } finally {
      setDownloadingLogs(false)
    }
  }

  return (
    <div className="case-detail-page">
      {/* ===== 顶部工具栏 ===== */}
      <div className="case-detail-toolbar">
        <Space size={8} wrap>
          <Button icon={<ArrowLeftOutlined />} onClick={handleBack}>返回用例列表</Button>
          <Text strong style={{ fontSize: 15 }}>{testCase.case_id || '（无用例编号）'}</Text>
          <Tag color={statusColor} style={{ marginInlineEnd: 0 }}>{statusLabel}</Tag>
          {testCase.source_sheet && (
            <Tag color="blue" style={{ marginInlineEnd: 0 }}>{testCase.source_sheet}</Tag>
          )}
          {testCase.test_type && (
            <Tag style={{ marginInlineEnd: 0 }}>{testCase.test_type}</Tag>
          )}
          {testCase.priority && (
            <Tag color="purple" style={{ marginInlineEnd: 0 }}>{testCase.priority}</Tag>
          )}
          {editingDisabled && (
            <Tag color="processing" style={{ marginInlineEnd: 0 }}>执行中，暂不可编辑</Tag>
          )}
        </Space>
        <Space size={8} wrap>
          <Space size={4} wrap>
            <Tooltip
              title={prevCase
                ? `上一条：${prevCase.case_id || '（无用例编号）'}`
                : '已经是第一条'}
            >
              <Button
                icon={<LeftOutlined />}
                disabled={!prevCase}
                onClick={() => prevCase && goToCase(prevCase)}
              >
                上一条
              </Button>
            </Tooltip>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {currentIndex >= 0 ? `${currentIndex + 1} / ${orderedCases.length}` : `- / ${orderedCases.length}`}
            </Typography.Text>
            <Tooltip
              title={nextCase
                ? `下一条：${nextCase.case_id || '（无用例编号）'}`
                : '已经是最后一条'}
            >
              <Button
                icon={<RightOutlined />}
                iconPosition="end"
                disabled={!nextCase}
                onClick={() => nextCase && goToCase(nextCase)}
              >
                下一条
              </Button>
            </Tooltip>
          </Space>
          {canShowImages && (
            <Button icon={<PictureOutlined />} onClick={() => setImageModalOpen(true)}>
              查看 YUV 图
            </Button>
          )}
          {parsedRemark.valid && parsedRemark.aiStatus && (
            <Tag color="purple" style={{ marginInlineEnd: 0 }}>
              <RobotOutlined /> AI 判定：{parsedRemark.aiStatus}
            </Tag>
          )}
        </Space>
      </div>

      <div
        ref={bodyRef}
        className={`case-detail-body${resizing ? ' case-detail-resizing' : ''}`}
        style={{ '--case-detail-split': `${splitPercent}%` } as React.CSSProperties}
      >
        {/* ===== 左侧：用例信息（纵向排列） ===== */}
        <div className="case-detail-left">
          {/* 用例编号 */}
          <div className="case-detail-section">
            <div className="case-detail-section-header">
              <span className="case-detail-section-title">用例编号</span>
              <EditInlineText
                value={testCase.case_id}
                disabled={editingDisabled}
                loading={savingField === 'case_id'}
                placeholder="输入用例编号"
                onSave={handleSaveCaseId}
              />
            </div>
          </div>

          {/* 用例描述 */}
          <EditableSection
            title="用例描述"
            value={testCase.description || ''}
            emptyText="暂无描述"
            disabled={editingDisabled}
            loading={savingField === 'description'}
            placeholder="输入用例描述"
            onSave={handleSaveDescription}
          />

          {/* 状态 */}
          <div className="case-detail-section">
            <div className="case-detail-section-header">
              <span className="case-detail-section-title">状态</span>
              <Tooltip title={editingDisabled ? '执行进行中，暂不能修改测试状态' : '点击修改测试状态'}>
                <span>
                  <Select
                    size="small"
                    value={statusValue}
                    disabled={editingDisabled || savingStatus}
                    loading={savingStatus}
                    style={{ width: 130 }}
                    onChange={(value) => void handleSaveStatus(value)}
                    options={STATUS_EDIT_OPTIONS.map((option) => ({
                      value: option.value,
                      label: (
                        <Tag color={option.color} style={{ marginInlineEnd: 0 }}>
                          {option.label}
                        </Tag>
                      ),
                    }))}
                  />
                </span>
              </Tooltip>
            </div>
          </div>

          {/* 测试步骤 */}
          <EditableSection
            title="测试步骤"
            value={testCase.test_steps || ''}
            emptyText="暂无测试步骤"
            monospace
            disabled={editingDisabled}
            loading={savingField === 'test_steps'}
            hint="每行一个步骤；交互命令写「输入 gc 0」「输入 al」等。系统只执行步骤中显式写出的 gc。"
            placeholder={'例如：\n1、输入命令：./nvsipl_camera ...\n2、输入gc 0\n3、输入 al'}
            onSave={handleSaveSteps}
          />

          {/* 预期结果 */}
          <EditableSection
            title="预期结果"
            value={testCase.expected_result || ''}
            emptyText="暂无预期结果"
            disabled={editingDisabled}
            loading={savingField === 'expected_result'}
            hint="每行一条预期结果；可使用「执行命令无报错」「帧率稳定在 30fps 左右」等可判定的描述。"
            placeholder={'例如：\n1、执行命令无报错，可生成.raw文件\n2、raw可正常查看，无异常\n3、帧率稳定在 30fps 左右'}
            onSave={handleSaveExpected}
          />

          {/* 实际结果 */}
          <EditableSection
            title="实际结果"
            value={getCaseResultText(testCase)}
            emptyText="暂无实际结果"
            disabled={editingDisabled}
            loading={savingField === 'actual_result'}
            hint="实际结果会写入用例的 BUG 列（AI 判定状态 / 判定依据 / 证据行）。"
            placeholder="填写实际结果 / 判定说明"
            onSave={handleSaveResult}
          />

          {/* 其他只读信息 */}
          <div className="case-detail-section">
            <div className="case-detail-section-header">
              <span className="case-detail-section-title">执行信息</span>
            </div>
            <div className="case-detail-section-body">
              <div className="case-detail-meta">
                <div className="case-detail-meta-item">
                  <span className="case-detail-meta-label">前置条件</span>
                  <span className={`case-detail-text ${testCase.prerequisites ? '' : 'case-detail-text-empty'}`}>
                    {testCase.prerequisites || '无'}
                  </span>
                </div>
                <div className="case-detail-meta-item">
                  <span className="case-detail-meta-label">测试类型</span>
                  <span>{testCase.test_type || '-'}</span>
                </div>
                <div className="case-detail-meta-item">
                  <span className="case-detail-meta-label">优先级</span>
                  <span>{testCase.priority || '-'}</span>
                </div>
                <div className="case-detail-meta-item">
                  <span className="case-detail-meta-label">执行耗时</span>
                  <span>{formatDurationSeconds(testCase.duration_seconds)}</span>
                </div>
                <div className="case-detail-meta-item">
                  <span className="case-detail-meta-label">测试人员</span>
                  <span>{testCase.tester || '-'}</span>
                </div>
                <div className="case-detail-meta-item">
                  <span className="case-detail-meta-label">测试日期</span>
                  <span>{testCase.test_date || '-'}</span>
                </div>
                <div className="case-detail-meta-item">
                  <span className="case-detail-meta-label">日志文件</span>
                  <span style={{ wordBreak: 'break-all', fontSize: 12, color: '#5e6c84' }}>
                    {testCase.log_file || '-'}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div
          className="case-detail-splitter"
          role="separator"
          aria-orientation="vertical"
          aria-label="拖动调整左右宽度"
          aria-valuenow={Math.round(splitPercent)}
          aria-valuemin={MIN_SPLIT_PERCENT}
          aria-valuemax={MAX_SPLIT_PERCENT}
          tabIndex={0}
          onMouseDown={handleSplitterDown}
          onKeyDown={handleSplitterKeyDown}
          onDoubleClick={() => {
            setSplitPercent(DEFAULT_SPLIT_PERCENT)
            saveSplitPercent(DEFAULT_SPLIT_PERCENT)
          }}
          title="拖动调整左右宽度（双击恢复默认）"
        >
          <span className="case-detail-splitter-grip" />
        </div>

        {/* ===== 右侧：终端日志 ===== */}
        <div className="case-detail-right">
          <CaseTerminalLog
            key={caseKey}
            title="执行日志"
            panes={displayPanes}
            loading={displayLogLoading}
            error={displayLogError}
            note={displayLogNote}
            running={runningThisCase}
            status={parsedRemark.aiStatus || ''}
            evidence={
              testCase.ai_evidence?.length
                ? testCase.ai_evidence
                : extractAiEvidence(testCase.judgment || testCase.remarks)
            }
            manualEvidence={testCase.manual_evidence}
            manualEvidenceLines={testCase.manual_evidence_lines}
            onManualEvidenceChange={isLiveCase ? undefined : handleSaveManualEvidence}
            manualDisabled={editingDisabled}
            emptyText={
              testCase.status && normalizeCaseStatus(testCase.status) !== 'NT'
                ? '该用例暂无执行日志'
                : '该用例尚未执行，执行后这里会显示各终端的执行日志'
            }
            extra={
              <Space size={4}>
                <Tooltip title="下载该用例保存在后端的全部日志（zip）">
                  <Button
                    size="small"
                    icon={<DownloadOutlined />}
                    loading={downloadingLogs}
                    disabled={isLiveCase}
                    onClick={() => void handleDownloadLogs()}
                  >
                    下载日志
                  </Button>
                </Tooltip>
                <Tooltip title="重新读取执行日志">
                  <Button
                    size="small"
                    icon={<ReloadOutlined />}
                    disabled={isLiveCase}
                    onClick={() => setReloadToken((value) => value + 1)}
                  >
                    刷新
                  </Button>
                </Tooltip>
              </Space>
            }
          />
        </div>
      </div>

      <CaseImagesModal
        open={imageModalOpen}
        caseId={testCase.case_id}
        sourceSheet={testCase.source_sheet || ''}
        workbook={sourceFileName || ''}
        projectId={store.projectId || ''}
        onClose={() => setImageModalOpen(false)}
      />
    </div>
  )
}

/**
 * 标题栏内的行内编辑（用例编号 / 用例描述）。
 * 点击编辑图标切换为输入框，回车或点击保存提交，Esc 取消。
 */
function EditInlineText({
  value,
  disabled,
  loading,
  placeholder,
  onSave,
}: {
  value: string
  disabled: boolean
  loading: boolean
  placeholder: string
  onSave: (next: string) => void | Promise<void>
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(value || '')

  useEffect(() => {
    setDraft(value || '')
  }, [value])

  const save = async () => {
    try {
      await onSave(draft)
      setEditing(false)
    } catch {
      // 保存失败时保留编辑态，便于用户修正后重试
    }
  }

  if (!editing) {
    return (
      <Tooltip title={disabled ? '执行进行中，暂不能编辑' : '点击编辑'}>
        <Button
          size="small"
          type="text"
          icon={<EditOutlined />}
          disabled={disabled}
          onClick={() => {
            setDraft(value || '')
            setEditing(true)
          }}
          style={{ color: '#2f54eb' }}
        />
      </Tooltip>
    )
  }

  return (
    <Space size={4}>
      <Input
        size="small"
        value={draft}
        placeholder={placeholder}
        disabled={loading}
        onChange={(event) => setDraft(event.target.value)}
        onPressEnter={() => void save()}
        onKeyDown={(event) => {
          if (event.key === 'Escape') {
            setDraft(value || '')
            setEditing(false)
          }
        }}
        style={{ width: 260 }}
      />
      <Button
        size="small"
        type="primary"
        icon={<SaveOutlined />}
        loading={loading}
        onClick={() => void save()}
      >
        保存
      </Button>
      <Button
        size="small"
        icon={<UndoOutlined />}
        disabled={loading}
        onClick={() => {
          setDraft(value || '')
          setEditing(false)
        }}
      >
        取消
      </Button>
    </Space>
  )
}
