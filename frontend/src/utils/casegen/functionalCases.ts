/**
 * 功能测试与压力测试用例生成。
 *
 * 功能测试实现五类：
 * - raw图：只输出 RAW（-R），起流后输入 gc 触发出帧，验证能否正常出图
 * - YUV 图：启用 ISP0、关闭 ISP1/2 输出 YUV，
 *   起流后输入 gc 触发出帧，验证出图
 * - ro 测试：起流后输入 gc 触发出帧，再输入 ro 读取 readout 信息
 * - 内参读取：通过 -e 参数读取模组内参（寄存器内容），并校验 CRC
 * - dl el 热插拔：起流后输入 gc 触发出帧，再输入 dl 关闭链路、输入 el 恢复
 *   链路，验证帧率降为 0 后恢复
 * - 起流测试：在板端终端 sudo 执行起流命令，验证可正常起流且帧率稳定
 *
 * 压力测试单独成组：与功能测试预设共用模板编辑与掩码列表机制，
 * 支持 {repeat_count} 占位符表示反复起流次数。
 * 后续新增类型时按同样结构扩展。
 */
import type {
  CustomCaseTemplate,
  FunctionalTestOptions,
  FunctionalTestSelection,
  GeneratedCase,
  PlatformConfig,
  PlatformTopologyRow,
  PresetCaseEdit,
  PresetCaseEdits,
  PresetCaseKey,
  SensorConfig,
  StabilityTestOptions,
  StressTestOptions,
} from '../../types/casegen'
import {
  DEFAULT_STABILITY_DURATION,
  DEFAULT_STRESS_REPEAT_COUNT,
  DEFAULT_STABILITY_TEST_OPTIONS,
  DEFAULT_STRESS_TEST_OPTIONS,
  PRESET_CASE_KEYS,
  TEST_TYPE_CUSTOM,
  TEST_TYPE_DL_EL,
  TEST_TYPE_INTRINSIC,
  TEST_TYPE_LIGHTING,
  TEST_TYPE_RO,
  TEST_TYPE_STABILITY,
  TEST_TYPE_STREAM,
  TEST_TYPE_STRESS,
  TEST_TYPE_YUV,
} from '../../types/casegen'
import { findSensorConfig } from './sensors'

const INTRINSIC_EXPECTED =
  '1、执行命令无报错\n2、日志中打印出eeprom芯片内容'

/** 从 sensor 配置中取期望帧率（取第一个配置了 fps 的 virtual channel） */
function sensorFps(sensor?: SensorConfig): number | null {
  const channel = sensor?.virtual_channels.find((vc) => vc.fps !== null && vc.fps > 0)
  return channel?.fps ?? null
}

/** 从 sensor 配置中取分辨率（取第一个配置了宽高的 virtual channel） */
function sensorResolutionSize(
  sensor?: SensorConfig,
): { width: number; height: number } | null {
  const channel = sensor?.virtual_channels.find(
    (vc) => vc.width !== null && vc.height !== null,
  )
  return channel ? { width: channel.width!, height: channel.height! } : null
}

/**
 * 组装前置条件：保持简短，只说明模组连接与板端上电状态。
 */
export function buildPrerequisites(row: PlatformTopologyRow): string {
  const moduleText = row.module ? `模组 ${row.module} 已正确连接` : '模组已正确连接'
  return `1、${moduleText}\n2、板端已上电，驱动已加载`
}

/** 返回平台配置中已启用的相机拓扑行；未勾选「启用」的相机不参与用例生成 */
export function enabledTopology(
  platform?: PlatformConfig | null,
): PlatformTopologyRow[] {
  return (platform?.topology ?? []).filter((row) => row.enabled !== false)
}

/**
 * 平台配置对应的 -m 掩码组数。
 *
 * 掩码组数与平台配置中的 ``enableMasks`` 一一对应：只有一组时（如
 * ``"enableMasks": ["0x1111"]``），命令只需一个掩码值（如 ``"0x0001"``），
 * 不能补成 ``"0x0001 0 0 0"``。
 */
export function platformMaskGroupCount(platform?: PlatformConfig | null): number {
  const maskCount = (platform?.enable_masks ?? []).filter(Boolean).length
  const groupCount = platform?.group_count ?? 0
  const count = maskCount || groupCount || 4
  return Math.max(1, Math.min(4, count))
}

/**
 * 把多台相机合并成同一个 -m 掩码。
 *
 * 同一个 Group 下的不同 linkIndex 会按位合并，例如 Group A 的 link0 + link1
 * → "0x0011"（单组平台）或 "0x0011 0 0 0"（四组平台）；不同 Group 则分别占用
 * 各自的掩码位。掩码组数由 ``groupCount`` 指定，与平台配置的 enableMasks 数量一致。
 */
export function buildMaskForRows(
  rows: PlatformTopologyRow[],
  groupCount = 4,
): string {
  const count = Math.max(1, Math.min(4, Math.floor(groupCount) || 1))
  const masks = new Array<number>(count).fill(0)
  rows.forEach((row) => {
    if (
      row.group_index >= 0 &&
      row.group_index < masks.length &&
      row.link_index >= 0 &&
      row.link_index <= 3
    ) {
      masks[row.group_index] |= 1 << (row.link_index * 4)
    }
  })
  return masks
    .map((value) => (value === 0 ? '0' : `0x${value.toString(16).padStart(4, '0')}`))
    .join(' ')
}

