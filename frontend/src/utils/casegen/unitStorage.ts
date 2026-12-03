/**
 * 单元测试用例模块的 sessionStorage 持久化与草稿箱工具。
 *
 * - 自动保存：页面全部编辑状态（源码路径、扫描结果、被测文件勾选、
 *   Module 划分与手动调整）防抖写入 sessionStorage，刷新页面后自动恢复。
 * - 草稿箱：手动保存的命名快照，可恢复、重命名、删除。
 */
import type {
  SourceScanResult,
  UnitDivisionInfo,
  UnitEditableDivision,
  UnitTestScaffoldResult,
} from '../../types/casegen'

const STORAGE_KEYS = {
  AUTO_SAVE: 'casegen.unit.autosave',
  DRAFTS: 'casegen.unit.drafts',
} as const

/** 向导步骤数，草稿摘要里显示「步骤 x/N」 */
export const UNIT_GEN_STEP_COUNT = 4

/** 单元测试用例页面的一次完整状态快照（自动保存与草稿共用） */
export interface UnitAutoSaveData {
  /** 当前向导步骤下标 */
  current: number
  /** 用户输入的源码目录路径 */
  path: string
  /** 最近一次扫描结果（含文件树清单） */
  scanResult: SourceScanResult | null
  languageFilter: string
  keyword: string
  /** 勾选的被测文件相对路径 */
  selectedPaths: string[]
  /** 文件树展开的目录 key */
  expandedKeys: string[]
  /** 可编辑的三级 Module 划分 */
  division: UnitEditableDivision | null
  divisionInfo: UnitDivisionInfo | null
  /** 用户指定的测试目录（生成固定模板的目标路径） */
  testDirectory: string
  /** 最近一次生成测试目录的结果 */
  scaffoldResult: UnitTestScaffoldResult | null
  timestamp: number
}

// ── 自动保存（当前编辑状态）──────────────────────────────

let pendingAutoSave: UnitAutoSaveData | null = null
let autoSaveTimer: ReturnType<typeof setTimeout> | null = null

function writeAutoSave(data: UnitAutoSaveData): void {
  try {
    sessionStorage.setItem(STORAGE_KEYS.AUTO_SAVE, JSON.stringify(data))
  } catch {
    /* 忽略存储异常（例如超出配额） */
  }
}

/** 防抖保存自动状态：扫描结果可能较大，避免每次编辑都重复序列化 */
export function autosaveUnitState(data: UnitAutoSaveData): void {
  pendingAutoSave = data
  if (autoSaveTimer) clearTimeout(autoSaveTimer)
  autoSaveTimer = setTimeout(() => {
    if (pendingAutoSave) writeAutoSave(pendingAutoSave)
    pendingAutoSave = null
    autoSaveTimer = null
  }, 400)
}

/** 立即写入尚未落盘的自动保存数据（页面关闭 / 切换步骤前调用） */
export function flushUnitAutoSave(): void {
  if (autoSaveTimer) {
    clearTimeout(autoSaveTimer)
    autoSaveTimer = null
  }
  if (pendingAutoSave) {
    writeAutoSave(pendingAutoSave)
    pendingAutoSave = null
  }
}

/** 读取自动保存的状态 */
export function loadUnitAutoSave(): UnitAutoSaveData | null {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEYS.AUTO_SAVE)
    if (!raw) return null
    return JSON.parse(raw) as UnitAutoSaveData
  } catch {
    return null
  }
}

/** 清除自动保存状态 */
export function clearUnitAutoSave(): void {
  if (autoSaveTimer) {
    clearTimeout(autoSaveTimer)
    autoSaveTimer = null
  }
  pendingAutoSave = null
  try {
    sessionStorage.removeItem(STORAGE_KEYS.AUTO_SAVE)
  } catch {
    /* ignore */
  }
}

// ── 草稿箱（手动保存）───────────────────────────────────

export interface UnitDraftItem {
  id: string
  name: string
  createdAt: number
  updatedAt: number
  data: UnitAutoSaveData
}

function createDraftId(): string {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
      return crypto.randomUUID()
    }
  } catch {
    /* ignore */
  }
  return `unit-draft-${Date.now()}-${Math.floor(Math.random() * 1e6)}`
}

/** 获取所有单元测试用例草稿 */
export function getAllUnitDrafts(): UnitDraftItem[] {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEYS.DRAFTS)
    if (!raw) return []
    return JSON.parse(raw) as UnitDraftItem[]
  } catch {
    return []
  }
}

function persistUnitDrafts(drafts: UnitDraftItem[]): boolean {
  try {
    sessionStorage.setItem(STORAGE_KEYS.DRAFTS, JSON.stringify(drafts))
    return true
  } catch {
    return false
  }
}

/** 保存新草稿或更新已有草稿 */
export function saveUnitDraft(draft: UnitDraftItem): UnitDraftItem {
  const drafts = getAllUnitDrafts()
  const idx = drafts.findIndex((d) => d.id === draft.id)
  if (idx >= 0) {
    drafts[idx] = { ...draft, updatedAt: Date.now() }
  } else {
    drafts.push({
      ...draft,
      createdAt: draft.createdAt || Date.now(),
      updatedAt: Date.now(),
    })
  }
  persistUnitDrafts(drafts)
  return drafts[idx >= 0 ? idx : drafts.length - 1]
}

/** 删除草稿 */
export function deleteUnitDraft(id: string): boolean {
  return persistUnitDrafts(getAllUnitDrafts().filter((d) => d.id !== id))
}

/** 为草稿生成新 id（草稿箱内「另存为」时使用） */
export function newUnitDraftId(): string {
  return createDraftId()
}
