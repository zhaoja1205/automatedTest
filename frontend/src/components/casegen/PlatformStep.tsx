/**
 * 生成测试用例 — 第二步：读取平台配置并选择硬件拓扑。
 *
 * 读取 predev_mixgroup_platform.json，解析全部 platformConfigs；
 * 用户选择其中一个配置后，展示由 deviceBlocks 推导出的 Group / Link / 模组拓扑。
 */
import { useState, useEffect } from 'react'
import { isAxiosError } from 'axios'
import {
  Alert,
  Button,
  Checkbox,
  Descriptions,
  Empty,
  Input,
  Select,
  Space,
  Table,
  Tag,
  Typography,
  message,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { parsePlatformConfig } from '../../api/casegenApi'
import { DEFAULT_PLATFORM_CONFIG_PATH } from '../../types/casegen'
import type { PlatformConfigParseResult, PlatformTopologyRow } from '../../types/casegen'

const { Text } = Typography

interface Props {
  visible: boolean
  data: PlatformConfigParseResult | null
  selectedName: string
  onData: (data: PlatformConfigParseResult) => void
  onSelect: (name: string) => void
  onPathChange?: (path: string) => void
  /** 从父组件恢复的平台配置文件路径 */
  defaultPath?: string
}

const getErrorMessage = (error: unknown, fallback: string) => {
  if (isAxiosError<{ detail?: string }>(error)) {
    return error.response?.data?.detail || error.message || fallback
  }
  if (error instanceof Error) return error.message
  return fallback
}

/**
 * 拓扑行唯一标识。
 *
 * 普通平台配置每个 link 只有一台相机（group-index + link-index 即可唯一）；
 * UDDF 的双 sensor 模组会在同一 link 下展开多行，需要再把 sensor 序号 / 型号
 * 纳入标识，避免 Table 行 key 冲突和启用状态互相影响。
 */
const cameraRowKey = (row: PlatformTopologyRow) =>
  [
    row.group_index,
    row.link_index,
    row.sensor_index ?? '',
    row.sensor_id ?? '',
    row.sensor,
  ].join('-')

const TOPOLOGY_COLUMNS = (
  onToggle: (row: PlatformTopologyRow, enabled: boolean) => void,
  onToggleAll: (enabled: boolean) => void,
  allEnabled: boolean,
  someEnabled: boolean,
): ColumnsType<PlatformTopologyRow> => [
  {
    title: (
      <Checkbox
        checked={allEnabled}
        indeterminate={!allEnabled && someEnabled}
        onChange={(e) => onToggleAll(e.target.checked)}
      >
        启用
      </Checkbox>
    ),
    key: 'enabled', width: 90, fixed: 'left',
    render: (_value, row) => (
      <Checkbox
        checked={row.enabled !== false}
        onChange={(e) => onToggle(row, e.target.checked)}
      />
    ),
  },
  { title: 'GROUP', dataIndex: 'group', key: 'group', width: 90, render: (g: string) => `Group ${g}` },
  { title: 'linkIndex', dataIndex: 'link_index', key: 'link_index', width: 90 },
  { title: '模组型号', dataIndex: 'module', key: 'module', width: 190 },
  { title: 'Sensor', dataIndex: 'sensor', key: 'sensor', width: 110 },
  { title: 'Sensor I2C', dataIndex: 'sensor_i2c', key: 'sensor_i2c', width: 110, render: (v: string) => v || '-' },
  {
    title: 'Sensor ID', dataIndex: 'sensor_id', key: 'sensor_id', width: 90,
    render: (v: number | null) => (v === null || v === undefined ? '-' : v),
  },
  { title: 'Serializer', dataIndex: 'serializer', key: 'serializer', width: 100, render: (v: string) => v || '-' },
  { title: 'Serializer I2C', dataIndex: 'serializer_i2c', key: 'serializer_i2c', width: 120, render: (v: string) => v || '-' },
  { title: 'CSI Port', dataIndex: 'csi_port', key: 'csi_port', width: 90 },
  { title: 'PHY', dataIndex: 'phy_mode', key: 'phy_mode', width: 70 },
  { title: '解串器', dataIndex: 'deserializer', key: 'deserializer', width: 170 },
  {
    title: '掩码位', dataIndex: 'mask_bit', key: 'mask_bit', width: 90,
    render: (v: string) => (v ? <Tag color="blue">{v}</Tag> : '-'),
  },
]

export default function PlatformStep({ visible, data, selectedName, onData, onSelect, onPathChange, defaultPath }: Props) {
  // Initialize from parent's restored path, fallback to default
  const [path, setPath] = useState(defaultPath || DEFAULT_PLATFORM_CONFIG_PATH)

  // Sync with parent's defaultPath when it changes (e.g. after restore)
  useEffect(() => {
    if (defaultPath !== undefined && defaultPath !== path) {
      setPath(defaultPath)
    }
  }, [defaultPath, path])
  const [loading, setLoading] = useState(false)

  const selected = data?.platform_configs.find((c) => c.name === selectedName) || null
  const totalCount = selected ? selected.topology.length : 0
  const enabledCount = selected
    ? selected.topology.filter((row) => row.enabled !== false).length
    : 0
  const allEnabled = totalCount > 0 && enabledCount === totalCount
  const someEnabled = enabledCount > 0 && !allEnabled

  /** 切换单台相机的启用状态：写回平台配置，供后续用例生成过滤 */
  const toggleCamera = (row: PlatformTopologyRow, enabled: boolean) => {
    if (!data || !selected) return
    const nextConfigs = data.platform_configs.map((config) =>
      config.name !== selected.name
        ? config
        : {
            ...config,
            topology: config.topology.map((item) =>
              cameraRowKey(item) === cameraRowKey(row)
                ? { ...item, enabled }
                : item,
            ),
          },
    )
    onData({ ...data, platform_configs: nextConfigs })
  }

  /** 全选 / 全不选：一次性切换当前平台配置下所有相机的启用状态 */
  const toggleAllCameras = (enabled: boolean) => {
    if (!data || !selected) return
    const nextConfigs = data.platform_configs.map((config) =>
      config.name !== selected.name
        ? config
        : {
            ...config,
            topology: config.topology.map((item) => ({ ...item, enabled })),
          },
    )
    onData({ ...data, platform_configs: nextConfigs })
  }

  const handleLoad = async () => {
    if (!path.trim()) {
      message.warning('请输入配置文件路径')
      return
    }
    setLoading(true)
    try {
      const res = await parsePlatformConfig(path.trim())
      const configs = res.data.platform_configs
      onData(res.data)
      const keep = configs.some((c) => c.name === selectedName)
      if (!keep && configs.length > 0) onSelect(configs[0].name)
      message.success(`已读取 ${configs.length} 个平台配置`)
    } catch (error) {
      message.error(getErrorMessage(error, '读取配置文件失败'))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div style={{ display: visible ? undefined : 'none' }}>
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="读取平台配置文件"
        description="支持 platformConfigs 格式（如 predev_mixgroup_platform.json）与 UDDF 格式（含 cameraConfigs / platformTransportSettings，如 ZJ_mixgroup_platform.json）。读取后选择一个平台配置作为本项目的硬件拓扑；每台相机可通过「启用」列勾选是否参与后续用例生成，表头复选框可一键全选 / 全不选。"
      />

      <Space.Compact style={{ width: '100%', marginBottom: 16 }}>
        <Input
          value={path}
          onChange={(e) => {
            setPath(e.target.value)
            onPathChange?.(e.target.value)
          }}
          placeholder="平台配置文件绝对路径"
          onPressEnter={() => void handleLoad()}
        />
        <Button type="primary" loading={loading} onClick={() => void handleLoad()}>
          读取配置
        </Button>
      </Space.Compact>

      {!data ? (
        <Empty description="尚未读取配置文件" style={{ padding: '32px 0' }} />
      ) : (
        <>
          <Space wrap align="center" style={{ marginBottom: 12 }}>
            <Text strong>平台配置</Text>
            <Select
              value={selectedName || undefined}
              onChange={onSelect}
              placeholder="请选择平台配置"
              style={{ minWidth: 420 }}
              showSearch
              optionFilterProp="label"
              options={data.platform_configs.map((config) => ({
                value: config.name,
                label: config.name,
              }))}
            />
            <Text type="secondary">{data.file_name}</Text>
          </Space>

          {selected ? (
            <>
              <Descriptions size="small" column={1} bordered style={{ marginBottom: 16 }}>
                <Descriptions.Item label="名称">
                  <Text code>{selected.name}</Text>
                </Descriptions.Item>
                <Descriptions.Item label="描述">{selected.description || '-'}</Descriptions.Item>
                <Descriptions.Item label="Group 掩码">
                  <Space wrap size={4}>
                    {selected.enable_masks.map((mask, index) => (
                      <Tag key={`${mask}-${index}`}>
                        Group {String.fromCharCode(65 + index)}: {mask}
                      </Tag>
                    ))}
                  </Space>
                </Descriptions.Item>
                <Descriptions.Item label="规模">
                  {selected.group_count} 个 Group / {enabledCount}（共 {selected.module_count}）个相机已启用
                </Descriptions.Item>
              </Descriptions>

              <Table
                size="small"
                rowKey={(row) => cameraRowKey(row)}
                columns={TOPOLOGY_COLUMNS(toggleCamera, toggleAllCameras, allEnabled, someEnabled)}
                dataSource={selected.topology}
                pagination={false}
                scroll={{ x: 1460 }}
              />
            </>
          ) : (
            <Empty description="请选择一个平台配置" />
          )}
        </>
      )}
    </div>
  )
}
