/**
 * 平台模板页（P5，方案 §7）。
 *
 * 平台模板 = board.yaml + criteria.yaml + case_templates/*.json + defaults。
 * 新建项目时选择平台模板一键复用判据与用例参数。
 */
import { useCallback, useEffect, useState } from 'react'
import {
  Alert, Button, Card, Empty, Input, Modal, Popconfirm, Segmented, Select,
  Space, Table, Tabs, Tag, Typography, message,
} from 'antd'
import {
  DeleteOutlined, EditOutlined, ImportOutlined, PlusOutlined, ReloadOutlined, RobotOutlined,
} from '@ant-design/icons'
import {
  deletePlatform,
  getPlatform,
  listPlatforms,
  savePlatform,
  type PlatformTemplate,
  type PlatformTemplateSummary,
} from '../api/projectApi'
import PlatformWizard, { type WizardSavePayload } from '../components/PlatformWizard'
import { getProjectCriteria, listTestProjects, type TestProjectSummary } from '../api/testProjectApi'

const { Text, Title, Paragraph } = Typography
const { TextArea } = Input

function formatJson(value: unknown) {
  try {
    return JSON.stringify(value ?? {}, null, 2)
  } catch {
    return '{}'
  }
}

function parseJsonObject(text: string, fallback: object = {}) {
  if (!text.trim()) return fallback
  return JSON.parse(text)
}