/**
 * 按 Group / linkIndex 构造 -m 掩码。
 *
 * 单组平台 Group A + link 0 → "0x0001"；四组平台 Group C + link 2 →
 * "0 0 0x0100 0"。
 */
export function buildMask(row: PlatformTopologyRow, groupCount = 4): string {
  return buildMaskForRows([row], groupCount)
}

/** 拓扑行 key：用于在压力测试配置中稳定引用平台拓扑中的某台相机 */
export function topologyRowKey(row: PlatformTopologyRow, index: number): string {
  return `${row.group_index}-${row.link_index}-${index}`
}

/** 公共参数默认值：不再提供界面配置，直接写在命令模板中，可在标签页内编辑 */
export const DEFAULT_IMAGE_PATH = './picture/'
export const DEFAULT_NITO_PATH = './nito/'
export const DEFAULT_SKIP_FRAMES = 10
export const DEFAULT_WRITE_FRAMES = 1

/** 公共尾部参数：跳帧数、写帧数与关闭认证 */
function tailArgs(): string {
  return `--skipFrames ${DEFAULT_SKIP_FRAMES} --writeFrames ${DEFAULT_WRITE_FRAMES} -Z`
}

/** 构造单条 raw图 用例的 nvsipl_camera 命令（-R 输出 RAW，禁用 ISP0/1/2） */
export function buildLightingCommand(
  platformName: string,
  row: PlatformTopologyRow,
  groupCount = 4,
): string {
  return (
    `./nvsipl_camera -c ${platformName} -m "${buildMask(row, groupCount)}" ` +
    `-R -0 -1 -2 -s -f ${DEFAULT_IMAGE_PATH} ${tailArgs()}`
  )
}

/** 构造单条 YUV 出图用例的 nvsipl_camera 命令（默认启用 ISP0，关闭 ISP1/2，并指定 NITO） */
export function buildYuvCommand(
  platformName: string,
  row: PlatformTopologyRow,
  groupCount = 4,
): string {
  return (
    `./nvsipl_camera -c ${platformName} -m "${buildMask(row, groupCount)}" ` +
    `-1 -2 -s --nito ${DEFAULT_NITO_PATH} ` +
    `-f ${DEFAULT_IMAGE_PATH} ${tailArgs()}`
  )
}

/** 构造 ro 用例的 nvsipl_camera 命令（-R 输出 RAW，启用 ISP0 并指定 NITO） */
export function buildReadoutCommand(
  platformName: string,
  row: PlatformTopologyRow,
  groupCount = 4,
): string {
  return (
    `./nvsipl_camera -c ${platformName} -m "${buildMask(row, groupCount)}" ` +
    `-R -1 -2 -s -Z --nito ${DEFAULT_NITO_PATH}`
  )
}

/**
 * 构造内参读取用例的 nvsipl_camera 命令。
 *
 * -e 使能模组内参（EEPROM）读取，读取结果与 CRC 校验结果打印到日志；
 * -r 4 表示运行 4 秒后自动退出，避免进程阻塞等待手动 q。
 * 无需落盘、无需 NITO，因此不带 -f / --nito / --skipFrames / --writeFrames。
 */
export function buildIntrinsicCommand(
  platformName: string,
  row: PlatformTopologyRow,
  groupCount = 4,
): string {
  return `./nvsipl_camera -c ${platformName} -m "${buildMask(row, groupCount)}" -R -0 -1 -2 -e -r 4`
}

/** 内置预设的默认模板（包含测试类型，不可整体替换） */
export interface PresetCaseDefault extends PresetCaseEdit {
  test_type: string
}

/**
 * 内置预设的命令模板。
 *
 * 直接写出完整命令，只使用 {config} / {mask} / {sensorid} 等基础占位符，
 * 与自定义用例的写法保持一致；不再使用 {xxx_command} 这类整条命令占位符，
 * 用户编辑步骤时能看到并调整命令里每一项参数。
 * 输出目录 / NITO 目录 / 跳帧数 / 写帧数使用默认值直接写在命令中，不再提供公共参数配置。
 */
const PRESET_COMMAND_TEMPLATES = {
  lighting: `./nvsipl_camera -c {config} -m "{mask}" -R -0 -1 -2 -s -f ${DEFAULT_IMAGE_PATH} --skipFrames ${DEFAULT_SKIP_FRAMES} --writeFrames ${DEFAULT_WRITE_FRAMES}`,
  yuv: `./nvsipl_camera -c {config} -m "{mask}" -1 -2 -s --nito ${DEFAULT_NITO_PATH} -f ${DEFAULT_IMAGE_PATH} --skipFrames ${DEFAULT_SKIP_FRAMES} --writeFrames ${DEFAULT_WRITE_FRAMES}`,
  readout: `./nvsipl_camera -c {config} -m "{mask}" -R -1 -2 -s  --nito ${DEFAULT_NITO_PATH}`,
  intrinsic: './nvsipl_camera -c {config} -m "{mask}" -R -0 -1 -2 -e -r 4',
  dl_el: './nvsipl_camera -c {config} -m "{mask}" -R -0 -1 -2 -s ',
  stream: './nvsipl_camera -c {config} -m "{mask}" -R -0 -1 -2 -s',
} as const

/**
 * 旧版本模板使用整条命令占位符（如 {lighting_command}）。
 *
 * 草稿 / 自动保存中可能残留这些写法，恢复时替换为基础占位符命令模板，
 * 保证界面和生成结果里不再出现 {xxx_command}。
 */
