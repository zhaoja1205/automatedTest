/**
 * 生成测试用例 — 压力测试配置步骤。
 *
 * 与功能测试预设使用同一套模板机制：
 * - 可编辑用例描述 / 前置条件 / 测试步骤 / 预期结果 / 优先级，所有文本字段
 *   支持 {config} / {mask} / {sensorid} / {repeat_count} 等占位符；
 * - 掩码列表与功能测试一致：默认每台已启用相机各一个单相机掩码，可直接输入
 *   组合掩码后回车添加，每个掩码各生成一条用例；
 * - 反复起流次数通过 repeat_count 配置，可在模板中用 {repeat_count} 引用。
 */
import {
  Alert,
  Button,
  Checkbox,
  Col,
  Empty,
  Input,
  InputNumber,
  Row,
  Select,
  Space,
  Tag,
  Tooltip,
  Typography,
} from 'antd'
import {
  buildCaseTemplateContext,
  buildMaskForRows,
  defaultTemplateMasks,
  platformMaskGroupCount,
  renderCaseTemplate,
  rowsForMask,
  STRESS_TEMPLATE_PLACEHOLDERS,
  templateMasks,
} from '../../utils/casegen/functionalCases'
import {
  DEFAULT_STRESS_REPEAT_COUNT,
  DEFAULT_STRESS_TEST_OPTIONS,
  TEST_TYPE_STRESS,
} from '../../types/casegen'
import type {
  FunctionalTestSelection,
  PlatformConfig,
  SensorConfig,
  StressTestOptions,
} from '../../types/casegen'

const { Text } = Typography

interface Props {
  visible: boolean
  platform: PlatformConfig | null
  options: StressTestOptions
  onOptionsChange: (options: StressTestOptions) => void
  selection: FunctionalTestSelection
  onSelectionChange: (selection: FunctionalTestSelection) => void
  onGenerate: () => void
  /** 已添加的 sensor 配置（可为空） */
  sensors?: SensorConfig[]
}

const codeStyle: React.CSSProperties = {
  margin: '8px 0 0',
  padding: '10px 12px',
  background: '#f6f8fa',
  border: '1px solid #e5e7eb',
  borderRadius: 6,
  fontSize: 12,
  lineHeight: 1.6,
  whiteSpace: 'pre-wrap',
  wordBreak: 'break-all',
}

/** 在测试步骤末尾追加占位符 */
const appendPlaceholderText = (steps: string, placeholder: string): string => {
  const current = steps || ''
  const separator = current && !current.endsWith('\n') ? '\n' : ''
  return `${current}${separator}${placeholder}`
}

