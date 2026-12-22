/**
 * 平台配置区块（工作区配置页「一、平台配置」）。
 *
 * 合并自原「平台模板」页：选择当前生效平台、新建/编辑（向导或 JSON）、删除、
 * 从已有项目导入、导出 JSON。平台模板 = board + criteria + defaults + case_templates。
 */
import { useCallback, useEffect, useState } from 'react'
import {
  Alert, Button, Descriptions, Empty, Input, Modal, Popconfirm, Segmented, Select,
  Space, Tabs, Tag, Typography, message,
} from 'antd'
import {
  DeleteOutlined, DownloadOutlined, EditOutlined, ImportOutlined, PlusOutlined,
  ReloadOutlined,
} from '@ant-design/icons'
import {
  deletePlatform,
  getPlatform,
  listPlatforms,
  savePlatform,
  type PlatformTemplate,
  type PlatformTemplateSummary,
} from '../api/projectApi'
import PlatformWizard, { type WizardSavePayload } from './PlatformWizard'
import { getProjectCriteria, listTestProjects, type TestProjectSummary } from '../api/testProjectApi'

const { Text } = Typography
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

export interface PlatformConfigSectionProps {
  activePlatform?: string
  onChangeActive: (name: string | undefined) => void
}

export default function PlatformConfigSection({ activePlatform, onChangeActive }: PlatformConfigSectionProps) {
  const [platforms, setPlatforms] = useState<PlatformTemplateSummary[]>([])
  const [loading, setLoading] = useState(false)
  const [detail, setDetail] = useState<PlatformTemplate | null>(null)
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
      message.error('加载平台配置失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { void fetchList() }, [fetchList])

  // 选中平台的详情（用于展示摘要：系统类型 / 通过关键字 / 产物 / 待实测字段）
  useEffect(() => {
    let cancelled = false
    if (!activePlatform) {
      setDetail(null)
      return
    }
    getPlatform(activePlatform)
      .then((res) => { if (!cancelled) setDetail(res.data) })
      .catch(() => { if (!cancelled) setDetail(null) })
    return () => { cancelled = true }
  }, [activePlatform])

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
      message.error('加载平台配置详情失败')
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
      await savePlatform(name.trim(), { description, board, criteria, defaults, case_templates: templates })
      message.success('平台配置已保存')
      setModalOpen(false)
      void fetchList()
      if (!editing) onChangeActive(name.trim())
    } catch (e) {
      const detailMsg = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setFormError(typeof detailMsg === 'string' && detailMsg ? detailMsg : '保存失败')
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
      message.success('平台配置已保存')
      setModalOpen(false)
      void fetchList()
      if (!editing) onChangeActive(payload.name)
    } catch (e) {
      const detailMsg = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setFormError(typeof detailMsg === 'string' && detailMsg ? detailMsg : '保存失败')
    } finally {
      setSaving(false)
    }
  }

  const handleDelete = async (platformName: string) => {
    try {
      await deletePlatform(platformName)
      message.success('已删除')
      if (activePlatform === platformName) onChangeActive(undefined)
      void fetchList()
    } catch {
      message.error('删除失败')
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

  const handleExport = async () => {
    if (!activePlatform) return
    try {
      const res = await getPlatform(activePlatform)
      const blob = new Blob([JSON.stringify(res.data, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `platform_${activePlatform}.json`
      a.click()
      URL.revokeObjectURL(url)
    } catch {
      message.error('导出失败')
    }
  }

  const activeSummary = platforms.find((p) => p.name === activePlatform)
  const summary = detail || activeSummary || null

  const boardName = summary?.board_name || detail?.board?.name || ''
  const boardType = (detail?.board as Record<string, any> | undefined)?.type
    || (detail?.board as Record<string, any> | undefined)?.board_type
    || ''
  const category = (detail?.criteria as Record<string, any> | undefined)?.category
    || (detail?.criteria as Record<string, any> | undefined)?.system_type
    || ''
  const passKeywords = (detail?.criteria as Record<string, any> | undefined)?.semantic_hints
    || (detail?.criteria as Record<string, any> | undefined)?.pass_keywords
    || null
  const artifactCount = detail?.case_templates?.length ?? summary?.case_template_count ?? 0

  return (
    <div>
      <Space wrap size={8} style={{ marginBottom: 12 }}>
        <Text style={{ fontSize: 13 }}>当前生效平台</Text>
        <Select
          showSearch
          allowClear
          size="small"
          style={{ width: 260 }}
          placeholder="选择平台（新建项目时默认使用）"
          loading={loading}
          value={activePlatform || undefined}
          optionFilterProp="label"
          options={platforms.map((p) => ({
            value: p.name,
            label: p.description ? `${p.name} — ${p.description}` : p.name,
          }))}
          onChange={(v) => onChangeActive(v || undefined)}
        />
        <Button size="small" icon={<ReloadOutlined />} loading={loading} onClick={() => void fetchList()}>刷新</Button>
        <Button size="small" type="primary" icon={<PlusOutlined />} onClick={openNew}>新建平台</Button>
        <Button size="small" icon={<EditOutlined />} disabled={!activePlatform} onClick={() => activePlatform && void openEdit(activePlatform)}>编辑</Button>
        <Popconfirm
          title={`删除平台 ${activePlatform || ''}？已有项目不受影响`}
          disabled={!activePlatform}
          onConfirm={() => activePlatform && void handleDelete(activePlatform)}
        >
          <Button size="small" danger icon={<DeleteOutlined />} disabled={!activePlatform}>删除</Button>
        </Popconfirm>
        <Button size="small" icon={<ImportOutlined />} onClick={() => void openImport()}>从项目导入</Button>
        <Button size="small" icon={<DownloadOutlined />} disabled={!activePlatform} onClick={() => void handleExport()}>导出</Button>
      </Space>

      {activePlatform && summary ? (
        <Descriptions size="small" column={3} bordered style={{ marginBottom: 8 }}>
          <Descriptions.Item label="板卡名">{boardName || <Text type="secondary">未定义</Text>}</Descriptions.Item>
          <Descriptions.Item label="系统类型">
            {boardType || category || <Text type="secondary">-</Text>}
          </Descriptions.Item>
          <Descriptions.Item label="用例模板">{artifactCount} 个</Descriptions.Item>
          <Descriptions.Item label="通过关键字" span={2}>
            {passKeywords
              ? (typeof passKeywords === 'string' ? passKeywords : JSON.stringify(passKeywords).slice(0, 120))
              : <Text type="secondary">按 criteria 判定</Text>}
          </Descriptions.Item>
          <Descriptions.Item label="待实测字段">
            {detail?.pending_fields?.length
              ? <Tag color="warning">{detail.pending_fields.length} 项</Tag>
              : <Text type="secondary">无</Text>}
          </Descriptions.Item>
        </Descriptions>
      ) : activePlatform ? (
        <Text type="secondary">正在加载平台摘要…</Text>
      ) : platforms.length === 0 ? (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="还没有平台配置，点击「新建平台」或「从项目导入」创建"
        />
      ) : (
        <Text type="secondary">请选择一个平台作为当前生效平台</Text>
      )}

      <Alert
        type="info"
        showIcon
        style={{ marginTop: 8 }}
        message="平台配置修改只影响之后新建的项目，不会改动已有项目的判据；仍是 &lt;★需实测&gt; 的字段会提示待实测，不编造物理事实。"
      />

      <Modal
        title={editing ? `编辑平台 - ${editing.name}` : '新建平台'}
        open={modalOpen}
        width={editMode === 'wizard' ? 980 : 900}
        onCancel={() => setModalOpen(false)}
        footer={editMode === 'wizard' ? null : undefined}
        onOk={() => void handleSave()}
        confirmLoading={saving}
        okText="保存平台"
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
              <Alert type="warning" showIcon message="仍有字段待实测" description={editing.pending_fields.join('、')} />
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
                { key: 'board', label: 'board.yaml', children: <TextArea rows={10} value={boardText} onChange={(e) => setBoardText(e.target.value)} style={{ fontFamily: 'monospace' }} /> },
                { key: 'criteria', label: 'criteria.yaml', children: <TextArea rows={10} value={criteriaText} onChange={(e) => setCriteriaText(e.target.value)} style={{ fontFamily: 'monospace' }} /> },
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
                { key: 'defaults', label: 'defaults', children: <TextArea rows={10} value={defaultsText} onChange={(e) => setDefaultsText(e.target.value)} style={{ fontFamily: 'monospace' }} /> },
              ]}
            />
          </Space>
        )}
      </Modal>

      <Modal
        title="从已有项目导入为平台配置"
        open={importOpen}
        onCancel={() => setImportOpen(false)}
        onOk={() => void handleImportFromProject()}
        confirmLoading={importing}
        okText="读取项目判据"
        destroyOnClose
      >
        <Space direction="vertical" style={{ width: '100%' }} size={10}>
          <Text type="secondary">
            读取项目的 board / criteria（criterion_mapping、oracles、semantic_hints）作为向导预填，保存时再生成新的平台名称。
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
