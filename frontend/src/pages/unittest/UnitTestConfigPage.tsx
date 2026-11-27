/**
 * 单元测试工作区配置。
 *
 * 只维护单元测试模块需要的字段（测试人员、默认测试目录、默认测试环境），
 * 保存时与完整工作区配置合并后写回后端与 localStorage，不影响软件测试配置。
 */
import { useEffect, useRef, useState } from 'react'
import {
  Alert,
  Button,
  Card,
  Col,
  Form,
  Input,
  Row,
  Space,
  Typography,
  message,
} from 'antd'
import { SaveOutlined, SettingOutlined } from '@ant-design/icons'
import { isAxiosError } from 'axios'
import { getWorkspace, setWorkspace as apiSetWorkspace } from '../../api/axios'
import { useStore } from '../../stores/useStore'
import {
  isWorkspaceConfigChanged,
  loadStoredWorkspace,
  mergeWorkspaceConfig,
  saveStoredWorkspace,
} from '../../utils/workspaceStorage'
import type { WorkspaceConfig } from '../../types'

const { Text } = Typography

export default function UnitTestConfigPage() {
  const setWorkspace = useStore(state => state.setWorkspace)
  const [form] = Form.useForm<WorkspaceConfig>()
  const [saving, setSaving] = useState(false)
  const baselineRef = useRef<WorkspaceConfig | null>(null)

  useEffect(() => {
    let cancelled = false
    ;(async () => {
      try {
        const res = await getWorkspace()
        if (cancelled) return
        const stored = loadStoredWorkspace()
        const merged = mergeWorkspaceConfig(res.data, stored)
        baselineRef.current = merged
        setWorkspace(merged)
        form.setFieldsValue(merged)
        saveStoredWorkspace(merged)
        if (stored && isWorkspaceConfigChanged(merged, res.data)) {
          try {
            await apiSetWorkspace(merged)
          } catch (err) {
            if (!cancelled) {
              message.warning(errorText(err, '同步工作区配置到后端失败'))
            }
          }
        }
      } catch (err) {
        if (!cancelled) {
          message.warning(errorText(err, '加载工作区配置失败'))
        }
      }
    })()
    return () => { cancelled = true }
  }, [form, setWorkspace])

  const handleSave = async () => {
    setSaving(true)
    try {
      await form.validateFields()
      const baseline = baselineRef.current || useStore.getState().workspace
      const fullConfig = {
        ...(baseline || {}),
        ...form.getFieldsValue(true),
      } as WorkspaceConfig
      await apiSetWorkspace(fullConfig)
      saveStoredWorkspace(fullConfig)
      setWorkspace(fullConfig)
      baselineRef.current = fullConfig
      message.success('单元测试配置已保存')
    } catch (err) {
      message.error(errorText(err, '保存单元测试配置失败'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Card
      title={<><SettingOutlined style={{ marginRight: 8 }} />单元测试配置</>}
      extra={(
        <Button
          type="primary"
          icon={<SaveOutlined />}
          loading={saving}
          onClick={() => void handleSave()}
        >
          保存配置
        </Button>
      )}
      style={{ maxWidth: 720 }}
    >
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="这些配置会作为单元测试报告的默认值"
        description="测试人员写入报告「测试人员」列；默认测试目录用于报告页与执行页的初始路径；默认测试环境在用例注释未填写「测试环境」时作为兜底值。"
      />
      <Form form={form} layout="vertical" size="small">
        <Row gutter={16}>
          <Col xs={24} md={12}>
            <Form.Item
              name="tester_name"
              label="测试人员"
              rules={[{ required: true, message: '请填写测试人员' }]}
            >
              <Input placeholder="例如 张三" />
            </Form.Item>
          </Col>
          <Col xs={24} md={12}>
            <Form.Item
              name="unit_test_environment"
              label="默认测试环境"
            >
              <Input placeholder="例如 host gtest + stubs" />
            </Form.Item>
          </Col>
        </Row>
        <Form.Item
          name="unit_test_root"
          label="单元测试默认目录"
        >
          <Input placeholder="例如 /home/user/test（单元测试用例目录根路径）" />
        </Form.Item>
        <Space direction="vertical" size={2}>
          <Text type="secondary">
            报告日期在生成报告时可临时选择，不在此处固定。
          </Text>
          <Text type="secondary">
            其他工作区配置（SSH、板端测试路径等）请在「软件测试 → 工作区配置」中维护。
          </Text>
        </Space>
      </Form>
    </Card>
  )
}

function errorText(err: unknown, fallback: string): string {
  if (isAxiosError(err)) {
    const detail = err.response?.data?.detail
    if (typeof detail === 'string' && detail) return detail
  }
  if (err instanceof Error && err.message) return err.message
  return fallback
}