const LEGACY_COMMAND_PLACEHOLDERS: Record<string, string> = {
  '{lighting_command}': PRESET_COMMAND_TEMPLATES.lighting,
  '{yuv_command}': PRESET_COMMAND_TEMPLATES.yuv,
  '{readout_command}': PRESET_COMMAND_TEMPLATES.readout,
  '{intrinsic_command}': PRESET_COMMAND_TEMPLATES.intrinsic,
}

/**
 * 把文本中残留的整条命令占位符升级为基础占位符写法。
 */
export function upgradeLegacyCommandPlaceholders(text: string): string {
  let result = text || ''
  Object.entries(LEGACY_COMMAND_PLACEHOLDERS).forEach(([placeholder, template]) => {
    result = result.split(placeholder).join(template)
  })
  return result
}

/**
 * 兼容旧草稿：升级预设编辑内容中残留的整条命令占位符。
 *
 * 保留用户在描述 / 步骤 / 预期等字段上的其他编辑，仅替换占位符本身。
 */
export function upgradeLegacyPresetCaseEdits(
  edits?: PresetCaseEdits,
): PresetCaseEdits {
  const result: PresetCaseEdits = {}
  if (!edits) return result
  ;(Object.keys(edits) as PresetCaseKey[]).forEach((key) => {
    const edit = edits[key]
    if (!edit) return
    result[key] = {
      ...edit,
      description: upgradeLegacyCommandPlaceholders(edit.description),
      prerequisites: upgradeLegacyCommandPlaceholders(edit.prerequisites),
      steps: upgradeLegacyCommandPlaceholders(edit.steps),
      expected: upgradeLegacyCommandPlaceholders(edit.expected),
    }
  })
  return result
}

/**
 * 内置测试的默认用例模板。
 *
 * 默认模板与自定义用例使用同一套基础占位符，命令直接写在步骤里，
 * 用户可在功能测试标签页中直接编辑这些字段；未编辑时生成结果与旧版保持一致。
 */
export const PRESET_CASE_DEFAULTS: Record<PresetCaseKey, PresetCaseDefault> = {
  lighting: {
    test_type: TEST_TYPE_LIGHTING,
    description: '验证 {mask} 的 raw 图生成情况',
    prerequisites: '1、模组已正确连接\n2、板端已上电，驱动已加载',
    steps: [
      `1、输入命令：${PRESET_COMMAND_TEMPLATES.lighting}`,
      '①、-m 指定模组位置',
      '②、-c 指定平台配置',
      '③、-f 指定输出目录',
      '④、--skipFrames 跳过帧数',
      '⑤、--writeFrames 写帧数',
    ].join('\n'),
    expected:
      '1、执行命令无报错，可生成.raw文件\n2、raw可正常查看，无异常',
    priority: 'P1',
  },
  yuv: {
    test_type: TEST_TYPE_YUV,
    description:
      '验证 {mask} 的 YUV 出图情况',
    prerequisites: '1、模组已正确连接\n2、板端已上电，驱动已加载',
    steps: [
      `1、输入命令：${PRESET_COMMAND_TEMPLATES.yuv}`,
      '①、-m 指定模组位置',
      '②、-c 指定平台配置',
      '③、--nito 指定NITO目录',
      '④、-f 指定输出目录',
    ].join('\n'),
    expected:
      '1、执行命令无报错，可生成.yuv文件\n2、yuv图可正常查看，无异常',
    priority: 'P1',
  },
  ro: {
    test_type: TEST_TYPE_RO,
    description: '验证 {mask} 的 ro 读取情况',
    prerequisites: '1、模组已正确连接\n2、板端已上电，驱动已加载',
    steps: [
      `1、输入命令：${PRESET_COMMAND_TEMPLATES.readout}`,
      '①、-m 指定模组位置',
      '②、-c 指定平台配置',
      '③、--nito 指定NITO目录',
      '2、输入gc {sensorid}',
      '3、输入 ro',
    ].join('\n'),
    expected:
      '1、执行命令无报错，输入gc后帧率正常\n2、ro可正常读取readout信息，无异常',
    priority: 'P1',
  },
  intrinsic: {
    test_type: TEST_TYPE_INTRINSIC,
    description: '验证 group{group} linkindex{link_index}: {module} 的内参读取情况',
    prerequisites: '1、模组已正确连接\n2、板端已上电，驱动已加载',
    steps: [
      `1、输入命令：${PRESET_COMMAND_TEMPLATES.intrinsic}`,
      '①、-m 指定模组位置',
      '②、-c 指定平台配置',
      '③、-e 读取EEPROM内参',
      '④、-r 4 运行4秒后自动退出',
    ].join('\n'),
    expected: INTRINSIC_EXPECTED,
    priority: 'P1',
  },
  dl_el: {
    test_type: TEST_TYPE_DL_EL,
    description:
      '验证 group{group} linkindex{link_index}: {module} 的dl el 测试情况',
    prerequisites: '1、模组 {module} 已正确连接\n2、板端已上电，驱动已加载',
    steps: [
      `1、输入命令：${PRESET_COMMAND_TEMPLATES.dl_el}`,
      '2、输入dl {sensorid} 等待4秒',
      '3、输入el {sensorid} 等待4秒',
      '4、输入q退出'
    ].join('\n'),
    expected: '1、执行命令无报错\n2、输入dl后帧率降为0,输入el后帧率恢复{fps}FPS',
    priority: 'P1',
  },
  stream: {
    test_type: TEST_TYPE_STREAM,
    description: '验证 group{group} linkindex{link_index}: {module} 的起流情况',
    prerequisites: '1、模组已正确连接\n2、板端已上电，驱动已加载',
    steps: [
      `1、输入命令：${PRESET_COMMAND_TEMPLATES.stream}`,
      '①、-m 指定模组位置',
      '②、-c 指定平台配置',
      '2、正常起流后等待5s',
      '3、输入q退出'
    ].join('\n'),
    expected: '1、执行命令无报错，可正常起流\n2、可以看到帧率稳定在{fps}FPS',
    priority: 'P1',
  },
}

