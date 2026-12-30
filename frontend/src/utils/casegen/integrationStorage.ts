/**
 * 集成测试用例模块的 sessionStorage 持久化与草稿箱工具。
 *
 * - 自动保存：页面全部编辑状态（源码路径、扫描结果、被测文件勾选、
 *   头文件复制开关、额外头文件扫描路径、测试目录与生成结果）防抖写入 sessionStorage，刷新页面后自动恢复。
 * - 草稿箱：手动保存的命名快照，可恢复、重命名、删除。
 *
 * 与单元测试模块使用独立的存储 key，两者草稿互不影响。
 */
import type {
  IntegrationTestScaffoldResult,
  SourceScanResult,
} from '../../types/casegen'

const STORAGE_KEYS = {
  AUTO_SAVE: 'casegen.integration.autosave',
  DRAFTS: 'casegen.integration.drafts',
} as const

/** 向导步骤数，草稿摘要里显示「步骤 x/N」 */
export const INTEGRATION_GEN_STEP_COUNT = 3

/** 集成测试用例页面的一次完整状态快照（自动保存与草稿共用） */
export interface IntegrationAutoSaveData {
  current: number
  path: string
  scanResult: SourceScanResult | null
  languageFilter: string
  keyword: string
  selectedPaths: string[]
  expandedKeys: string[]
  /** 是否在生成套件时扫描并复制头文件（默认 true） */
  copyHeaders?: boolean
  /** 手动添加的额外头文件扫描路径（头文件与源码不在同一仓库时使用） */
  headerScanPaths?: string[]
  testDirectory: string
  scaffoldResult: IntegrationTestScaffoldResult | null
  timestamp: number
}

// ── 自动保存（当前编辑状态）──────────────────────────────

let pendingAutoSave: IntegrationAutoSaveData | null = null
let autoSaveTimer: ReturnType<typeof setTimeout> | null = null

function writeAutoSave(data: IntegrationAutoSaveData): void {
  try {
    sessionStorage.setItem(STORAGE_KEYS.AUTO_SAVE, JSON.stringify(data))
  } catch {
    /* 忽略存储异常（例如超出配额） */
  }
}

/** 防抖保存自动状态：扫描结果可能较大，避免每次编辑都重复序列化 */
export function autosaveIntegrationState(data: IntegrationAutoSaveData): void {
  pendingAutoSave = data
  if (autoSaveTimer) clearTimeout(autoSaveTimer)
  autoSaveTimer = setTimeout(() => {
    if (pendingAutoSave) writeAutoSave(pendingAutoSave)
    pendingAutoSave = null
    autoSaveTimer = null
  }, 400)
}

/** 立即写入尚未落盘的自动保存数据（页面关闭 / 切换步骤前调用） */
export function flushIntegrationAutoSave(): void {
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
export function loadIntegrationAutoSave(): IntegrationAutoSaveData | null {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEYS.AUTO_SAVE)
    if (!raw) return null
    return JSON.parse(raw) as IntegrationAutoSaveData
  } catch {
    return null
  }
}

/** 清除自动保存状态 */
export function clearIntegrationAutoSave(): void {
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

export interface IntegrationDraftItem {
  id: string
  name: string
  createdAt: number
  updatedAt: number
  data: IntegrationAutoSaveData
}

function createDraftId(): string {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
      return crypto.randomUUID()
    }
  } catch {
    /* ignore */
  }
  return `integration-draft-${Date.now()}-${Math.floor(Math.random() * 1e6)}`
}

/** 获取所有集成测试用例草稿 */
export function getAllIntegrationDrafts(): IntegrationDraftItem[] {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEYS.DRAFTS)
    if (!raw) return []
    return JSON.parse(raw) as IntegrationDraftItem[]
  } catch {
    return []
  }
}

function persistIntegrationDrafts(drafts: IntegrationDraftItem[]): boolean {
  try {
    sessionStorage.setItem(STORAGE_KEYS.DRAFTS, JSON.stringify(drafts))
    return true
  } catch {
    return false
  }
}

/** 保存新草稿或更新已有草稿 */
export function saveIntegrationDraft(draft: IntegrationDraftItem): IntegrationDraftItem {
  const drafts = getAllIntegrationDrafts()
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
  persistIntegrationDrafts(drafts)
  return drafts[idx >= 0 ? idx : drafts.length - 1]
}

/** 删除草稿 */
export function deleteIntegrationDraft(id: string): boolean {
  return persistIntegrationDrafts(getAllIntegrationDrafts().filter((d) => d.id !== id))
}

/** 为草稿生成新 id（草稿箱内「另存为」时使用） */
export function newIntegrationDraftId(): string {
  return createDraftId()
}
