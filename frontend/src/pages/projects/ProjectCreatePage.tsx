/**
 * 新建项目页（P4/P5，方案 §6.2 / §7.3）。
 *
 * 名称、项目代号 → 选平台模板（可不选）→ 确认 scope（默认六阶段全开）
 * → 创建并进入第一个启用阶段。
 */
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Alert, Button, Card, Checkbox, Form, Input, Radio, Select, Space, Steps, Typography, message,
} from 'antd'
import { ArrowLeftOutlined, PlusOutlined } from '@ant-design/icons'
import {
  createProjectFromPlatform,
  listPlatforms,
  type PlatformTemplateSummary,
  type ProjectScope,
} from '../../api/projectApi'
import { createTestProject } from '../../api/testProjectApi'
import { STAGE_KEYS, STAGE_LABELS, type StageKey } from '../../constants/stageStatus'
import { buildScope, firstEnabledStage } from './projectHelpers'
import { useStore } from '../../stores/useStore'
import { loadStoredWorkspace } from '../../utils/workspaceStorage'

const { Text, Title, Paragraph } = Typography

export default function ProjectCreatePage() {
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [projectCode, setProjectCode] = useState('')
  const [platforms, setPlatforms] = useState<PlatformTemplateSummary[]>([])
  const [platformLoading, setPlatformLoading] = useState(false)
  const [platform, setPlatform] = useState<string>('')
  const [strict, setStrict] = useState(false)
  const [enabled, setEnabled] = useState<StageKey[]>([...STAGE_KEYS])
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    setPlatformLoading(true)
    listPlatforms()
      .then((res) => {
        const list = res.data.platforms || []
        setPlatforms(list)
        // 默认选中工作区配置里设置的「当前生效平台」
        const active = useStore.getState().workspace?.active_platform
          || loadStoredWorkspace()?.active_platform
        if (active && list.some((p) => p.name === active)) setPlatform(active)
      })
      .catch(() => setPlatforms([]))
      .finally(() => setPlatformLoading(false))
  }, [])

  const toggleStage = (stage: StageKey, checked: boolean) => {
    setEnabled((prev) => (checked ? [...new Set([...prev, stage])] : prev.filter((s) => s !== stage)))
  }

  const handleCreate = async () => {
    if (!name.trim()) {
      setError('请输入项目名称')
      return
    }
    if (enabled.length === 0) {
      setError('至少启用一个阶段')
      return
    }
    setError('')
    setCreating(true)
    try {
      const scope: ProjectScope = buildScope(enabled)
      const tracePolicy = strict ? 'strict' : 'loose'
      let projectId = ''
      if (platform) {
        const res = await createProjectFromPlatform({
          name: name.trim(),
          project_code: projectCode.trim(),
          platform,
          scope,
          trace_policy: tracePolicy,
        })
        projectId = res.data?.project_id || ''
      } else {
        const res = await createTestProject({
          name: name.trim(),
          project_code: projectCode.trim(),
          scope,
          trace_policy: tracePolicy,
        })
        projectId = res.data?.project_id || ''
      }
      if (!projectId) throw new Error('no project id')
      message.success('项目已创建')
      navigate(`/projects/${projectId}/${firstEnabledStage(scope)}`, { replace: true })
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setError(typeof detail === 'string' && detail ? detail : '创建项目失败')
    } finally {
      setCreating(false)
    }
  }

  return (
    <div style={{ padding: 24, maxWidth: 900 }}>
      <Button icon={<ArrowLeftOutlined />} onClick={() => navigate('/projects')} style={{ marginBottom: 12 }}>
        返回项目列表
      </Button>
      <Title level={4} style={{ marginTop: 0 }}>
        <PlusOutlined style={{ marginRight: 8 }} />
        新建项目
      </Title>
      <Paragraph type="secondary">
        一个项目贯穿 SWE.1 需求、SWE.2 架构、SWE.3 详细设计、SWE.4 单元测试、SWE.5 集成测试、SWE.6 软件测试全流程。
      </Paragraph>

      <Steps
        size="small"
        current={platform ? 1 : 0}
        style={{ marginBottom: 20 }}
        items={[
          { title: '基本信息' },
          { title: '平台模板与阶段范围' },
          { title: '创建并进入工作台' },
        ]}
      />

      <Card title="基本信息" style={{ marginBottom: 16 }}>
        <Form layout="vertical">
          <Form.Item label="项目名称" required>
            <Input
              placeholder="如 PREDEV 相机项目"
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={80}
            />
          </Form.Item>
          <Form.Item
            label="项目代号"
            tooltip="用于需求 / 架构 / 详设 ID 前缀，如 PREDEV → PREDEV_001-R001"
          >
            <Input
              placeholder="可选，如 PREDEV"
              value={projectCode}
              onChange={(e) => setProjectCode(e.target.value)}
              maxLength={32}
            />
          </Form.Item>
        </Form>
      </Card>

      <Card title="平台模板（SWE.6 判据起点）" style={{ marginBottom: 16 }}>
        <Space direction="vertical" style={{ width: '100%' }}>
          <Select
            allowClear
            style={{ width: '100%' }}
            placeholder="不选平台（创建空白项目，后续可在项目设置里配置判据）"
            loading={platformLoading}
            value={platform || undefined}
            onChange={(v) => setPlatform(v || '')}
            options={platforms.map((p) => ({
              value: p.name,
              label: `${p.name}${p.description ? ` — ${p.description}` : ''}（用例模板 ${p.case_template_count}）`,
            }))}
          />
          <Text type="secondary" style={{ fontSize: 12 }}>
            平台模板的 board / criteria 会复制到项目里作为初始判据；之后修改平台模板不影响已创建项目。
          </Text>
          <Space>
            <Button size="small" onClick={() => navigate('/config/workspace')}>管理平台配置</Button>
          </Space>
        </Space>
      </Card>

      <Card title="阶段范围 scope" style={{ marginBottom: 16 }}>
        <Space direction="vertical" style={{ width: '100%' }}>
          <Space size={4} wrap>
            {STAGE_KEYS.map((stage) => (
              <Checkbox
                key={stage}
                checked={enabled.includes(stage)}
                onChange={(e) => toggleStage(stage, e.target.checked)}
              >
                {STAGE_LABELS[stage]}
              </Checkbox>
            ))}
          </Space>
          <Space>
            <Button size="small" onClick={() => setEnabled([...STAGE_KEYS])}>全选</Button>
            <Button size="small" onClick={() => setEnabled([])}>清空</Button>
          </Space>
          <Radio.Group value={strict ? 'strict' : 'loose'} onChange={(e) => setStrict(e.target.value === 'strict')}>
            <Radio value="loose">宽松追溯（上游缺失仅提示，不阻断）</Radio>
            <Radio value="strict">严格追溯（上游缺失阻断下游导出）</Radio>
          </Radio.Group>
        </Space>
      </Card>

      {error ? <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} /> : null}

      <Space>
        <Button onClick={() => navigate('/projects')}>取消</Button>
        <Button type="primary" loading={creating} onClick={() => void handleCreate()}>
          创建并进入工作台
        </Button>
      </Space>
    </div>
  )
}