/** 取内置预设的有效模板：用户编辑过则使用编辑内容，否则使用默认模板 */
export function resolvePresetCaseTemplate(
  key: PresetCaseKey,
  edits?: PresetCaseEdits,
): PresetCaseDefault {
  const base = PRESET_CASE_DEFAULTS[key]
  const edit = edits?.[key]
  return edit ? { ...base, ...edit } : base
}

/** 取内置预设的可编辑字段（用于界面展示默认值） */
export function presetCaseEditOf(key: PresetCaseKey): PresetCaseEdit {
  const { test_type: _testType, ...editable } = PRESET_CASE_DEFAULTS[key]
  return editable
}

type EnabledRowEntry = { row: PlatformTopologyRow; index: number }

/**
 * 默认的单相机掩码列表：每台已启用相机各一个 -m 掩码。
 */
export function defaultTemplateMasks(
  enabledRows: EnabledRowEntry[],
  groupCount = 4,
): string[] {
  return enabledRows.map(({ row }) => buildMask(row, groupCount))
}

/**
 * 取某条用例模板实际生效的掩码列表。
 *
 * masks 未填写时默认返回每台已启用相机各一个单相机掩码；填写后按用户配置的
 * 掩码列表（可包含组合多台相机的掩码），空数组表示不生成用例。
 */
export function templateMasks(
  masks: string[] | undefined,
  enabledRows: EnabledRowEntry[],
  groupCount = 4,
): string[] {
  if (masks === undefined) return defaultTemplateMasks(enabledRows, groupCount)
  return masks.map((mask) => (mask || '').trim()).filter(Boolean)
}

/** 把 -m 掩码解析成各 Group 的位掩码（与 buildMaskForRows 的输出格式对应） */
function parseMaskGroups(mask: string, groupCount = 4): number[] | null {
  const tokens = (mask || '').trim().split(/\s+/).filter(Boolean)
  if (tokens.length === 0) return null
  const count = Math.max(1, Math.min(4, Math.floor(groupCount) || 1))
  const groups = new Array<number>(count).fill(0)
  tokens.slice(0, count).forEach((token, i) => {
    const value = Number(token)
    if (Number.isFinite(value)) groups[i] = value >>> 0
  })
  return groups
}

/** 掩码是否选中了该相机（按 Group 下标与 linkIndex 对应的掩码位判断） */
export function maskMatchesRow(
  mask: string,
  row: PlatformTopologyRow,
  groupCount = 4,
): boolean {
  const groups = parseMaskGroups(mask, groupCount)
  if (!groups) return false
  if (row.group_index < 0 || row.group_index >= groups.length) return false
  if (row.link_index < 0 || row.link_index > 3) return false
  return (groups[row.group_index] & (1 << (row.link_index * 4))) !== 0
}

/** 取掩码匹配到的已启用相机（组合掩码会返回多台相机） */
export function rowsForMask(
  mask: string,
  enabledRows: EnabledRowEntry[],
  groupCount = 4,
): EnabledRowEntry[] {
  return enabledRows.filter(({ row }) => maskMatchesRow(mask, row, groupCount))
}

interface GenerateOptions {
  platform: PlatformConfig
  selection: FunctionalTestSelection
  options: FunctionalTestOptions
  sensors?: SensorConfig[]
}

/**
 * 功能测试标签页顺序（预设 key 与自定义用例 id 的混合列表）。
 *
 * 与界面标签顺序保持一致：先按 tab_order 中已记录的顺序，未记录的预设在前、
 * 自定义用例在后；已关闭的预设不参与生成。
 */
export function orderedFunctionalTabs(options: FunctionalTestOptions): string[] {
  const closed = new Set(options.closed_presets ?? [])
  const visiblePresetKeys = PRESET_CASE_KEYS.filter((key) => !closed.has(key))
  const customTemplates = options.custom_cases ?? []
  const validKeys = new Set<string>([
    ...visiblePresetKeys,
    ...customTemplates.map((template) => template.id),
  ])
  const ordered: string[] = []
  const seen = new Set<string>()
  ;(options.tab_order ?? []).forEach((key) => {
    if (seen.has(key) || !validKeys.has(key)) return
    seen.add(key)
    ordered.push(key)
  })
  visiblePresetKeys.forEach((key) => {
    if (seen.has(key)) return
    seen.add(key)
    ordered.push(key)
  })
  customTemplates.forEach((template) => {
    if (seen.has(template.id)) return
    seen.add(template.id)
    ordered.push(template.id)
  })
  return ordered
}

