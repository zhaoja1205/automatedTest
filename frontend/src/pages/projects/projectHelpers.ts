/**
 * 统一项目页面公用工具（P4）。
 */
import type { ProjectScope, StageStat } from '../../api/projectApi'
import { STAGE_KEYS, type StageKey } from '../../constants/stageStatus'

/** 阶段状态里统计字段的可读描述 */
export function stageStatText(stage: string, stat?: StageStat): string {
  if (!stat || stat.status === 'disabled') return ''
  const s = stat.stats || {}
  switch (stage) {
    case 'swe1':
      return `可溯源需求 ${s.requirements_traceable ?? 0}/${s.requirements_total ?? 0}`
    case 'swe2':
      return `有效映射 ${s.mappings_valid ?? 0}/${s.mappings_total ?? 0}`
    case 'swe3':
      return `设计项 ${s.design_items ?? 0}，追溯明细 ${s.trace_rows ?? 0}`
    case 'swe4':
    case 'swe5': {
      if (!s.bound) return '未绑定测试目录'
      return `已绑定：${s.test_root || '-'}`
    }
    case 'swe6':
      return `用例 ${s.cases_total ?? 0} 条，已关联 ${s.cases_linked ?? 0} 条`
    default:
      return ''
  }
}

/** scope 里第一个启用的阶段（默认 swe1） */
export function firstEnabledStage(scope?: ProjectScope): string {
  for (const stage of STAGE_KEYS) {
    const item = scope?.[stage]
    if (!item || item.enabled) return stage
  }
  return 'swe1'
}

/** 记录项目最后停留的阶段 */
export function rememberLastStage(projectId: string, stage: string) {
  try {
    localStorage.setItem(`project.lastStage.${projectId}`, stage)
  } catch {
    // ignore
  }
}

/** 读取项目最后停留的阶段 */
export function getLastStage(projectId: string): string {
  try {
    return localStorage.getItem(`project.lastStage.${projectId}`) || ''
  } catch {
    return ''
  }
}

// ---- 全局项目上下文记忆（UI 修复方案 P0 0-2） ----

const LAST_PROJECT_KEY = 'app.lastProjectId'
const LAST_PROJECT_NAME_KEY = 'app.lastProjectName'
const LAST_ROUTE_BY_TAB_KEY = 'app.lastRouteByTab'
export const LAST_PROJECT_EVENT = 'app-last-project-changed'

export type HeaderTabKey = 'projects' | 'workbench' | 'analysis' | 'config'

/** 记录最近打开的项目（供顶栏「项目」Tab 与侧栏「当前项目」恢复上下文） */
export function rememberLastProject(projectId: string, name?: string) {
  try {
    localStorage.setItem(LAST_PROJECT_KEY, projectId)
    if (name) localStorage.setItem(LAST_PROJECT_NAME_KEY, name)
    window.dispatchEvent(new Event(LAST_PROJECT_EVENT))
  } catch {
    // ignore
  }
}

export function getLastProject(): string | null {
  try {
    return localStorage.getItem(LAST_PROJECT_KEY) || null
  } catch {
    return null
  }
}

export function getLastProjectName(): string | null {
  try {
    return localStorage.getItem(LAST_PROJECT_NAME_KEY) || null
  } catch {
    return null
  }
}

export function clearLastProject() {
  try {
    localStorage.removeItem(LAST_PROJECT_KEY)
    localStorage.removeItem(LAST_PROJECT_NAME_KEY)
    window.dispatchEvent(new Event(LAST_PROJECT_EVENT))
  } catch {
    // ignore
  }
}

/** 记录各顶栏 Tab 最后停留的路由（pathname + search） */
export function rememberTabRoute(tab: HeaderTabKey | string, path: string) {
  try {
    const raw = localStorage.getItem(LAST_ROUTE_BY_TAB_KEY)
    const map = raw ? JSON.parse(raw) as Record<string, string> : {}
    map[tab] = path
    localStorage.setItem(LAST_ROUTE_BY_TAB_KEY, JSON.stringify(map))
  } catch {
    // ignore
  }
}

export function getTabRoute(tab: HeaderTabKey | string): string | null {
  try {
    const raw = localStorage.getItem(LAST_ROUTE_BY_TAB_KEY)
    if (!raw) return null
    const map = JSON.parse(raw) as Record<string, string>
    return map[tab] || null
  } catch {
    return null
  }
}

/** 由勾选的阶段 key 生成完整 scope 对象（六个阶段齐全） */
export function buildScope(enabledStages: StageKey[], current?: ProjectScope): ProjectScope {
  const out: ProjectScope = {}
  for (const stage of STAGE_KEYS) {
    out[stage] = {
      enabled: enabledStages.includes(stage),
      entry: 'project',
      ...(current?.[stage] ? { entry: current[stage].entry || 'project' } : {}),
    }
  }
  return out
}