export default function StressGenStep({
  visible,
  platform,
  options,
  onOptionsChange,
  selection,
  onSelectionChange,
  onGenerate,
  sensors,
}: Props) {
  const fields: StressTestOptions = { ...DEFAULT_STRESS_TEST_OPTIONS, ...options }
  const enabledCameraEntries = (platform?.topology ?? [])
    .map((row, index) => ({ row, index }))
    .filter(({ row }) => row.enabled !== false)
  const maskGroupCount = platformMaskGroupCount(platform)
  /** 默认掩码：每台已启用相机各一个单相机掩码 */
  const defaultMasks = defaultTemplateMasks(enabledCameraEntries, maskGroupCount)
  const defaultMaskOptions = defaultMasks.map((mask) => ({
    value: mask,
    label: mask,
  }))
  const effectiveMasks = templateMasks(fields.masks, enabledCameraEntries, maskGroupCount)

  const updateFields = (patch: Partial<StressTestOptions>) => {
    onOptionsChange({ ...fields, ...patch })
  }

  const previewMask = effectiveMasks[0]
  const previewRows = previewMask
    ? rowsForMask(previewMask, enabledCameraEntries, maskGroupCount)
    : []
  const previewEntry = previewRows[0] ?? enabledCameraEntries[0]
  const previewContext =
    platform && previewEntry
      ? (() => {
          const context = buildCaseTemplateContext(
            platform,
            previewEntry.row,
            sensors,
            maskGroupCount,
            previewMask,
          )
          if (previewRows.length > 1) {
            context.group = previewRows.map(({ row }) => row.group).join('+')
            context.module = previewRows.map(({ row }) => row.module || '-').join('+')
          }
          context.repeat_count = String(fields.repeat_count)
          return context
        })()
      : null

  return (
    <div style={{ display: visible ? undefined : 'none' }}>
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="压力测试：反复起流"
        description='描述 / 前置条件 / 测试步骤 / 预期结果均可编辑并支持占位符（{config} {mask} {sensorid} {repeat_count} 等）；掩码列表与功能测试一致，默认每台已启用相机一个单相机掩码，每个掩码各生成一条用例。系统会按轮次执行显式 gc、检测帧率并退出，不会自动注入 gc。'
      />

      {!platform ? (
        <Empty description="请先在「平台配置」步骤选择平台配置" style={{ padding: '32px 0' }} />
      ) : (
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Space wrap align="center">
            <Checkbox
              checked={selection.stress}
              onChange={(event) =>
                onSelectionChange({ ...selection, stress: event.target.checked })
              }
            >
              {TEST_TYPE_STRESS}
            </Checkbox>
            <Tag color="volcano">反复起流</Tag>
            <Text type="secondary">
              {!selection.stress
                ? '未启用压力测试，不会生成压力测试用例'
                : effectiveMasks.length === 0
                  ? '请至少配置一个掩码'
                  : `将生成 ${effectiveMasks.length} 条用例`}
            </Text>
            <Button
              size="small"
              onClick={() =>
                onOptionsChange({
                  ...DEFAULT_STRESS_TEST_OPTIONS,
                  masks: undefined,
                })
              }
            >
              恢复默认模板
            </Button>
          </Space>

          {selection.stress && (
            <>
              <Row gutter={12}>
                <Col xs={12} md={6}>
                  <Text type="secondary">优先级</Text>
                  <Input
                    value={fields.priority}
                    onChange={(e) => updateFields({ priority: e.target.value })}
                    placeholder="P1"
                  />
                </Col>
                <Col xs={12} md={6}>
                  <Text type="secondary">反复起流次数</Text>
                  <InputNumber
                    min={1}
                    max={10000}
                    precision={0}
                    style={{ width: '100%' }}
                    value={fields.repeat_count}
                    onChange={(value) =>
                      updateFields({
                        repeat_count: Math.max(
                          1,
                          Math.floor(Number(value ?? DEFAULT_STRESS_REPEAT_COUNT)),
                        ),
                      })
                    }
                  />
                </Col>
              </Row>

              <div>
                <Text type="secondary">生成用例的掩码（-m，默认每台已启用相机一个单相机掩码，可直接输入掩码后回车添加）</Text>
                <Select
                  mode="tags"
                  allowClear
                  style={{ width: '100%', marginTop: 4 }}
                  placeholder="选择默认单相机掩码，或直接输入掩码（如 0x0011 0 0 0）后回车"
                  value={effectiveMasks}
                  onChange={(value: string[]) => {
                    const cleaned = Array.from(
                      new Set(value.map((item) => item.trim()).filter(Boolean)),
                    )
                    const sameAsDefault =
                      cleaned.length === defaultMasks.length &&
                      cleaned.every((mask, i) => mask === defaultMasks[i])
                    updateFields({ masks: sameAsDefault ? undefined : cleaned })
                  }}
                  options={defaultMaskOptions}
                  optionFilterProp="label"
                  notFoundContent="平台拓扑中没有已启用的相机"
                />
                <div style={{ marginTop: 6 }}>
                  <Space wrap size={[6, 6]}>
                    <Button
                      size="small"
                      disabled={effectiveMasks.length === 0}
                      onClick={() => updateFields({ masks: [] })}
                    >
                      全删
                    </Button>
                    <Button
                      size="small"
                      disabled={defaultMasks.length === 0}
                      onClick={() => {
                        const nextMasks = [...effectiveMasks]
                        defaultMasks.forEach((mask) => {
                          if (!nextMasks.includes(mask)) nextMasks.push(mask)
                        })
                        const sameAsDefault =
                          nextMasks.length === defaultMasks.length &&
                          nextMasks.every((mask, i) => mask === defaultMasks[i])
                        updateFields({ masks: sameAsDefault ? undefined : nextMasks })
                      }}
                    >
                      单独相机各一条
                    </Button>
                    <Button
                      size="small"
                      disabled={defaultMasks.length === 0}
                      onClick={() => {
                        const allMask = buildMaskForRows(
                          enabledCameraEntries.map(({ row }) => row),
                          maskGroupCount,
                        )
                        if (!effectiveMasks.includes(allMask)) {
                          const nextMasks = [...effectiveMasks, allMask]
                          const sameAsDefault =
                            nextMasks.length === defaultMasks.length &&
                            nextMasks.every((mask, i) => mask === defaultMasks[i])
                          updateFields({ masks: sameAsDefault ? undefined : nextMasks })
                        }
                      }}
                    >
                      全体相机
                    </Button>
                  </Space>
                  {effectiveMasks.length === 0 && (
                    <div style={{ marginTop: 4 }}>
                      <Text type="danger" style={{ fontSize: 12 }}>
                        未配置任何掩码，压力测试不会生成用例
                      </Text>
                    </div>
                  )}
                </div>
              </div>

              <div>
                <Text type="secondary">用例描述</Text>
                <Input.TextArea
                  autoSize={{ minRows: 2, maxRows: 4 }}
                  value={fields.description}
                  onChange={(e) => updateFields({ description: e.target.value })}
                />
              </div>

              <div>
                <Text type="secondary">前置条件</Text>
                <Input.TextArea
                  autoSize={{ minRows: 2, maxRows: 4 }}
                  value={fields.prerequisites}
                  onChange={(e) => updateFields({ prerequisites: e.target.value })}
                />
              </div>

              <div>
                <Text type="secondary">测试步骤（支持占位符）</Text>
                <Input.TextArea
                  autoSize={{ minRows: 4, maxRows: 12 }}
                  value={fields.steps}
                  onChange={(e) => updateFields({ steps: e.target.value })}
                  style={{ fontFamily: 'monospace' }}
                />
                <div style={{ marginTop: 6 }}>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    点击占位符追加到测试步骤末尾：
                  </Text>
                  <div style={{ marginTop: 4 }}>
                    <Space wrap size={[4, 4]}>
                      {STRESS_TEMPLATE_PLACEHOLDERS.map((item) => (
                        <Tooltip key={item.key} title={item.label}>
                          <Tag
                            color="geekblue"
                            style={{ cursor: 'pointer', marginInlineEnd: 0, fontSize: 12 }}
                            onClick={() =>
                              updateFields({
                                steps: appendPlaceholderText(fields.steps, `{${item.key}}`),
                              })
                            }
                          >
                            {`{${item.key}}`}
                          </Tag>
                        </Tooltip>
                      ))}
                    </Space>
                  </div>
                </div>
              </div>

              <div>
                <Text type="secondary">预期结果</Text>
                <Input.TextArea
                  autoSize={{ minRows: 3, maxRows: 8 }}
                  value={fields.expected}
                  onChange={(e) => updateFields({ expected: e.target.value })}
                />
              </div>

              {previewContext && previewEntry && (
                <div>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    测试步骤预览（{previewMask ? `掩码 ${previewMask} · ` : ''}
                    {previewEntry.row.group}: {previewEntry.row.link_index}: {previewEntry.row.module}）
                  </Text>
                  <pre style={codeStyle}>
                    {renderCaseTemplate(fields.steps, previewContext)}
                  </pre>
                </div>
              )}
            </>
          )}

          <div style={{ textAlign: 'right' }}>
            <Button
              type="primary"
              disabled={!selection.stress || effectiveMasks.length === 0}
              onClick={onGenerate}
            >
              生成用例
            </Button>
          </div>
        </Space>
      )}
    </div>
  )
}