/** 为平台配置中的每个相机 / 每个掩码生成内置功能测试用例（单个预设模板） */
function buildPresetCasesFor(
  key: PresetCaseKey,
  platform: PlatformConfig,
  options: FunctionalTestOptions,
  enabledRows: EnabledRowEntry[],
  groupCount: number,
  sensors?: SensorConfig[],
): GeneratedCase[] {
  const cases: GeneratedCase[] = []
  const template = resolvePresetCaseTemplate(key, options.preset_cases)
  const masks = templateMasks(template.masks, enabledRows, groupCount)

  const pushCase = (mask: string, maskIndex: number) => {
    const matched = rowsForMask(mask, enabledRows, groupCount)
    // 掩码未匹配到已启用相机时（用户手动配置的掩码），用第一台已启用相机替换其他占位符
    const rows = matched.length > 0 ? matched : enabledRows.slice(0, 1)
    const first = rows[0]
    if (!first) return
    const combined = rows.length > 1
    const context = buildCaseTemplateContext(platform, first.row, sensors, groupCount, mask)
    if (combined) {
      context.group = rows.map(({ row }) => row.group).join('+')
      context.module = rows.map(({ row }) => row.module || '-').join('+')
    }
    cases.push({
      key: `${key}-${maskIndex}-${first.row.group_index}-${first.row.link_index}-${first.index}`,
      group: rows.map(({ row }) => row.group).join('+'),
      link_index: first.row.link_index,
      module: rows.map(({ row }) => row.module || '-').join('+'),
      sensor_id: combined ? null : first.row.sensor_id,
      test_type: template.test_type,
      description: renderCaseTemplate(template.description, context),
      prerequisites: renderCaseTemplate(template.prerequisites, context),
      steps: renderCaseTemplate(template.steps, context),
      expected: renderCaseTemplate(template.expected, context),
      priority: (template.priority || '').trim() || 'P1',
    })
  }

  masks.forEach((mask, maskIndex) => pushCase(mask, maskIndex))
  return cases
}

/** 根据单条自定义模板，按掩码生成用例 */
function buildCustomCasesFor(
  template: CustomCaseTemplate,
  templateIndex: number,
  platform: PlatformConfig,
  enabledRows: EnabledRowEntry[],
  groupCount: number,
  sensors?: SensorConfig[],
): GeneratedCase[] {
  const cases: GeneratedCase[] = []
  const masks = templateMasks(template.masks, enabledRows, groupCount)

  const pushCase = (mask: string, maskIndex: number) => {
    const matched = rowsForMask(mask, enabledRows, groupCount)
    const rows = matched.length > 0 ? matched : enabledRows.slice(0, 1)
    const first = rows[0]
    if (!first) return
    const combined = rows.length > 1
    const context = buildCaseTemplateContext(platform, first.row, sensors, groupCount, mask)
    if (combined) {
      context.group = rows.map(({ row }) => row.group).join('+')
      context.module = rows.map(({ row }) => row.module || '-').join('+')
    }
    const testType = (template.test_type || '').trim() || TEST_TYPE_CUSTOM
    cases.push({
      key: `custom-${templateIndex}-${maskIndex}-${first.row.group_index}-${first.row.link_index}-${first.index}`,
      group: rows.map(({ row }) => row.group).join('+'),
      link_index: first.row.link_index,
      module: rows.map(({ row }) => row.module || '-').join('+'),
      sensor_id: combined ? null : first.row.sensor_id,
      test_type: testType,
      description: renderCaseTemplate(template.description, context),
      prerequisites: renderCaseTemplate(template.prerequisites, context),
      steps: renderCaseTemplate(template.steps, context),
      expected: renderCaseTemplate(template.expected, context),
      priority: (template.priority || '').trim() || 'P1',
    })
  }

  masks.forEach((mask, maskIndex) => pushCase(mask, maskIndex))
  return cases
}

/** 为平台配置中的每个相机，按所选测试类型各生成一条用例 */
export function generateFunctionalCases({
  platform,
  selection,
  options,
  sensors,
}: GenerateOptions): GeneratedCase[] {
  const groupCount = platformMaskGroupCount(platform)
  const enabledRows: EnabledRowEntry[] = []
  platform.topology.forEach((row, index) => {
    // 未启用的相机不生成任何功能测试用例（保留原始下标，避免影响用例 key）
    if (row.enabled !== false) enabledRows.push({ row, index })
  })

  const closedPresets = options.closed_presets ?? []
  // 自定义用例沿用「有效模板列表」中的下标生成用例 key
  const usableCustomTemplates = (options.custom_cases ?? []).filter(
    (template) => template.enabled !== false && isCustomCaseTemplateUsable(template),
  )

  const cases: GeneratedCase[] = []
  // 按界面标签顺序依次生成：预设与自定义用例交错时也保持标签顺序
  orderedFunctionalTabs(options).forEach((key) => {
    if ((PRESET_CASE_KEYS as readonly string[]).includes(key)) {
      const presetKey = key as PresetCaseKey
      if (!selection[presetKey] || closedPresets.includes(presetKey)) return
      cases.push(
        ...buildPresetCasesFor(
          presetKey,
          platform,
          options,
          enabledRows,
          groupCount,
          sensors,
        ),
      )
      return
    }
    const templateIndex = usableCustomTemplates.findIndex(
      (template) => template.id === key,
    )
    if (templateIndex < 0) return
    cases.push(
      ...buildCustomCasesFor(
        usableCustomTemplates[templateIndex],
        templateIndex,
        platform,
        enabledRows,
        groupCount,
        sensors,
      ),
    )
  })
  return cases
}

// ============================================================================
// 自定义测试用例：模板占位符替换
// ============================================================================

/**
 * 模板（内置预设与自定义用例）支持的占位符。
 *
 * 模板中写 ``{config}``、``{mask}``、``{sensorid}`` 等基础占位符，命令直接写在
 * 步骤里；不提供 {xxx_command} 这类整条命令占位符。生成时按当前相机的实际
 * 取值替换，占位符不区分大小写，未识别的占位符会原样保留。
 */
