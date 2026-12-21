/**
 * 阶段版本管理 API（swe1~swe6 通用）。
 *
 * 工作副本在 project.json 当前阶段字段；「保存版本」把工作副本快照到
 * versions/<stage>/<canonical>.json，支持冲突覆盖确认、激活与删除。
 */
import api from './axios'

export type StageVersionStage = 'swe1' | 'swe2' | 'swe3' | 'swe4' | 'swe5' | 'swe6'

export interface StageVersion {
  name: string
  canonical: string
  note: string
  created_at: string
  updated_at: string
  created_by: string
  based_on: string
  revision: number
  size: number
  sha256: string
  status: string
  active: boolean
  referenced_runs: number
  source?: string
}

export interface StageVersionListResponse {
  stage: string
  active: string
  versions: StageVersion[]
}

export interface StageVersionSaveResponse {
  saved: boolean
  overwritten: boolean
  version: StageVersion
}

export interface StageVersionConflictDetail {
  code: string
  message: string
  stage: string
  version: StageVersion
}

export interface StageVersionActivateResponse {
  active: string
  active_name?: string
  versions: StageVersion[]
}

export interface StageVersionDeleteResponse {
  message: string
  stage: string
  active: string
  versions: StageVersion[]
}

const base = (projectId: string, stage: StageVersionStage) =>
  `/projects/${encodeURIComponent(projectId)}/stages/${stage}/versions`

export const listStageVersions = (projectId: string, stage: StageVersionStage) =>
  api.get<StageVersionListResponse>(base(projectId, stage))

export const saveStageVersion = (
  projectId: string,
  stage: StageVersionStage,
  payload: { name: string; note?: string; force?: boolean },
) => api.post<StageVersionSaveResponse>(base(projectId, stage), payload)

export const getStageVersion = (projectId: string, stage: StageVersionStage, name: string) =>
  api.get<{ meta: StageVersion; content: unknown }>(
    `${base(projectId, stage)}/${encodeURIComponent(name)}`,
  )

export const activateStageVersion = (
  projectId: string,
  stage: StageVersionStage,
  name: string,
) => api.post<StageVersionActivateResponse>(
  `${base(projectId, stage)}/${encodeURIComponent(name)}/activate`,
)

export const deleteStageVersion = (
  projectId: string,
  stage: StageVersionStage,
  name: string,
  force = false,
) => api.delete<StageVersionDeleteResponse>(
  `${base(projectId, stage)}/${encodeURIComponent(name)}`,
  { params: force ? { force: true } : undefined },
)
