/**
 * 测试项目外壳 API（P6）。
 *
 * 测试模块与 ASPICE / 用例创建共享同一项目实体，项目类型为 test。
 * 项目下保存用例版本、profile（判据配置）与执行历史归属。
 */
import api from './axios'
import type { UploadExcelResponse } from '../types'

export interface TestProjectSummary {
  project_id: string
  name: string
  created_at: string
  updated_at: string
  project_type?: string
}

export interface TestProjectTestBlock {
  profile: string
  active_case_version: string
  case_versions: string[]
  board: string
}

export interface TestProject extends TestProjectSummary {
  test?: TestProjectTestBlock
}

export const listTestProjects = () => api.get<TestProjectSummary[]>('/projects')

export const createTestProject = (payload: {
  name: string
  profile?: string
  board?: string
  project_code?: string
  platform?: string
  scope?: Record<string, { enabled: boolean; entry: string }>
  trace_policy?: string
}) => api.post<TestProject>('/projects', payload)

export const getTestProject = (id: string) => api.get<TestProject>(`/projects/${id}`)

/** 当前会话绑定的项目（未绑定返回空 project_id） */
export const getCurrentProject = () =>
  api.get<{ project_id: string; name: string; case_version: string }>(
    '/projects/current',
  )

export const deleteTestProject = (id: string) =>
  api.delete<{ message: string }>(`/projects/${id}`)

export const updateTestProjectProfile = (
  id: string,
  payload: { profile?: string; board?: string },
) =>
  api.put<{
    message: string
    test: TestProjectTestBlock
    resolved_profile: { name: string; criterion_mapping: Record<string, unknown> }
  }>(`/projects/${id}/profile`, payload)

export const listProjectCaseVersions = (id: string) =>
  api.get<{ versions: string[]; active: string }>(`/projects/${id}/case-versions`)

/** 删除项目的一个用例版本（当前生效版本不可删） */
export const deleteProjectCaseVersion = (id: string, version: string) =>
  api.delete<{ message: string; version: string; versions: string[] }>(
    `/projects/${id}/case-versions/${encodeURIComponent(version)}`,
  )

/** 把项目里保存的用例加载到当前会话（setActive 时同时设为项目生效版本） */export const loadCasesFromProject = (
  id: string,
  version = '',
  setActive = true,
) =>
  api.post<{
    message: string
    case_count: number
    sheets: string[]
    project_id: string
    version: string
    active_version: string
  }>('/cases/load-from-project', null, {
    params: { project_id: id, version, set_active: setActive },
  })

/** 把当前会话的用例存成项目的一个版本 */
export const saveCasesToProject = (id: string, version = '') =>
  api.post<{ message: string; version: string; case_count: number }>(
    '/cases/save-to-project',
    null,
    { params: { project_id: id, version } },
  )

/** 上传 Excel 到指定项目（用例落盘到项目版本目录） */
export const uploadProjectExcel = (file: File, projectId: string, version = '') => {
  const form = new FormData()
  form.append('file', file)
  return api.post<UploadExcelResponse>('/excel/upload', form, {
    params: { project_id: projectId, ...(version ? { version } : {}) },
    headers: { 'Content-Type': 'multipart/form-data' },
  })
}

// ---------------------------------------------------------------------------
// 项目内联判据配置（界面表单填写，存 project.json 的 test.criteria）
// ---------------------------------------------------------------------------

/** 界面表单 → 项目内联配置的原始形状（与 profile 同结构） */
export type ProjectCriteria = Record<string, any>

export interface ProjectCriteriaResponse {
  criteria: ProjectCriteria
  /** defaults + 内联合并后的最终生效结果 */
  resolved: Record<string, any>
  /** on = 确定性判据不满足会直接判 Fail，不再调用 AI */
  gate_mode: 'on' | 'off'
  /** inline = 用的是表单里填的；file = 回落到 profile 文件引用 */
  source: 'inline' | 'file'
}

/** 读项目的内联判据配置 */
export const getProjectCriteria = (id: string) =>
  api.get<ProjectCriteriaResponse>(`/projects/${id}/criteria`, { timeout: 15000 })

/** 保存项目的内联判据配置（整体替换，空对象 = 回到 defaults 原有规则） */
export const updateProjectCriteria = (id: string, criteria: ProjectCriteria) =>
  api.put<{ message: string; criteria: ProjectCriteria; resolved: Record<string, any>;
            gate_mode: 'on' | 'off' }>(
    `/projects/${id}/criteria`,
    { criteria },
    { timeout: 15000 },
  )