export const CASE_TEMPLATE_PLACEHOLDERS: Array<{ key: string; label: string }> = [
  { key: 'config', label: '平台配置名（-c 参数）' },
  { key: 'mask', label: '当前相机的 -m 掩码' },
  { key: 'sensorid', label: 'Sensor ID（gc 使用的编号）' },
  { key: 'group', label: 'Group 字母（A/B/C…）' },
  { key: 'group_index', label: 'Group 下标（从 0 开始）' },
  { key: 'link_index', label: 'linkIndex' },
  { key: 'module', label: '模组型号' },
  { key: 'sensor', label: 'Sensor 型号' },
  { key: 'sensor_i2c', label: 'Sensor I2C 地址' },
  { key: 'serializer', label: 'Serializer 型号' },
  { key: 'serializer_i2c', label: 'Serializer I2C 地址' },
  { key: 'csi_port', label: 'CSI Port' },
  { key: 'phy_mode', label: 'PHY 模式' },
  { key: 'deserializer', label: '解串器型号' },
  { key: 'resolution', label: 'sensor 分辨率（如 1920x1536）' },
  { key: 'width', label: 'sensor 宽度' },
  { key: 'height', label: 'sensor 高度' },
  { key: 'fps', label: 'sensor 帧率' },
]

/** 占位符替换上下文，key 为小写占位符名 */
export type CaseTemplateContext = Record<string, string>

/** 占位符匹配规则：{name}，名称由字母、数字、下划线组成 */
const TEMPLATE_PLACEHOLDER_PATTERN = /\{([a-zA-Z_][a-zA-Z0-9_]*)\}/g

/** 按相机与功能测试参数构建占位符上下文 */
export function buildCaseTemplateContext(
  platform: PlatformConfig,
  row: PlatformTopologyRow,
  sensors?: SensorConfig[],
  groupCount = platformMaskGroupCount(platform),
  maskOverride?: string,
): CaseTemplateContext {
  const sensorConfig = findSensorConfig(sensors, row.sensor)
  const size = sensorResolutionSize(sensorConfig)
  const fps = sensorFps(sensorConfig)
  const sensorId = row.sensor_id ?? row.link_index

  return {
    config: platform.name,
    platform: platform.name,
    mask: (maskOverride || '').trim() || buildMask(row, groupCount),
    group: row.group,
    group_index: String(row.group_index),
    link: String(row.link_index),
    link_index: String(row.link_index),
    module: row.module || '',
    sensor: row.sensor || '',
    sensorid: String(sensorId),
    sensor_id: String(sensorId),
    sensor_i2c: row.sensor_i2c || '',
    serializer: row.serializer || '',
    serializer_i2c: row.serializer_i2c || '',
    serializer_virtual_i2c: row.serializer_virtual_i2c || '',
    csi_port: row.csi_port || '',
    phy: row.phy_mode || '',
    phy_mode: row.phy_mode || '',
    deserializer: row.deserializer || '',
    resolution: size ? `${size.width}x${size.height}` : '',
    width: size ? String(size.width) : '',
    height: size ? String(size.height) : '',
    fps: fps === null ? '' : String(fps),
    lighting_command: buildLightingCommand(platform.name, row, groupCount),
    yuv_command: buildYuvCommand(platform.name, row, groupCount),
    readout_command: buildReadoutCommand(platform.name, row, groupCount),
    intrinsic_command: buildIntrinsicCommand(platform.name, row, groupCount),
  }
}

/** 替换模板文本中的占位符；未知占位符保持原样，便于用户发现拼写错误 */
export function renderCaseTemplate(
  text: string,
  context: CaseTemplateContext,
): string {
  return (text || '').replace(TEMPLATE_PLACEHOLDER_PATTERN, (match, name: string) => {
    const value = context[name.toLowerCase()]
    return value === undefined ? match : value
  })
}

/** 模板是否有可生成的内容（至少填写描述 / 测试步骤 / 预期结果之一） */
export function isCustomCaseTemplateUsable(template: CustomCaseTemplate): boolean {
  return [template.description, template.steps, template.expected]
    .some((text) => (text || '').trim().length > 0)
}

/**
 * 压力测试：反复起流
 *
 * 与功能测试预设共用同一套模板机制：描述 / 前置条件 / 测试步骤 / 预期结果
 * 均支持占位符，掩码列表（masks）未填写时默认每台已启用相机各一个单相机掩码，
 * 每个掩码各生成一条用例；额外提供 {repeat_count} 占位符表示反复起流次数。
 */

/** 压力测试模板额外支持的占位符（在功能测试占位符基础上增加反复起流次数） */
export const STRESS_TEMPLATE_PLACEHOLDERS: Array<{ key: string; label: string }> = [
  ...CASE_TEMPLATE_PLACEHOLDERS,
  { key: 'repeat_count', label: '反复起流次数' },
]

/**
 * 构造压力测试起流命令。
 *
 * 压力测试只关注反复起流本身，不落盘文件，因此不带
 * -f / --skipFrames / --writeFrames。掩码组数与平台配置 enableMasks 数量一致，
 * 例如四组平台：./nvsipl_camera -c <平台> -m "0 0x0001 0 0" -R -0 -1 -2 -s -Z
 */
export function buildStressCommand(
  platformName: string,
  rows: PlatformTopologyRow[],
  groupCount = 4,
): string {
  return `./nvsipl_camera -c ${platformName} -m "${buildMaskForRows(rows, groupCount)}" -R -0 -1 -2 -s -Z`
}

