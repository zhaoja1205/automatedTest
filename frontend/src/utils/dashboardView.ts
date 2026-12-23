/**
 * 执行测试页用例表格的视图状态（筛选条件 / 页码 / 滚动位置）。
 *
 * 存放在 sessionStorage，刷新页面后恢复；key 带上 sessionId，
 * 与用例快照同生命周期，新标签页 / 新会话不会套用旧的视图状态。
 *
 * 单条用例详情页的「上一条 / 下一条」也复用这里的筛选状态，
 * 按表格当前筛选与顺序切换用例。
 */
import { sessionId } from '../api/axios'
import type { TestCase } from '../types'
import { normalizeCaseStatus } from './caseDisplay'

/**
 * 「全部页签」的选中值：显示所有用例表（功能测试 / 故障测试等）的内容。
 * Excel 工作表名不允许包含冒号，因此不会与真实页签名冲突。
 */
export const ALL_SHEETS_TAB = ':all-sheets:'

/** 按页签过滤用例；选中「全部页签」或页签为空时返回全部用例 */
export const casesForSheet = (cases: TestCase[], sheet: string): TestCase[] => (
  !sheet || sheet === ALL_SHEETS_TAB
    ? cases
    : cases.filter((c) => c.source_sheet === sheet)
)

export const DASHBOARD_VIEW_STORAGE_KEY = `automatedTest.dashboardView.${sessionId}`

export interface DashboardViewState {
  currentPage: number
  typeFilter: string[]
  statusFilter: string[]
  statusFilterDraft: string[]
  /** 内容区（.page-content）的纵向滚动距离 */
  scrollTop: number
  /** 用例表格的横向滚动距离 */
  scrollLeft: number
}

export const DEFAULT_DASHBOARD_VIEW_STATE: DashboardViewState = {
  currentPage: 1,
  typeFilter: [],
  statusFilter: [],
  statusFilterDraft: [],
  scrollTop: 0,
  scrollLeft: 0,
}

/** 读取滚动距离：只接受有限非负数 */
export const parseScrollOffset = (value: unknown): number =>
  typeof value === 'number' && Number.isFinite(value) ? Math.max(0, Math.floor(value)) : 0

/** 只接受字符串数组，过滤掉旧数据里的非法值 */
export const parseStringList = (value: unknown): string[] =>
  Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []

/** 读取上次的筛选条件与页码；无数据或损坏时回退到默认值 */
export const loadDashboardViewState = (): DashboardViewState => {
  try {
    if (typeof sessionStorage === 'undefined') return { ...DEFAULT_DASHBOARD_VIEW_STATE }
    const raw = sessionStorage.getItem(DASHBOARD_VIEW_STORAGE_KEY)
    if (!raw) return { ...DEFAULT_DASHBOARD_VIEW_STATE }
    const parsed = JSON.parse(raw) as Partial<DashboardViewState>
    const currentPage =
      typeof parsed.currentPage === 'number' && Number.isFinite(parsed.currentPage)
        ? Math.max(1, Math.floor(parsed.currentPage))
        : 1
    return {
      currentPage,
      typeFilter: parseStringList(parsed.typeFilter),
      statusFilter: parseStringList(parsed.statusFilter),
      statusFilterDraft: parseStringList(parsed.statusFilterDraft),
      scrollTop: parseScrollOffset(parsed.scrollTop),
      scrollLeft: parseScrollOffset(parsed.scrollLeft),
    }
  } catch {
    return { ...DEFAULT_DASHBOARD_VIEW_STATE }
  }
}

/** 写回筛选条件、页码与滚动距离（隐私模式/存储已满等场景静默降级） */
export const saveDashboardViewState = (state: DashboardViewState) => {
  try {
    if (typeof sessionStorage === 'undefined') return
    sessionStorage.setItem(DASHBOARD_VIEW_STORAGE_KEY, JSON.stringify(state))
  } catch {
    // 忽略存储失败，不影响页面使用
  }
}

/**
 * 按「表页 + 测试类型 + 状态」生成行快照。
 * 与点击「筛选」时的语义一致：之后执行导致用例状态变化也不会改变这份结果。
 */
export const buildStatusFilterCaseKeys = (
  cases: TestCase[],
  typeFilter: string[],
  statusFilter: string[],
): Set<string> => {
  const typeFiltered = typeFilter.length === 0
    ? cases
    : cases.filter((c) => typeFilter.includes(c.test_type))
  return new Set(
    typeFiltered
      .filter((c) => statusFilter.includes(normalizeCaseStatus(c.status)))
      .map((c) => c.case_key),
  )
}

/**
 * 按执行测试页表格当前的「表页 + 测试类型 + 状态筛选」得到可见用例列表，
 * 顺序与表格中一致（用于详情页上一条 / 下一条切换）。
 */
export const getOrderedVisibleCases = (
  cases: TestCase[],
  currentSheet: string,
  viewState: Pick<DashboardViewState, 'typeFilter' | 'statusFilter'>,
): TestCase[] => {
  const sheetCases = casesForSheet(cases, currentSheet)
  const typeFilteredCases = viewState.typeFilter.length === 0
    ? sheetCases
    : sheetCases.filter((c) => viewState.typeFilter.includes(c.test_type))
  if (viewState.statusFilter.length === 0) return typeFilteredCases
  // 与 Dashboard 点击「筛选」时一致：按状态筛选生成行快照，之后状态变化不改变结果
  const keys = buildStatusFilterCaseKeys(sheetCases, viewState.typeFilter, viewState.statusFilter)
  return typeFilteredCases.filter((c) => keys.has(c.case_key))
}
