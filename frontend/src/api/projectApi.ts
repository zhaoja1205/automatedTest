/**
 * 统一项目 API（P4/P5）：项目汇总、阶段状态、绑定、关联、平台模板。
 */
import api from './axios'

export type { StageKey, StageStatus } from '../constants/stageStatus'

export interface StageStat {
  enabled: boolean
  entry: string
  status: string
  stats: Record<string, number | string | boolean>
  warnings: string[]
  gate_messages: string[]
}

export interface ProjectScope {
  [stage: string]: { enabled: boolean; entry: string }
}

export interface ProjectCoverage {
  requirements_total?: number
  requirements_with_sw_test?: number
  requirements_sw_test_pass_rate?: number
  details_with_unit_test?: number
  arch_with_integration_test?: number
  sw_cases_total?: number
  sw_cases_linked?: number
  sw_cases_unlinked?: number
  unit_cases_total?: number
  integration_cases_total?: number
  req_coverage_rate?: number
  [key: string]: unknown
}

export interface ProjectSummary {
  project_id: string
  name: string
  project_code: string
  platform: string
  project_type: string
  created_at: string
  updated_at: string
  trace_policy: string
  scope: ProjectScope
  capabilities: string[]
  stages: Record<string, StageStat>
  overall: { enabled: string[]; completed: string[]; missing: string[] }
  coverage: ProjectCoverage
  last_run_at: string
  last_run_id: string
}

export interface ProjectLink {
  id: string
  from_type: string
  from_id: string
  case_version?: string
  to_type: string
  to_id: string
  relation: string
  source: string
  created_at?: string
}

export interface PlatformTemplateSummary {
  name: string
  description: string
  updated_at: string
  board_name: string
  case_template_count: number
  case_categories: string[]
}

export interface PlatformTemplate extends PlatformTemplateSummary {
  board: Record<string, any>
  criteria: Record<string, any>
  case_templates: Array<Record<string, any>>
  defaults: Record<string, any>
  pending_fields: string[]
  source?: string
}

export interface PlatformSchemaResponse {
  criteria_methods?: Array<string | { value: string; label?: string }>
  oracles?: Array<string | { value: string; label?: string }>
  case_categories?: Array<string | { value: string; label?: string }>
  board_types?: Array<string | { value: string; label?: string }>
  artifact_types?: Array<string | { value: string; label?: string }>
}

export interface PlatformGenerateResponse {
  platform: {
    board: Record<string, any>
    criteria: Record<string, any>
    defaults: Record<string, any>
    case_templates: Array<Record<string, any>>
  }
  pending_fields: string[]
  issues: Array<{ level?: string; message?: string; code?: string; path?: string }>
  summary?: { lines: string[] }
}

export interface PlatformDraftResponse {
  platform: {
    board?: Record<string, any>
    criteria?: Record<string, any>
    defaults?: Record<string, any>
    case_templates?: Array<Record<string, any>>
  }
  pending_fields?: string[]
  issues?: Array<{ level?: string; message?: string }>
  ai_meta?: Record<string, any>
  ai_error?: string
}

export const listProjectSummaries = () =>
  api.get<{ projects: ProjectSummary[] }>('/projects/summary')

export const getProjectSummaryOne = async (id: string): Promise<{ data: ProjectSummary }> => {
  const res = await api.get<{ projects: ProjectSummary[] }>('/projects/summary')
  const item = (res.data.projects || []).find((p) => p.project_id === id)
  if (!item) throw new Error('项目不存在')
  return { data: item }
}

export const getProjectStages = (id: string) =>
  api.get<{ project_id: string; trace_policy: string; stages: Record<string, StageStat>; overall: any }>(
    `/projects/${id}/stages`,
  )

export const getProjectScope = (id: string) =>
  api.get<{ project_id: string; scope: ProjectScope; trace_policy: string }>(`/projects/${id}/scope`)

export const updateProjectScope = (id: string, payload: {
  scope?: ProjectScope
  trace_policy?: string
}) => api.put<{ project_id: string; scope: ProjectScope; trace_policy: string }>(
  `/projects/${id}/scope`, payload,
)

export const bindUnitRoot = (id: string, testRoot: string) =>
  api.put(`/projects/${id}/unit/bind`, { test_root: testRoot })

export const bindIntegrationRoot = (id: string, testRoot: string) =>
  api.put(`/projects/${id}/integration/bind`, { test_root: testRoot })

export const listProjectLinks = (id: string, params?: Record<string, string>) =>
  api.get<{ links: ProjectLink[]; total: number }>(`/projects/${id}/links`, { params })

export const addProjectLinks = (
  id: string,
  links: Array<Partial<ProjectLink>>,
) => api.post<{ added: ProjectLink[]; skipped: ProjectLink[]; total: number }>(
  `/projects/${id}/links`, { links },
)

export const deleteProjectLink = (id: string, linkId: string) =>
  api.delete<{ deleted: boolean }>(`/projects/${id}/links/${linkId}`)

export const autoProjectLinks = (id: string) =>
  api.post<{
    added: number
    skipped: number
    total: number
    matched: Record<string, number>
    unmatched: Record<string, string[]>
  }>(`/projects/${id}/links/auto`)

export const getTraceSummary = (id: string) =>
  api.get<{
    project_id: string
    ready: boolean
    missing: string[]
    messages: string[]
    warnings: string[]
    gate_messages: string[]
    stages: Record<string, Record<string, number>>
    coverage: ProjectCoverage
    unlinked: Record<string, unknown[]>
  }>(`/projects/${id}/trace/summary`)

export const getTraceCoverage = (id: string) =>
  api.get<ProjectCoverage & { project_id: string }>(`/projects/${id}/trace/coverage`)

// ---- 平台模板（P5） ----

export const listPlatforms = () =>
  api.get<{ platforms: PlatformTemplateSummary[] }>('/platforms')

export const getPlatform = (name: string) =>
  api.get<PlatformTemplate>(`/platforms/${encodeURIComponent(name)}`)

export const savePlatform = (name: string, payload: Partial<PlatformTemplate>) =>
  api.post<PlatformTemplate>(`/platforms/${encodeURIComponent(name)}`, payload)

export const deletePlatform = (name: string) =>
  api.delete<{ deleted: boolean }>(`/platforms/${encodeURIComponent(name)}`)

export const getPlatformSchema = () =>
  api.get<PlatformSchemaResponse>('/platforms/schema')

export const generatePlatform = (payload: Record<string, any>) =>
  api.post<PlatformGenerateResponse>('/platforms/generate', payload)

export const generatePlatformDraft = (payload: {
  description: string
  name?: string
  files?: string[]
}) => api.post<PlatformDraftResponse>('/platforms/generate-draft', payload)

export const createProjectFromPlatform = (payload: {
  name: string
  project_code?: string
  platform: string
  scope?: ProjectScope
  trace_policy?: string
}) => api.post<Record<string, any>>('/projects/from-platform', payload)