/** 旧版压力测试配置：按相机组合列表保存 */
interface LegacyStressOptions {
  combinations?: Array<{
    camera_keys?: string[]
    repeat_count?: number
  }>
  description?: string
  prerequisites?: string
  steps?: string
  expected?: string
  priority?: string
  repeat_count?: number
  masks?: string[]
}

/**
 * 规范化压力测试配置，兼容旧草稿中的「相机组合」结构。
 *
 * 旧版 combinations 会按平台拓扑转换为对应的 -m 掩码列表（未能解析的组合忽略），
 * 反复起流次数取第一条组合的 repeat_count；缺失字段使用默认模板。
 */
export function normalizeStressOptions(
  raw?: LegacyStressOptions | null,
  platform?: PlatformConfig | null,
): StressTestOptions {
  if (!raw) return { ...DEFAULT_STRESS_TEST_OPTIONS }
  const base: StressTestOptions = {
    ...DEFAULT_STRESS_TEST_OPTIONS,
    ...raw,
    masks: raw.masks,
  }
  if (base.masks !== undefined) return base
  const combinations = raw.combinations ?? []
  if (combinations.length === 0) return base

  const groupCount = platformMaskGroupCount(platform)
  const rowByKey = new Map<string, PlatformTopologyRow>()
  ;(platform?.topology ?? []).forEach((row, index) => {
    if (row.enabled === false) return
    rowByKey.set(topologyRowKey(row, index), row)
  })
  const masks: string[] = []
  combinations.forEach((combination) => {
    const rows = Array.from(new Set(combination.camera_keys ?? []))
      .map((key) => rowByKey.get(key))
      .filter((row): row is PlatformTopologyRow => Boolean(row))
    if (rows.length === 0) return
    masks.push(buildMaskForRows(rows, groupCount))
  })
  const firstRepeat = combinations[0]?.repeat_count
  return {
    ...base,
    repeat_count: Math.max(
      1,
      Math.floor(firstRepeat || base.repeat_count || DEFAULT_STRESS_REPEAT_COUNT),
    ),
    // 旧版未配置可用组合时保持空列表，避免意外回退到默认单相机掩码
    masks,
  }
}

interface GenerateStressOptions {
  platform: PlatformConfig
  selection: FunctionalTestSelection
  options: StressTestOptions
  sensors?: SensorConfig[]
}

/** 按掩码列表生成压力测试用例（每个掩码一条） */
export function generateStressCases({
  platform,
  selection,
  options,
  sensors,
}: GenerateStressOptions): GeneratedCase[] {
  if (!selection.stress) return []

  const groupCount = platformMaskGroupCount(platform)
  const enabledRows: EnabledRowEntry[] = []
  platform.topology.forEach((row, index) => {
    if (row.enabled !== false) enabledRows.push({ row, index })
  })

  const repeatCount = Math.max(
    1,
    Math.floor(options.repeat_count || DEFAULT_STRESS_REPEAT_COUNT),
  )
  const template: StressTestOptions = {
    ...DEFAULT_STRESS_TEST_OPTIONS,
    ...options,
  }
  const masks = templateMasks(template.masks, enabledRows, groupCount)

  const cases: GeneratedCase[] = []
  masks.forEach((mask, maskIndex) => {
    const matched = rowsForMask(mask, enabledRows, groupCount)
    // 掩码未匹配到已启用相机时（用户手动配置的掩码），用第一台已启用相机替换其他占位符
    const rows = matched.length > 0 ? matched : enabledRows.slice(0, 1)
    const first = rows[0]
    if (!first) return
    const combined = rows.length > 1
    const context = buildCaseTemplateContext(
      platform,
      first.row,
      sensors,
      groupCount,
      mask,
    )
    if (combined) {
      context.group = rows.map(({ row }) => row.group).join('+')
      context.module = rows.map(({ row }) => row.module || '-').join('+')
    }
    context.repeat_count = String(repeatCount)
    cases.push({
      key: `stress-${maskIndex}-${first.row.group_index}-${first.row.link_index}-${first.index}`,
      group: rows.map(({ row }) => row.group).join('+'),
      link_index: first.row.link_index,
      module: rows.map(({ row }) => row.module || '-').join('+'),
      sensor_id: combined ? null : first.row.sensor_id,
      test_type: TEST_TYPE_STRESS,
      description: renderCaseTemplate(template.description, context),
      prerequisites: renderCaseTemplate(template.prerequisites, context),
      steps: renderCaseTemplate(template.steps, context),
      expected: renderCaseTemplate(template.expected, context),
      priority: (template.priority || '').trim() || 'P1',
    })
  })

  return cases
}

// ============================================================================
// 稳定性测试：长时间起流
// ============================================================================

/**
 * 稳定性测试：持续起流
 *
 * 与压力测试 / 功能测试预设共用同一套模板机制：描述 / 前置条件 / 测试步骤 /
 * 预期结果均支持占位符，掩码列表（masks）未填写时默认每台已启用相机各一个
 * 单相机掩码，每个掩码各生成一条用例；额外提供 {duration} 占位符
 * 表示持续起流时长（自由文本，用户填写什么就替换成什么）。
 */

/** 稳定性测试模板额外支持的占位符（在功能测试占位符基础上增加持续起流时长） */
export const STABILITY_TEMPLATE_PLACEHOLDERS: Array<{ key: string; label: string }> = [
  ...CASE_TEMPLATE_PLACEHOLDERS,
  { key: 'duration', label: '持续起流时长（自由填写，如 60分钟 / 1小时）' },
]

