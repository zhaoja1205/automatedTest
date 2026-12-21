/**
 * 文件清理快捷抽屉（UI 修复方案 P0 0-4）。
 *
 * 在任意页面（执行工作台 / 执行页工具栏）打开，不离开当前页面即可查看
 * 存储统计、立即清理与自动清理开关；详细配置跳转 /config/cleanup。
 */
import { useCallback, useEffect, useState } from 'react'
import { isAxiosError } from 'axios'
import {
  Button, Col, Divider, Drawer, Popconfirm, Row, Space, Statistic, Switch, Typography, message,
} from 'antd'
import {
  DatabaseOutlined, DeleteOutlined, FileOutlined, FolderOutlined, ReloadOutlined, SettingOutlined,
} from '@ant-design/icons'
import {
  getCleanupConfig, getCleanupStats, runCleanupNow, setCleanupConfig,
  type CleanupConfig, type CleanupStats,
} from '../api/axios'

const { Text } = Typography

function errorText(err: unknown, fallback: string): string {
  if (isAxiosError(err)) {
    const detail = err.response?.data?.detail
    if (typeof detail === 'string' && detail) return detail
    if (err.message) return err.message
  }
  return fallback
}

export default function CleanupDrawer({
  open,
  onClose,
  onOpenSettings,
}: {
  open: boolean
  onClose: () => void
  /** 「更多设置」回调；不传时默认跳转 /config/cleanup */
  onOpenSettings?: () => void
}) {
  const [stats, setStats] = useState<CleanupStats | null>(null)
  const [config, setConfig] = useState<CleanupConfig | null>(null)
  const [loading, setLoading] = useState(false)
  const [cleaning, setCleaning] = useState(false)
  const [savingSwitch, setSavingSwitch] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [statsRes, configRes] = await Promise.all([
        getCleanupStats(),
        getCleanupConfig(),
      ])
      setStats(statsRes.data)
      setConfig(configRes.data)
    } catch (err) {
      void message.warning(errorText(err, '加载清理信息失败'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (open) void load()
  }, [open, load])

  const handleCleanNow = async () => {
    setCleaning(true)
    try {
      const res = await runCleanupNow()
      void message.success(res.data.message)
      await load()
    } catch (err) {
      void message.error(errorText(err, '清理失败'))
    } finally {
      setCleaning(false)
    }
  }

  const handleToggleAuto = async (checked: boolean) => {
    if (!config) return
    setSavingSwitch(true)
    try {
      const next = { ...config, enabled: checked }
      await setCleanupConfig(next)
      setConfig(next)
      void message.success(checked ? '已开启自动清理' : '已关闭自动清理')
    } catch (err) {
      void message.error(errorText(err, '保存配置失败'))
    } finally {
      setSavingSwitch(false)
    }
  }

  const openSettings = () => {
    if (onOpenSettings) onOpenSettings()
    else {
      window.location.assign('/config/cleanup')
    }
  }

  return (
    <Drawer
      title={(
        <Space>
          <DeleteOutlined />
          <span>文件清理</span>
        </Space>
      )}
      width={520}
      open={open}
      onClose={onClose}
      extra={(
        <Button icon={<ReloadOutlined />} size="small" loading={loading} onClick={() => void load()}>
          刷新
        </Button>
      )}
    >
      <Row gutter={16} style={{ marginBottom: 12 }}>
        <Col span={8}>
          <Statistic
            title="上传文件数"
            value={stats?.total_files ?? 0}
            prefix={<FileOutlined />}
          />
        </Col>
        <Col span={8}>
          <Statistic
            title="占用空间"
            value={stats?.total_size_mb ?? 0}
            suffix="MB"
            precision={1}
            prefix={<DatabaseOutlined />}
          />
        </Col>
        <Col span={8}>
          <Statistic
            title="会话目录"
            value={stats?.session_count ?? 0}
            prefix={<FolderOutlined />}
          />
        </Col>
      </Row>

      <Divider style={{ margin: '12px 0' }} />

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <div><Text strong>自动清理</Text></div>
          <Text type="secondary" style={{ fontSize: 12 }}>
            {config?.enabled
              ? `超过 ${config.retention_days} 天的文件自动删除，每 ${config.check_interval_hours} 小时检查一次`
              : '已关闭：仅手动立即清理'}
          </Text>
        </div>
        <Switch
          checked={!!config?.enabled}
          loading={savingSwitch}
          disabled={!config}
          onChange={(checked) => void handleToggleAuto(checked)}
        />
      </div>

      <Divider style={{ margin: '12px 0' }} />

      <Space wrap>
        <Popconfirm
          title="确定立即执行清理？"
          description="将删除超过保留天数的上传文件"
          okText="确定"
          cancelText="取消"
          onConfirm={() => void handleCleanNow()}
        >
          <Button danger icon={<DeleteOutlined />} loading={cleaning}>
            立即清理
          </Button>
        </Popconfirm>
        <Button icon={<SettingOutlined />} onClick={openSettings}>
          更多设置
        </Button>
      </Space>
    </Drawer>
  )
}