export default function PlatformsPage() {
  const [platforms, setPlatforms] = useState<PlatformTemplateSummary[]>([])
  const [loading, setLoading] = useState(false)
  const [editing, setEditing] = useState<PlatformTemplate | null>(null)
  const [modalOpen, setModalOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState('')
  const [editMode, setEditMode] = useState<'wizard' | 'json'>('wizard')
  const [prefillFrom, setPrefillFrom] = useState<PlatformTemplate | null>(null)
  const [importOpen, setImportOpen] = useState(false)
  const [importing, setImporting] = useState(false)
  const [importProjectId, setImportProjectId] = useState<string | undefined>(undefined)
  const [projectOptions, setProjectOptions] = useState<TestProjectSummary[]>([])

  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [boardText, setBoardText] = useState('{}')
  const [criteriaText, setCriteriaText] = useState('{}')
  const [defaultsText, setDefaultsText] = useState('{}')
  const [templatesText, setTemplatesText] = useState('[]')

  const fetchList = useCallback(async () => {
    setLoading(true)
    try {
      const res = await listPlatforms()
      setPlatforms(res.data.platforms || [])
    } catch {
      message.error('加载平台模板失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { void fetchList() }, [fetchList])

  const openEdit = async (platformName: string) => {
    setFormError('')
    try {
      const res = await getPlatform(platformName)
      const p = res.data
      setEditing(p)
      setName(p.name)
      setDescription(p.description || '')
      setBoardText(formatJson(p.board))
      setCriteriaText(formatJson(p.criteria))
      setDefaultsText(formatJson(p.defaults))
      setTemplatesText(formatJson(p.case_templates))
      setPrefillFrom(null)
      setEditMode('wizard')
      setModalOpen(true)
    } catch {
      message.error('加载平台模板详情失败')
    }
  }

  const openNew = () => {
    setEditing(null)
    setName('')
    setDescription('')
    setBoardText(formatJson({ name: '', connection: {}, components: {}, usable_mask_positions: '<★需实测>' }))
    setCriteriaText(formatJson({}))
    setDefaultsText(formatJson({}))
    setTemplatesText('[]')
    setFormError('')
    setPrefillFrom(null)
    setEditMode('wizard')
    setModalOpen(true)
  }

  const handleSave = async () => {
    if (!/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(name.trim())) {
      setFormError('平台名称只能包含字母、数字、下划线和连字符，且以字母或数字开头')
      return
    }
    let board: object
    let criteria: object
    let defaults: object
    let templates: Array<Record<string, unknown>>
    try {
      board = parseJsonObject(boardText)
      criteria = parseJsonObject(criteriaText)
      defaults = parseJsonObject(defaultsText)
      const parsedTemplates = JSON.parse(templatesText.trim() || '[]')
      if (!Array.isArray(parsedTemplates)) throw new Error('case_templates 必须是数组')
      templates = parsedTemplates
    } catch (e) {
      setFormError(`JSON 格式有误：${(e as Error).message}`)
      return
    }
    setSaving(true)
    setFormError('')
    try {
      await savePlatform(name.trim(), {
        description,
        board,
        criteria,
        defaults,
        case_templates: templates,
      })
      message.success('平台模板已保存')
      setModalOpen(false)
      void fetchList()
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setFormError(typeof detail === 'string' && detail ? detail : '保存失败')
    } finally {
      setSaving(false)
    }
  }

  const handleWizardSave = async (payload: WizardSavePayload) => {
    setSaving(true)
    setFormError('')
    try {
      await savePlatform(payload.name, {
        description: payload.description,
        board: payload.board,
        criteria: payload.criteria,
        defaults: payload.defaults,
        case_templates: payload.case_templates,
        source: 'wizard',
      })
      message.success('平台模板已保存')
      setModalOpen(false)
      void fetchList()
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setFormError(typeof detail === 'string' && detail ? detail : '保存失败')
    } finally {
      setSaving(false)
    }
  }

  const openImport = async () => {
    setImportProjectId(undefined)
    setImportOpen(true)
    try {
      const res = await listTestProjects()
      setProjectOptions(Array.isArray(res.data) ? res.data : [])
    } catch {
      setProjectOptions([])
    }
  }

  const handleImportFromProject = async () => {
    if (!importProjectId) {
      message.warning('请选择项目')
      return
    }
    setImporting(true)
    try {
      const res = await getProjectCriteria(importProjectId)
      const raw = res.data.criteria || {}
      const resolved = res.data.resolved || {}
      const src = Object.keys(raw).length ? raw : resolved
      const criteria: Record<string, any> = {}
      if (src.criterion_mapping) criteria.criterion_mapping = src.criterion_mapping
      if (src.oracles) criteria.oracles = src.oracles
      if (src.semantic_hints) criteria.semantic_hints = src.semantic_hints
      const board: Record<string, any> = src.board && typeof src.board === 'object' ? src.board : {}
      const project = projectOptions.find((p) => p.project_id === importProjectId)
      const pseudo: PlatformTemplate = {
        name: '',
        description: project ? `从项目「${project.name}」另存` : '从已有项目另存',
        updated_at: '',
        board_name: '',
        case_template_count: 0,
        case_categories: [],
        pending_fields: [],
        board,
        criteria,
        defaults: src.defaults && typeof src.defaults === 'object' ? src.defaults : {},
        case_templates: [],
      }
      setEditing(null)
      setPrefillFrom(pseudo)
      setName('')
      setDescription(pseudo.description)
      setBoardText(formatJson(board))
      setCriteriaText(formatJson(criteria))
      setDefaultsText(formatJson(pseudo.defaults))
      setTemplatesText('[]')
      setFormError('')
      setEditMode('wizard')
      setImportOpen(false)
      setModalOpen(true)
    } catch {
      message.error('读取项目判据失败')
    } finally {
      setImporting(false)
    }
  }

  const handleDelete = async (platformName: string) => {
    try {
      await deletePlatform(platformName)
      message.success('已删除')
      void fetchList()
    } catch {
      message.error('删除失败')
    }
  }

  return (
    <div style={{ padding: 24 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
        <div>
          <Title level={4} style={{ margin: 0 }}>
            <RobotOutlined style={{ marginRight: 8 }} />
            平台模板
          </Title>
          <Paragraph type="secondary" style={{ marginBottom: 0 }}>
            平台模板是 SWE.6 判据与用例参数的起点；新建项目时选择平台模板即可一键复用。
          </Paragraph>
        </div>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={() => void fetchList()} loading={loading}>刷新</Button>
          <Button icon={<ImportOutlined />} onClick={() => void openImport()}>从已有项目另存</Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={openNew}>新建平台模板</Button>
        </Space>
      </div>

      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        message="平台模板修改只影响之后新建的项目，不会改动已有项目的判据；平台里仍是 <★需实测> 的字段会提示待实测，不编造物理事实。"
      />

      <Card>
        <Table
          rowKey="name"
          size="small"
          loading={loading}
          dataSource={platforms}
          pagination={false}
          locale={{ emptyText: <Empty description="暂无平台模板" /> }}
          columns={[
            {
              title: '名称', dataIndex: 'name', key: 'name', width: 180,
              render: (v: string, r) => (
                <Space direction="vertical" size={0}>
                  <Text strong>{v}</Text>
                  {r.description ? <Text type="secondary" style={{ fontSize: 12 }}>{r.description}</Text> : null}
                </Space>
              ),
            },
            {
              title: '板卡', dataIndex: 'board_name', key: 'board_name', width: 140,
              render: (v: string) => (v ? <Tag color="blue">{v}</Tag> : <Text type="secondary">未定义</Text>),
            },
            {
              title: '用例模板', key: 'case_templates', width: 200,
              render: (_, r) => (
                <Space size={4} wrap>
                  <Tag color="purple">{r.case_template_count} 个</Tag>
                  {(r.case_categories || []).map((c) => <Tag key={c}>{c}</Tag>)}
                </Space>
              ),
            },
            { title: '更新时间', dataIndex: 'updated_at', key: 'updated_at', width: 170 },
            {
              title: '操作', key: 'actions', width: 180,
              render: (_, r) => (
                <Space size={2}>
                  <Button type="link" size="small" icon={<EditOutlined />} onClick={() => void openEdit(r.name)}>
                    编辑
                  </Button>
                  <Popconfirm title={`删除平台模板 ${r.name}？已有项目不受影响`} onConfirm={() => void handleDelete(r.name)}>
                    <Button type="link" size="small" danger icon={<DeleteOutlined />} />
                  </Popconfirm>
                </Space>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        title={editing ? `编辑平台模板 - ${editing.name}` : '新建平台模板'}
        open={modalOpen}
        width={editMode === 'wizard' ? 980 : 900}
        onCancel={() => setModalOpen(false)}
        footer={editMode === 'wizard' ? null : undefined}
        onOk={() => void handleSave()}
        confirmLoading={saving}
        okText="保存"
        destroyOnClose
      >
        <div style={{ marginBottom: 12 }}>
          <Segmented
            value={editMode}
            onChange={(v) => { setFormError(''); setEditMode(v as 'wizard' | 'json') }}
            options={[
              { value: 'wizard', label: '向导模式（推荐）' },
              { value: 'json', label: 'JSON 模式（高级）' },
            ]}
          />
        </div>
        {editMode === 'wizard' ? (
          <PlatformWizard
            key={editing?.name || (prefillFrom ? 'prefill' : '__new__')}
            editing={editing}
            prefillFrom={prefillFrom}
            saving={saving}
            serverError={formError}
            onCancel={() => setModalOpen(false)}
            onSave={(payload) => void handleWizardSave(payload)}
          />
        ) : (
        <Space direction="vertical" style={{ width: '100%' }} size={12}>
          {formError ? <Alert type="error" showIcon message={formError} /> : null}
          {editing?.pending_fields?.length ? (
            <Alert
              type="warning"
              showIcon
              message="仍有字段待实测"
              description={editing.pending_fields.join('、')}
            />
          ) : null}
          <Space wrap size={12} style={{ width: '100%' }}>
            <div>
              <Text strong>平台名称</Text>
              <Input
                style={{ width: 260, marginTop: 4 }}
                value={name}
                disabled={!!editing}
                onChange={(e) => setName(e.target.value)}
                placeholder="如 hirain_bowneo"
              />
            </div>
            <div style={{ flex: 1, minWidth: 260 }}>
              <Text strong>描述</Text>
              <Input
                style={{ marginTop: 4 }}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="平台说明"
              />
            </div>
          </Space>

          <Tabs
            items={[
              {
                key: 'board',
                label: 'board.yaml',
                children: <TextArea rows={10} value={boardText} onChange={(e) => setBoardText(e.target.value)} style={{ fontFamily: 'monospace' }} />,
              },
              {
                key: 'criteria',
                label: 'criteria.yaml',
                children: <TextArea rows={10} value={criteriaText} onChange={(e) => setCriteriaText(e.target.value)} style={{ fontFamily: 'monospace' }} />,
              },
              {
                key: 'templates',
                label: `用例模板 (${editing?.case_templates?.length ?? 0})`,
                children: (
                  <Space direction="vertical" style={{ width: '100%' }}>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      用例模板数组，每项形如 {'{"id":"default","category":"functional","name":"默认功能测试模板","params":{...}}'}
                    </Text>
                    <TextArea rows={10} value={templatesText} onChange={(e) => setTemplatesText(e.target.value)} style={{ fontFamily: 'monospace' }} />
                  </Space>
                ),
              },
              {
                key: 'defaults',
                label: 'defaults',
                children: <TextArea rows={10} value={defaultsText} onChange={(e) => setDefaultsText(e.target.value)} style={{ fontFamily: 'monospace' }} />,
              },
            ]}
          />
        </Space>
        )}
      </Modal>

      <Modal
        title="从已有项目另存为平台模板"
        open={importOpen}
        onCancel={() => setImportOpen(false)}
        onOk={() => void handleImportFromProject()}
        confirmLoading={importing}
        okText="读取项目判据"
        destroyOnClose
      >
        <Space direction="vertical" style={{ width: '100%' }} size={10}>
          <Text type="secondary">
            读取项目的 board / criteria（criterion_mapping、oracles、semantic_hints）作为向导预填，保存时再生成新的平台模板名称。
          </Text>
          <Select
            style={{ width: '100%' }}
            showSearch
            optionFilterProp="label"
            placeholder="选择项目"
            value={importProjectId}
            onChange={(v) => setImportProjectId(v)}
            options={projectOptions.map((p) => ({ value: p.project_id, label: p.name }))}
          />
        </Space>
      </Modal>
    </div>
  )
}