/**
 * 构造稳定性测试起流命令。
 * 与样例保持一致，只指定平台配置与相机组合掩码，不带其他功能参数。
 */
export function buildStabilityCommand(
  platformName: string,
  rows: PlatformTopologyRow[],
  groupCount = 4,
): string {
  return `./nvsipl_camera -c ${platformName} -m "${buildMaskForRows(rows, groupCount)}"`
}

/** 旧版稳定性测试配置：按相机组合列表保存 */
interface LegacyStabilityOptions {
  combinations?: Array<{
    camera_keys?: string[]
    duration_minutes?: number
    duration_hours?: number
    duration?: string
  }>
  description?: string
  prerequisites?: string
  steps?: string
  expected?: string
  priority?: string
  duration?: string
  duration_minutes?: number
  masks?: string[]
}

/**
 * 规范化稳定性测试配置，兼容旧草稿中的「相机组合」结构。
 *
 * 旧版 combinations 会按平台拓扑转换为对应的 -m 掩码列表（未能解析的组合忽略），
 * 持续起流时长取第一条组合的 duration；旧草稿的 duration_minutes / duration_hours
 * 自动换算为文本；缺失字段使用默认模板。
 */
export function normalizeStabilityOptions(
  raw?: LegacyStabilityOptions | null,
  platform?: PlatformConfig | null,
): StabilityTestOptions {
  if (!raw) return { ...DEFAULT_STABILITY_TEST_OPTIONS }
  const base: StabilityTestOptions = {
    ...DEFAULT_STABILITY_TEST_OPTIONS,
    ...raw,
    masks: raw.masks,
  }
  if (base.masks !== undefined) return base
  const combinations = raw.combinations ?? []
  if (combinations.length === 0) return base

  const groupCount = platformMaskGroupCount(platform)
  const rowByKey = new Map<string, PlatformTopologyRow>()
  ;(platform?.topology ?? []).forEach((row, index) => {
    if (row.enabled === false) return
    rowByKey.set(topologyRowKey(row, index), row)
  })
  const masks: string[] = []
  combinations.forEach((combination) => {
    const rows = Array.from(new Set(combination.camera_keys ?? []))
      .map((key) => rowByKey.get(key))
      .filter((row): row is PlatformTopologyRow => Boolean(row))
    if (rows.length === 0) return
    masks.push(buildMaskForRows(rows, groupCount))
  })
  const first = combinations[0]
  const legacyMinutes =
    first?.duration_minutes ??
    (first?.duration_hours === undefined
      ? undefined
      : Math.max(1, Math.round(first.duration_hours * 60)))
  const duration =
    (raw.duration || '').trim() ||
    (first?.duration || '').trim() ||
    (legacyMinutes === undefined ? '' : `${legacyMinutes}分钟`) ||
    base.duration
  return {
    ...base,
    duration,
    // 旧版未配置可用组合时保持空列表，避免意外回退到默认单相机掩码
    masks,
  }
}

interface GenerateStabilityOptions {
  platform: PlatformConfig
  selection: FunctionalTestSelection
  options: StabilityTestOptions
  sensors?: SensorConfig[]
}

/** 按掩码列表生成稳定性测试用例（每个掩码一条） */
export function generateStabilityCases({
  platform,
  selection,
  options,
  sensors,
}: GenerateStabilityOptions): GeneratedCase[] {
  if (!selection.stability) return []

  const groupCount = platformMaskGroupCount(platform)
  const enabledRows: EnabledRowEntry[] = []
  platform.topology.forEach((row, index) => {
    if (row.enabled !== false) enabledRows.push({ row, index })
  })

  const duration = (options.duration ?? '').trim() || DEFAULT_STABILITY_DURATION
  const template: StabilityTestOptions = {
    ...DEFAULT_STABILITY_TEST_OPTIONS,
    ...options,
  }
  const masks = templateMasks(template.masks, enabledRows, groupCount)

  const cases: GeneratedCase[] = []
  masks.forEach((mask, maskIndex) => {
    const matched = rowsForMask(mask, enabledRows, groupCount)
    // 掩码未匹配到已启用相机时（用户手动配置的掩码），用第一台已启用相机替换其他占位符
    const rows = matched.length > 0 ? matched : enabledRows.slice(0, 1)
    const first = rows[0]
    if (!first) return
    const combined = rows.length > 1
    const context = buildCaseTemplateContext(
      platform,
      first.row,
      sensors,
      groupCount,
      mask,
    )
    if (combined) {
      context.group = rows.map(({ row }) => row.group).join('+')
      context.module = rows.map(({ row }) => row.module || '-').join('+')
    }
    context.duration = duration
    cases.push({
      key: `stability-${maskIndex}-${first.row.group_index}-${first.row.link_index}-${first.index}`,
      group: rows.map(({ row }) => row.group).join('+'),
      link_index: first.row.link_index,
      module: rows.map(({ row }) => row.module || '-').join('+'),
      sensor_id: combined ? null : first.row.sensor_id,
      test_type: TEST_TYPE_STABILITY,
      description: renderCaseTemplate(template.description, context),
      prerequisites: renderCaseTemplate(template.prerequisites, context),
      steps: renderCaseTemplate(template.steps, context),
      expected: renderCaseTemplate(template.expected, context),
      priority: (template.priority || '').trim() || 'P1',
    })
  })

  return cases
}
