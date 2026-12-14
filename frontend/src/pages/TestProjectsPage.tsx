/**
 * 软件测试 — 测试项目管理页（P6）。
 *
 * 测试用例、执行记录与 profile 判据配置都归属项目，和 ASPICE 一致：
 * 项目类型 test，数据落在 runtime/creator_projects/<id>/。
 */
import { useCallback, useEffect, useState } from 'react'
import {
  Button, Input, message, Modal, Popconfirm, Select, Space, Table, Tag, Tooltip, Typography,
} from 'antd'
import {
  FolderOpenOutlined, PlusOutlined, DeleteOutlined, PlayCircleOutlined,
  ProfileOutlined, CloseOutlined, CheckOutlined,
} from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'
import { useStore } from '../stores/useStore'
import {
  listTestProjects,
  createTestProject,
  deleteTestProject,
  deleteProjectCaseVersion,
  listProjectCaseVersions,
  loadCasesFromProject,
  updateTestProjectProfile,
  getTestProject,
  type TestProjectSummary,
} from '../api/testProjectApi'
import { listProfiles, type ProfileListResponse } from '../api/profileApi'

const { Title, Paragraph } = Typography

export interface ProfileOption {
  value: string
  label: string
}

/** 由 /api/profiles 生成下拉选项：默认 + 各项目 profile，板卡单列 */
export function buildProfileOptions(list?: ProfileListResponse): ProfileOption[] {
  const options: ProfileOption[] = [{ value: '', label: '默认（defaults）' }]
  for (const p of list?.projects || []) {
    const name = p.replace(/^projects\//, '').replace(/\.yaml$/, '')
    options.push({ value: p, label: `${name}（项目 profile）` })
  }
  return options
}

export function buildBoardOptions(list?: ProfileListResponse): ProfileOption[] {
  const options: ProfileOption[] = [{ value: '', label: '默认（不指定板卡）' }]
  for (const b of list?.boards || []) {
    const name = b.replace(/^boards\//, '').replace(/\.yaml$/, '')
    options.push({ value: b, label: `${name}（板卡 profile）` })
  }
  return options
}

export default function TestProjectsPage() {
  const navigate = useNavigate()
  const store = useStore()
  const [projects, setProjects] = useState<TestProjectSummary[]>([])
  const [loading, setLoading] = useState(false)
  const [versions, setVersions] = useState<Record<string, { versions: string[]; active: string }>>({})
  const [createOpen, setCreateOpen] = useState(false)
  const [newName, setNewName] = useState('')
  const [newProfile, setNewProfile] = useState('')
  const [newBoard, setNewBoard] = useState('')
  const [creating, setCreating] = useState(false)
  const [busyId, setBusyId] = useState('')
  const [projectMeta, setProjectMeta] = useState<Record<string, { profile: string; board: string }>>({})
  const [profileList, setProfileList] = useState<ProfileListResponse | undefined>()

  const profileOptions = buildProfileOptions(profileList)
  const boardOptions = buildBoardOptions(profileList)

  const fetchProfileList = useCallback(async () => {
    try {
      setProfileList((await listProfiles()).data)
    } catch {
      // 平台配置目录不可读时只保留"默认"，不影响项目操作
      setProfileList(undefined)
    }
  }, [])

  useEffect(() => { fetchProfileList() }, [fetchProfileList])

  const fetchProjects = useCallback(async () => {
    setLoading(true)
    try {
      const res = await listTestProjects()
      setProjects(res.data)
      // 列表接口只返回项目外壳，profile / board 引用在 test 块里，逐项目取（项目数少）
      const metaEntries: Array<[string, { profile: string; board: string }]> = []
      for (const p of res.data) {
        try {
          const info = await getTestProject(p.project_id)
          metaEntries.push([p.project_id, {
            profile: info.data.test?.profile || '', board: info.data.test?.board || '',
          }])
        } catch {
          metaEntries.push([p.project_id, { profile: '', board: '' }])
        }
      }
      setProjectMeta(Object.fromEntries(metaEntries))
      // 逐个拉版本信息（项目数量少，串行请求可接受；失败不影响列表）
      const entries: Array<[string, { versions: string[]; active: string }]> = []
      for (const p of res.data) {
        try {
          const v = await listProjectCaseVersions(p.project_id)
          entries.push([p.project_id, v.data])
        } catch {
          entries.push([p.project_id, { versions: [], active: '' }])
        }
      }
      setVersions(Object.fromEntries(entries))
    } catch {
      message.error('加载测试项目失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { fetchProjects() }, [fetchProjects])

  const handleCreate = async () => {
    if (!newName.trim()) {
      message.warning('请输入项目名称')
      return
    }
    setCreating(true)
    try {
      const res = await createTestProject({
        name: newName.trim(), profile: newProfile, board: newBoard,
      })
      message.success('项目已创建')
      setCreateOpen(false)
      setNewName('')
      setNewProfile('')
      setNewBoard('')
      // 新建后直接绑定到当前会话，进入执行页即可上传用例
      store.setProject(res.data.project_id, res.data.name)
      fetchProjects()
    } catch {
      message.error('创建失败')
    } finally {
      setCreating(false)
    }
  }

  const handleDelete = async (id: string) => {
    try {
      await deleteTestProject(id)
      if (store.projectId === id) store.setProject('', '')
      message.success('已删除')
      fetchProjects()
    } catch {
      message.error('删除失败')
    }
  }

  /** 绑定项目并把某个版本的用例加载进当前会话 */
  const handleOpen = async (id: string, name: string, version = '') => {
    const info = versions[id]
    if (!version && (!info || !info.versions.length)) {
      // 没有用例版本时只绑定项目，用户可在执行页上传
      store.setProject(id, name)
      message.info('该项目还没有用例版本，可在「测试执行」页上传用例')
      navigate('/')
      return
    }
    setBusyId(id)
    try {
      const res = await loadCasesFromProject(id, version, true)
      // 记下实际加载到的版本，执行页与执行记录都靠它显示"当前用的是哪一版"
      store.setProject(id, name, res.data.version)
      store.setSourceFileName(`项目用例 ${res.data.version}`)
      message.success(`已加载 ${res.data.version}：${res.data.case_count} 条用例`)
      // 整页跳转，让执行页重新从会话拉取用例
      window.location.href = '/'
    } catch {
      message.error('加载项目用例失败')
    } finally {
      setBusyId('')
    }
  }

  const handleDeleteVersion = async (id: string, version: string) => {
    setBusyId(id)
    try {
      await deleteProjectCaseVersion(id, version)
      message.success(`已删除用例版本 ${version}`)
      fetchProjects()
    } catch (e) {
      const detail =
        (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      message.error(detail || '删除版本失败')
    } finally {
      setBusyId('')
    }
  }

  const handleProjectMetaChange = async (
    id: string,
    patch: { profile?: string; board?: string },
  ) => {
    setBusyId(id)
    try {
      const res = await updateTestProjectProfile(id, patch)
      if (patch.board !== undefined) message.success('已切换板卡 profile')
      else message.success(`已切换到 profile：${res.data.resolved_profile.name}`)
      fetchProjects()
    } catch {
      message.error(patch.board !== undefined ? '保存板卡 profile 失败' : '保存 profile 失败')
    } finally {
      setBusyId('')
    }
  }

  const columns = [
    {
      title: '项目名称',
      dataIndex: 'name',
      key: 'name',
      render: (name: string, r: TestProjectSummary) => (
        <Space>
          <span>{name}</span>
          {store.projectId === r.project_id && <Tag color="green">当前会话</Tag>}
        </Space>
      ),
    },
    {
      title: '用例版本',
      key: 'versions',
      width: 320,
      render: (_: unknown, r: TestProjectSummary) => {
        const info = versions[r.project_id]
        if (!info || info.versions.length === 0) return <span style={{ color: '#999' }}>暂无</span>
        return (
          <Space size={4} wrap>
            {info.versions.map((v) => {
              // 点击加载会把该版本同步设为项目生效版本，所以"生效版本"只有一个；
              // 当前会话正在用的那个额外加对勾，其余生效版本仍可点击切换
              const isActive = v === info.active
              const isLoaded =
                store.projectId === r.project_id && !!store.caseVersion && v === store.caseVersion
              return (
                <Space key={v} size={2}>
                  <Tooltip
                    title={
                      isLoaded
                        ? `${v}（当前会话已加载，项目生效版本）`
                        : isActive
                          ? `${v}（项目生效版本，点击重新加载）`
                          : `点击加载 ${v}，并设为项目生效版本`
                    }
                  >
                    <Tag
                      color={isActive ? 'blue' : undefined}
                      style={{
                        cursor: 'pointer',
                        userSelect: 'none',
                        fontWeight: isLoaded ? 600 : undefined,
                      }}
                      onClick={() => handleOpen(r.project_id, r.name, v)}
                    >
                      {isLoaded && <CheckOutlined style={{ marginRight: 4 }} />}
                      {v}
                    </Tag>
                  </Tooltip>
                  {!isActive && (
                    <Popconfirm
                      title={`删除用例版本 ${v}？`}
                      description="该版本的用例与上传的 Excel 原件会一并删除，执行记录保留。"
                      onConfirm={() => handleDeleteVersion(r.project_id, v)}
                    >
                      <Button
                        type="text"
                        size="small"
                        danger
                        icon={<CloseOutlined style={{ fontSize: 10 }} />}
                      />
                    </Popconfirm>
                  )}
                </Space>
              )
            })}
          </Space>
        )
      },
    },
    {
      title: 'Profile',
      key: 'profile',
      width: 220,
      render: (_: unknown, r: TestProjectSummary) => (
        <Select
          size="small"
          style={{ width: 200 }}
          value={projectMeta[r.project_id]?.profile ?? ''}
          placeholder="切换 profile…"
          loading={busyId === r.project_id}
          onChange={(v) => handleProjectMetaChange(r.project_id, { profile: v })}
          options={profileOptions}
        />
      ),
    },
    {
      title: '板卡',
      key: 'board',
      width: 220,
      render: (_: unknown, r: TestProjectSummary) => (
        <Select
          size="small"
          style={{ width: 200 }}
          value={projectMeta[r.project_id]?.board ?? ''}
          placeholder="选择板卡 profile…"
          loading={busyId === r.project_id}
          onChange={(v) => handleProjectMetaChange(r.project_id, { board: v })}
          options={boardOptions}
        />
      ),
    },
    { title: '更新时间', dataIndex: 'updated_at', key: 'updated_at', width: 180 },
    {
      title: '操作',
      key: 'actions',
      width: 240,
      render: (_: unknown, r: TestProjectSummary) => (
        <Space size={4}>
          <Button
            type="link"
            size="small"
            icon={<PlayCircleOutlined />}
            loading={busyId === r.project_id}
            onClick={() => handleOpen(r.project_id, r.name)}
          >
            打开
          </Button>
          <Popconfirm title="删除此项目？用例与执行记录归属会一并移除关联。" onConfirm={() => handleDelete(r.project_id)}>
            <Button type="link" size="small" danger icon={<DeleteOutlined />} />
          </Popconfirm>
        </Space>
      ),
    },
  ]

  return (
    <div style={{ padding: 24 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
        <Title level={4} style={{ margin: 0 }}>
          <FolderOpenOutlined style={{ marginRight: 8 }} />
          测试项目管理
        </Title>
        <Space>
          <Button icon={<ProfileOutlined />} onClick={() => navigate('/records/runs')}>
            执行记录
          </Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
            新建项目
          </Button>
        </Space>
      </div>
      <Paragraph type="secondary" style={{ marginBottom: 16 }}>
        用例按版本保存在项目下，执行记录按项目归档；项目 profile 决定判据阈值与 Oracle 映射（如关键字匹配率、fps 容差）。
      </Paragraph>

      <Table
        rowKey="project_id"
        columns={columns}
        dataSource={projects}
        loading={loading}
        pagination={false}
        size="small"
        locale={{ emptyText: '还没有测试项目，点击「新建项目」开始' }}
      />

      <Modal
        title="新建测试项目"
        open={createOpen}
        confirmLoading={creating}
        onCancel={() => { setCreateOpen(false); setNewName(''); setNewProfile(''); setNewBoard('') }}
        onOk={handleCreate}
        okText="创建"
      >
        <Paragraph type="secondary">
          创建后会立即绑定到当前会话，可直接在「测试执行」页上传用例。
        </Paragraph>
        <Space direction="vertical" style={{ width: '100%' }} size={12}>
          <Input
            placeholder="项目名称（如 chery）"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            onPressEnter={handleCreate}
          />
          <Select
            style={{ width: '100%' }}
            value={newProfile}
            onChange={setNewProfile}
            options={profileOptions}
          />
          <Select
            style={{ width: '100%' }}
            value={newBoard}
            onChange={setNewBoard}
            options={boardOptions}
          />
        </Space>
      </Modal>
    </div>
  )
}
