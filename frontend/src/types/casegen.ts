/**
 * 生成测试用例模块类型定义。
 */

/** 第一步：基本信息 */
export interface CaseGenBasicInfo {
  /** 项目名称 */
  project_name: string
  /** 被测对象 / 模块 */
  target: string
  /** 软件版本 */
  software_version: string
  /** 测试版本 */
  test_version: string
  /** 操作系统 */
  os: string
  /** 硬件平台 / 设备型号 */
  device_model: string
  /** 测试负责人 */
  owner: string
  /** 测试周期 */
  test_cycle: string
  /** 备注 */
  remark: string
}

export const EMPTY_BASIC_INFO: CaseGenBasicInfo = {
  project_name: '',
  target: '',
  software_version: '',
  test_version: '',
  os: '',
  device_model: '',
  owner: '',
  test_cycle: '',
  remark: '',
}

/** 平台配置中的单个 Camera 模组 */
export interface PlatformCamera {
  link_index: number
  module: string
  serializer: string
  serializer_i2c: string
  serializer_virtual_i2c: string
  sensor: string
  sensor_i2c: string
  sensor_id: number | null
  mask_bit: string
  /**
   * 同一 link（同一模组）下多个 sensor 时的序号。
   *
   * 普通 platformConfigs 每个 link 只有一台相机，该字段缺省；
   * UDDF 的双 sensor 模组（如 OFILM_SC533HGS_DUAL）会展开成多行。
   */
  sensor_index?: number
}

/** 一个 DeviceBlock（对应一个 Group） */
export interface PlatformGroup {
  group_index: number
  group: string
  enable_mask: string
  csi_port: string
  phy_mode: string
  deserializer: string
  simulator_mode: boolean
  passive_mode: boolean
  homogenous_modules: boolean
  group_init_prog: boolean
  cameras: PlatformCamera[]
}

/** 扁平化后的硬件拓扑行 */
export interface PlatformTopologyRow extends PlatformCamera {
  group: string
  group_index: number
  group_mask: string
  csi_port: string
  phy_mode: string
  deserializer: string
  /**
   * 是否启用该相机（默认 true）。
   *
   * 在「平台配置」步骤中逐台勾选；未启用的相机不会生成功能 / 压力 / 稳定性用例。
   */
  enabled?: boolean
}

/** 单个平台配置 */
export interface PlatformConfig {
  name: string
  description: string
  enable_masks: string[]
  group_count: number
  module_count: number
  groups: PlatformGroup[]
  topology: PlatformTopologyRow[]
}

/** 平台配置文件解析结果 */
export interface PlatformConfigParseResult {
  path: string
  file_name: string
  /** 配置文件格式：platform_configs（原始平台配置）或 uddf */
  config_format?: 'platform_configs' | 'uddf'
  platform_configs: PlatformConfig[]
}

/** 默认样例配置文件路径（可在页面中修改） */
export const DEFAULT_PLATFORM_CONFIG_PATH =
  '/home/tstj/project/nvidia/Qnx_Standard_7.2.4.0/drive-qnx/samples/nvmedia/nvsipl/query/database/predev_mixgroup/predev_mixgroup_platform.json'

/** Sensor 配置中的单个 virtual channel（对应 imx623.json 中 virtualChannels 的一项） */
export interface SensorVirtualChannel {
  /** 在 virtualChannels 数组中的下标 */
  index: number
  /** 色彩滤镜阵列，例如 rggb */
  cfa: string
  embedded_top_lines: number | null
  embedded_bottom_lines: number | null
  /** 输入格式，例如 raw12rj */
  input_format: string
  width: number | null
  height: number | null
  fps: number | null
  embedded_data_type_enabled: boolean
}

/** 单个 imageSensor 配置（对应 imx623.json 中 imageSensors 的一项） */
export interface SensorConfig {
  name: string
  description: string
  i2c_address: string
  virtual_channels: SensorVirtualChannel[]
  trigger_mode_enabled: boolean
  tpg_enabled: boolean
  use_cdi_v2_api: boolean
  /** 在来源文件 imageSensors 数组中的下标 */
  sensor_index: number
  /** 来源文件绝对路径 */
  source_path: string
  /** 来源文件名 */
  source_file: string
}

/** 一个 sensor 配置文件（可包含多个 imageSensor） */
export interface SensorConfigFile {
  path: string
  file_name: string
  sensors: SensorConfig[]
}

/** Sensor 配置文件读取结果 */
export interface SensorConfigParseResult {
  files: SensorConfigFile[]
  /** 所有文件中的 sensor 配置扁平化后的列表 */
  sensors: SensorConfig[]
}

/** 默认 sensor 配置样例文件路径（可在页面中修改） */
export const DEFAULT_SENSOR_CONFIG_PATH =
  '/home/tstj/project/nvidia/Qnx_Standard_7.2.4.0/drive-qnx/samples/nvmedia/nvsipl/query/database/predev_mixgroup/imx623.json'

/**
 * 自定义测试用例模板。
 *
 * 各文本字段支持 ``{config}``、``{mask}``、``{sensorid}`` 等占位符，
 * 生成时会按每台相机（或首个已启用相机）自动替换，占位符列表见
 * ``utils/casegen/functionalCases.ts`` 中的 ``CASE_TEMPLATE_PLACEHOLDERS``。
 */
export interface CustomCaseTemplate {
  /** 模板唯一标识（前端自动生成） */
  id: string
  /** 测试类型名称，默认「自定义测试」 */
  test_type: string
  /** 用例描述 */
  description: string
  /** 前置条件 */
  prerequisites: string
  /** 测试步骤（支持占位符） */
  steps: string
  /** 预期结果 */
  expected: string
  /** 优先级，例如 P1 */
  priority: string
  /**
   * 参与生成该用例的 -m 掩码列表（如 `0x0001`、`0x0011 0 0 0`）。
   *
   * 未填写时默认为每台已启用相机各一个单相机掩码；填写后按掩码逐个生成用例，
   * 每个掩码各生成一条，掩码可组合多台相机。
   */
  masks?: string[]
  /** 是否参与本次用例生成（自定义标签页内的「参与本次生成」开关） */
  enabled: boolean
}

/** 内置功能测试预设标签的 key */
export const PRESET_CASE_KEYS = [
  'lighting',
  'yuv',
  'ro',
  'intrinsic',
  'dl_el',
  'stream',
] as const

export type PresetCaseKey = (typeof PRESET_CASE_KEYS)[number]

/**
 * 内置预设用例的可编辑字段。
 *
 * 未填写的字段使用默认模板；用户编辑任意字段后，该预设标签会保存一份完整
 * 的可编辑内容（`FunctionalTestOptions.preset_cases`），生成时与自定义用例
 * 一样按占位符替换。测试类型与预设 key 绑定，不可修改。
 */
export interface PresetCaseEdit {
  /** 用例描述 */
  description: string
  /** 前置条件 */
  prerequisites: string
  /** 测试步骤（支持占位符） */
  steps: string
  /** 预期结果 */
  expected: string
  /** 优先级，例如 P1 */
  priority: string
  /**
   * 参与生成该用例的 -m 掩码列表（如 `0x0001`、`0x0011 0 0 0`）。
   *
   * 未填写时默认为每台已启用相机各一个单相机掩码；填写后按掩码逐个生成用例，
   * 每个掩码各生成一条，掩码可组合多台相机。
   */
  masks?: string[]
}

/** 内置预设用例的编辑内容，按预设 key 保存；未编辑的 key 使用默认模板 */
export type PresetCaseEdits = Partial<Record<PresetCaseKey, PresetCaseEdit>>

/**
 * 功能测试参数。
 *
 * -f 输出目录、--skipFrames、--writeFrames、--nito 目录不再作为公共参数配置，
 * 默认值直接写在预设 / 自定义用例的命令模板中，可在标签页内直接编辑。
 */
export interface FunctionalTestOptions {
  /** 自定义测试用例模板（支持 {config} / {mask} / {sensorid} 等占位符） */
  custom_cases: CustomCaseTemplate[]
  /** 内置预设用例的编辑内容（未填写的预设使用默认模板） */
  preset_cases: PresetCaseEdits
  /**
   * 已关闭（隐藏）的内置预设标签。
   *
   * 关闭的预设不显示标签、不参与本次生成；其「参与本次生成」状态与编辑内容
   * 仍保留，点击标签栏的 + 可重新打开。为空时 + 直接新增自定义用例。
   */
  closed_presets: PresetCaseKey[]
  /**
   * 功能测试标签页的显示顺序（预设 key 与自定义用例 id 的混合列表）。
   *
   * 通过拖拽标签调整顺序后保存；未列出的标签按默认顺序（预设在前、自定义在后）追加。
   */
  tab_order: string[]
}

export const DEFAULT_FUNCTIONAL_TEST_OPTIONS: FunctionalTestOptions = {
  custom_cases: [],
  preset_cases: {},
  closed_presets: [],
  tab_order: [],
}

/** 选择要生成哪几类测试用例 */
export interface FunctionalTestSelection {
  /** raw图（生成 .raw） */
  lighting: boolean
  /** YUV 图（生成 .yuv） */
  yuv: boolean
  /** ro 读取测试（起流后读取 readout 信息） */
  ro: boolean
  /** 内参读取测试（通过 -e 读取模组内参/寄存器并校验 CRC） */
  intrinsic: boolean
  /** dl el 热插拔测试（输入 dl 关闭链路、输入 el 恢复链路，验证帧率降为 0 后恢复） */
  dl_el: boolean
  /** 起流测试（sudo 执行起流命令，验证可正常起流且帧率稳定） */
  stream: boolean
  /** 压力测试（反复起流，组合与次数在压力测试步骤中配置） */
  stress: boolean
  /** 稳定性测试（长时间起流，组合与时长在稳定性测试步骤中配置） */
  stability: boolean
}

export const DEFAULT_FUNCTIONAL_TEST_SELECTION: FunctionalTestSelection = {
  lighting: true,
  yuv: true,
  ro: true,
  intrinsic: true,
  dl_el: true,
  stream: true,
  stress: false,
  stability: false,
}

/** 测试类型名称 */
export const TEST_TYPE_LIGHTING = 'raw图'
export const TEST_TYPE_YUV = 'YUV图'
export const TEST_TYPE_RO = 'ro测试'
export const TEST_TYPE_INTRINSIC = '内参测试'
export const TEST_TYPE_DL_EL = 'dl el测试'
export const TEST_TYPE_STREAM = '起流测试'
export const TEST_TYPE_CUSTOM = '自定义测试'
export const TEST_TYPE_STRESS = '压力测试'
export const TEST_TYPE_STABILITY = '稳定性测试'
/** 故障测试的测试类型名称；与测试用例文档「故障测试」Sheet 中已有用例保持一致 */
export const TEST_TYPE_FAULT = '故障上报'

/** 压力测试默认反复起流次数 */
export const DEFAULT_STRESS_REPEAT_COUNT = 10

/** 稳定性测试默认持续起流时长（自由文本，例如 1小时30分钟 / 60分钟） */
export const DEFAULT_STABILITY_DURATION = '1小时30分钟'

/**
 * 压力测试配置：与功能测试预设使用同一套模板字段（描述 / 前置条件 /
 * 测试步骤 / 预期结果 / 优先级 / 掩码列表），另外增加反复起流次数。
 *
 * - 所有文本字段支持 {config} / {mask} / {sensorid} / {repeat_count} 等占位符；
 * - masks 未填写时默认每台已启用相机各一个单相机掩码，每个掩码生成一条用例，
 *   可手动输入组合掩码。
 */
export interface StressTestOptions {
  /** 用例描述 */
  description: string
  /** 前置条件 */
  prerequisites: string
  /** 测试步骤（支持占位符） */
  steps: string
  /** 预期结果 */
  expected: string
  /** 优先级，例如 P1 */
  priority: string
  /** 反复起流次数 */
  repeat_count: number
  /**
   * 参与生成用例的 -m 掩码列表；未填写时默认为每台已启用相机各一个单相机掩码，
   * 空数组表示不生成用例。
   */
  masks?: string[]
}

export const DEFAULT_STRESS_TEST_OPTIONS: StressTestOptions = {
  description: '验证 {mask} 反复起流 {repeat_count} 次的稳定性',
  prerequisites: '1、模组已正确连接\n2、板端已上电，驱动已加载',
  steps: [
    '1、输入命令：./nvsipl_camera -c {config} -m "{mask}" -R -0 -1 -2 -s ',
    '①、-m 指定模组位置',
    '②、-c 指定平台配置',
    '2、起流后等待5s',
    '3、反复起流{repeat_count}次',
  ].join('\n'),
  expected:
    '1、每次执行起流命令均无报错，可正常起流\n2、反复起流{repeat_count}次均能正常出帧，帧率稳定\n3、全程无异常退出',
  priority: 'P1',
  repeat_count: DEFAULT_STRESS_REPEAT_COUNT,
  masks: undefined,
}

/**
 * 稳定性测试配置：与压力测试使用同一套模板字段（描述 / 前置条件 /
 * 测试步骤 / 预期结果 / 优先级 / 掩码列表），另外增加持续起流时长（自由文本）。
 *
 * - 所有文本字段支持 {config} / {mask} / {sensorid} / {duration} 等占位符；
 * - masks 未填写时默认每台已启用相机各一个单相机掩码，每个掩码生成一条用例。
 */
export interface StabilityTestOptions {
  /** 用例描述 */
  description: string
  /** 前置条件 */
  prerequisites: string
  /** 测试步骤（支持占位符） */
  steps: string
  /** 预期结果 */
  expected: string
  /** 优先级，例如 P1 */
  priority: string
  /** 持续起流时长（自由文本，例如 60分钟 / 1小时 / 直到手动停止） */
  duration: string
  /**
   * 参与生成用例的 -m 掩码列表；未填写时默认为每台已启用相机各一个单相机掩码，
   * 空数组表示不生成用例。
   */
  masks?: string[]
}

export const DEFAULT_STABILITY_TEST_OPTIONS: StabilityTestOptions = {
  description: '验证 {mask} 持续起流 {duration} 的稳定性',
  prerequisites: '1、模组已正确连接\n2、板端已上电，驱动已加载',
  steps: [
    '1、输入命令：./nvsipl_camera -c {config} -m "{mask}" -R -0 -1 -2 -s',
    '①、-m 指定模组位置',
    '②、-c 指定平台配置',
    '2、正常起流后等待{duration}',
    '3、输入q退出',
  ].join('\n'),
  expected:
    '1、起流命令执行无报错，可正常起流\n2、持续起流{duration}期间无丢帧、无异常退出',
  priority: 'P1',
  duration: DEFAULT_STABILITY_DURATION,
  masks: undefined,
}

// ============================================================================
// 故障测试：注入 sensor 内部故障并清除
// ============================================================================

/**
 * 一条可注入的故障。
 *
 * ``no`` 对应故障注入脚本的 ``-n`` 参数，``error_code`` 为注入后驱动上报的
 * CDI 故障码（写入用例的预期结果，执行时预期解析会据此判定为故障测试）。
 */
export interface FaultCatalogItem {
  /** 故障号（脚本 -n 参数） */
  no: number
  /** 注入后应上报的 CDI 故障码 */
  error_code: string
}

/** 一个 sensor 型号对应的故障清单 */
export interface FaultCatalog {
  /** 清单标识，例如 IMX728 */
  key: string
  /** 清单显示名称 */
  label: string
  /** 故障注入脚本默认路径（板端执行） */
  script_path: string
  /** 清单内的全部故障 */
  items: FaultCatalogItem[]
}

/** IMX728 故障清单：与 fault_simulation_728_qnx.sh 中的故障号一一对应 */
export const IMX728_FAULT_CATALOG: FaultCatalog = {
  key: 'IMX728',
  label: 'IMX728',
  script_path: './fault_simulation_728_qnx.sh',
  items: [
    { no: 1, error_code: 'CDI_SENSOR_CLK_ABNORMAL_ERR' },
    { no: 2, error_code: 'CDI_SENSOR_SEQUENCE_ABNORMAL_ERR' },
    { no: 3, error_code: 'CDI_SENSOR_SYNC_ABNORMAL_ERR' },
    { no: 4, error_code: 'CDI_SENSOR_TEMPERATURE_ABNORMAL_ERR' },
    { no: 5, error_code: 'CDI_SENSOR_SRAM_ABNORMAL_ERR' },
    { no: 6, error_code: 'CDI_SENSOR_OTP_ABNORMAL_ERR' },
    { no: 7, error_code: 'CDI_SENSOR_ROM_ABNORMAL_ERR' },
    { no: 8, error_code: 'CDI_SENSOR_ABIST_ABNORMAL_ERR' },
    { no: 9, error_code: 'CDI_SENSOR_DATAPATH_TEST_ERR' },
    { no: 10, error_code: 'CDI_SENSOR_REGISTER_ABNORMAL_ERR' },
    { no: 11, error_code: 'CDI_SENSOR_INTERNAL_BUS_ERR' },
    { no: 12, error_code: 'CDI_SENSOR_ROWCOLUMN_ID_CHECK_ERR' },
    { no: 13, error_code: 'CDI_SENSOR_VOLTAGE_CHECK_ERR' },
    { no: 14, error_code: 'CDI_SENSOR_DUAL_LOCKSTEP_ERR' },
    { no: 15, error_code: 'CDI_SENSOR_WATCHDOG_TIMER_ERR' },
    { no: 16, error_code: 'CDI_SENSOR_DMAC_ABNORMAL_ERR' },
    { no: 17, error_code: 'CDI_SENSOR_POWER_SWITCH_ERR' },
    { no: 18, error_code: 'CDI_SENSOR_CCC_PEELING_CHECK_ERR' },
    { no: 19, error_code: 'CDI_SENSOR_CONTROL_FLOW_ERR' },
    { no: 20, error_code: 'CDI_SENSOR_MEMORY_PROTECTION_ERR' },
    { no: 21, error_code: 'CDI_SENSOR_LBIST_ABNORMAL_ERR' },
    { no: 22, error_code: 'CDI_SENSOR_MBIST_ABNORMAL_ERR' },
    { no: 23, error_code: 'CDI_SENSOR_COMMUNICATION_CRC_ERR' },
    { no: 24, error_code: 'CDI_SENSOR_APPLICATION_LOCK_ERR' },
    { no: 25, error_code: 'CDI_SENSOR_DATA_RANGE_CHECK_ERR' },
    { no: 26, error_code: 'CDI_SENSOR_FSYNC_ABNORMAL_ERR' },
    { no: 27, error_code: 'CDI_SENSOR_FLASH_CHECK_ERR' },
  ],
}

/** IMX623 故障清单：与 fault_simulation_623_qnx.sh 中的 1~22 号故障一一对应 */
export const IMX623_FAULT_CATALOG: FaultCatalog = {
  key: 'IMX623',
  label: 'IMX623',
  script_path: './fault_simulation_623_qnx.sh',
  items: [
    { no: 1, error_code: 'CDI_SENSOR_CLK_ABNORMAL_ERR' },
    { no: 2, error_code: 'CDI_SENSOR_SEQUENCE_ABNORMAL_ERR' },
    { no: 3, error_code: 'CDI_SENSOR_SYNC_ABNORMAL_ERR' },
    { no: 4, error_code: 'CDI_SENSOR_TEMPERATURE_ABNORMAL_ERR' },
    { no: 5, error_code: 'CDI_SENSOR_SRAM_ABNORMAL_ERR' },
    { no: 6, error_code: 'CDI_SENSOR_OTP_ABNORMAL_ERR' },
    { no: 7, error_code: 'CDI_SENSOR_ROM_ABNORMAL_ERR' },
    { no: 8, error_code: 'CDI_SENSOR_ABIST_ABNORMAL_ERR' },
    { no: 9, error_code: 'CDI_SENSOR_DATAPATH_TEST_ERR' },
    { no: 10, error_code: 'CDI_SENSOR_REGISTER_ABNORMAL_ERR' },
    { no: 11, error_code: 'CDI_SENSOR_INTERNAL_BUS_ERR' },
    { no: 12, error_code: 'CDI_SENSOR_ROWCOLUMN_ID_CHECK_ERR' },
    { no: 13, error_code: 'CDI_SENSOR_VOLTAGE_CHECK_ERR' },
    { no: 14, error_code: 'CDI_SENSOR_DUAL_LOCKSTEP_ERR' },
    { no: 15, error_code: 'CDI_SENSOR_WATCHDOG_TIMER_ERR' },
    { no: 16, error_code: 'CDI_SENSOR_DMAC_ABNORMAL_ERR' },
    { no: 17, error_code: 'CDI_SENSOR_POWER_SWITCH_ERR' },
    { no: 18, error_code: 'CDI_SENSOR_CCC_PEELING_CHECK_ERR' },
    { no: 19, error_code: 'CDI_SENSOR_CONTROL_FLOW_ERR' },
    { no: 20, error_code: 'CDI_SENSOR_MEMORY_PROTECTION_ERR' },
    { no: 21, error_code: 'CDI_SENSOR_LBIST_ABNORMAL_ERR' },
    { no: 22, error_code: 'CDI_SENSOR_MBIST_ABNORMAL_ERR' },
  ],
}

/** 已支持的故障清单（新增 sensor 型号时在此追加） */
export const FAULT_CATALOGS: FaultCatalog[] = [
  IMX728_FAULT_CATALOG,
  IMX623_FAULT_CATALOG,
]

/** 按清单标识取故障清单，未知标识回退到第一份清单 */
export function findFaultCatalog(key?: string): FaultCatalog {
  return FAULT_CATALOGS.find((catalog) => catalog.key === key) ?? FAULT_CATALOGS[0]
}

/**
 * 运行时的故障测试标签页：用户创建的标签配置 + 解析后的故障单。
 *
 * 标签页由用户在页面上通过「+」创建，数量不限；每个标签页可自定义名称，
 * 并在标签内部选择使用哪一份故障单（见 ``FAULT_CATALOGS``）。未来新增
 * 其它故障单时只需在 ``FAULT_CATALOGS`` 中追加，标签内的下拉即可选择。
 */
export interface FaultTabInstance {
  /** 标签页标识（同时作为配置 key） */
  key: string
  /** 标签页配置（名称、故障单、勾选故障等） */
  options: FaultTestTabOptions
  /** 标签页当前使用的故障单 */
  catalog: FaultCatalog
}

/**
 * 故障测试用例的可编辑模板。
 *
 * 各文本字段支持占位符，生成时按每条故障与所选相机替换：
 *
 * - 故障相关：``{fault_no}``、``{error_code}``、``{script}``、
 *   ``{i2c_bus}``、``{sensor_addr}``、``{observe_command}``、``{requirement_id}``
 * - 相机相关：``{config}``、``{mask}``、``{sensorid}``、``{module}`` 等
 *   （见 ``CASE_TEMPLATE_PLACEHOLDERS``，以及故障测试的 ``{nito_path}``）
 */
export interface FaultCaseTemplate {
  /** 用例描述，默认「第{fault_no}号故障验证」 */
  description: string
  /** 前置条件 */
  prerequisites: string
  /** 测试步骤（支持占位符） */
  steps: string
  /** 预期结果（支持占位符） */
  expected: string
  /** 优先级，例如 P1 */
  priority: string
}

/** 可部分填写的模板；未填写的字段回退到上级模板或内置默认模板 */
export type FaultCaseTemplatePatch = Partial<FaultCaseTemplate>

/** 单个故障测试标签页的配置 */
export interface FaultTestTabOptions {
  /** 标签页显示名称，可由用户自定义 */
  label: string
  /** 该标签页使用的故障单标识（``FAULT_CATALOGS`` 中的 key） */
  catalog: string
  /** 是否参与本次生成（标签页内的「参与本次生成」开关） */
  enabled: boolean
  /** 该标签页用例使用的相机（拓扑行 key）；为空时取第一台已启用的相机 */
  camera_key: string
  /** 勾选要生成用例的故障号 */
  faults: number[]
  /** 该标签页所有故障共用的用例模板；未填写字段使用内置默认模板 */
  case_template?: FaultCaseTemplatePatch
  /** 该标签页内按故障号单独覆盖的模板字段 */
  fault_templates?: Record<string, FaultCaseTemplatePatch>
}

/** 故障测试配置 */
export interface FaultTestOptions {
  /** 各故障测试标签页的配置，key 为标签页标识（如 IMX728 / tab-1） */
  tabs: Record<string, FaultTestTabOptions>
  /** 故障注入脚本路径（作为 {script} 占位符的默认值） */
  script_path: string
  /** -i I2C 总线号（作为 {i2c_bus} 占位符的默认值） */
  i2c_bus: string
  /** -a sensor 的 I2C 地址（作为 {sensor_addr} 占位符的默认值） */
  sensor_addr: string
  /** 起流命令中 --nito 指定的目录（作为 {nito_path} 占位符的默认值） */
  nito_path: string
  /** 注入故障后在终端A观察故障用的指令（作为 {observe_command} 占位符的默认值） */
  observe_command: string
  /** 需求ID（写入 Excel「需求ID」列，可留空） */
  requirement_id: string
  /** @deprecated 旧版全局相机选择，恢复草稿时迁移到各标签页 */
  camera_key?: string
  /** @deprecated 旧版单清单配置，仅用于兼容旧草稿 */
  catalog?: string
  /** @deprecated 旧版勾选的故障号，仅用于兼容旧草稿 */
  faults?: number[]
  /** @deprecated 旧版共享模板，仅用于兼容旧草稿 */
  case_template?: FaultCaseTemplatePatch
  /** @deprecated 旧版按故障号覆盖的模板，仅用于兼容旧草稿 */
  fault_templates?: Record<string, FaultCaseTemplatePatch>
}

/** 生成故障标签页的默认配置：名称取故障单名称，全部故障勾选，但不参与本次生成 */
export function defaultFaultTabOptions(catalog: FaultCatalog): FaultTestTabOptions {
  return {
    label: catalog.label,
    catalog: catalog.key,
    enabled: false,
    camera_key: '',
    faults: catalog.items.map((item) => item.no),
  }
}

export const DEFAULT_FAULT_TEST_OPTIONS: FaultTestOptions = {
  tabs: {
    [IMX728_FAULT_CATALOG.key]: defaultFaultTabOptions(IMX728_FAULT_CATALOG),
  },
  script_path: IMX728_FAULT_CATALOG.script_path,
  i2c_bus: '9',
  sensor_addr: '4c',
  nito_path: './nito/',
  observe_command: 'df',
  requirement_id: 'PREDEV_024-R001',
}

/** 单元测试用例：扫描到的单个代码文件 */
export interface SourceCodeFile {
  /** 相对于被测源码目录的路径，使用 '/' 分隔 */
  relative_path: string
  name: string
  extension: string
  /** 识别出的语言，例如 C++ / Python */
  language: string
  /** 文件大小（字节） */
  size: number
  /** 行数；超过 20MB 的文件不统计，为 null */
  line_count: number | null
}

/** 单元测试用例：按语言汇总的扫描统计 */
export interface SourceLanguageStat {
  language: string
  file_count: number
  line_count: number
}

/** 单元测试用例：源码目录扫描结果 */
export interface SourceScanResult {
  /** 解析后的绝对路径 */
  path: string
  /** 目录名 */
  root_name: string
  file_count: number
  total_size: number
  total_lines: number
  /** 文件数超过上限时只返回前 N 个 */
  truncated: boolean
  files: SourceCodeFile[]
  languages: SourceLanguageStat[]
}

/** 单元测试用例：Module 划分的第一级固定类别（顺序即展示编号） */
export const UNIT_MODULE_CATEGORIES = [
  'Serializer',
  'Deserializer',
  'EEPROM',
  'CameraModule',
  'nvsipl_camera',
  'nvsipl_multicast',
  'PMIC',
] as const

/** 单元测试用例：参与 Module 划分的文件元数据（接口返回，不含大小 / 行数） */
export interface UnitModuleSourceFile {
  relative_path: string
  name: string
  language: string
}

/** 单元测试用例：第二级器件 */
export interface UnitModuleDevice {
  name: string
  files: string[]
}

/** 单元测试用例：第一级类别及其下的器件 */
export interface UnitModuleCategory {
  category: string
  devices: UnitModuleDevice[]
}

/** 单元测试用例：AI 三级 Module 划分结果 */
export interface UnitModuleDivisionResult {
  /** 被测源码目录绝对路径 */
  directory: string
  /** 第一级固定类别清单 */
  categories: string[]
  modules: UnitModuleCategory[]
  /** 未归属到任何器件的文件（相对路径） */
  unassigned_files: string[]
  /** 参与划分的文件元数据 */
  files: UnitModuleSourceFile[]
  /** 扫描后已不存在、未参与划分的文件 */
  invalid_files: string[]
  file_count: number
  _model?: string
  _tokens?: number
}

/** 单元测试用例：前端可编辑的 Module 器件（id 用于手动调整时稳定定位） */
export interface UnitEditableDevice {
  id: string
  name: string
  files: string[]
}

/** 单元测试用例：前端可编辑的第一级类别 */
export interface UnitEditableCategory {
  key: string
  devices: UnitEditableDevice[]
}

/** 单元测试用例：前端可编辑的三级划分结构 */
export interface UnitEditableDivision {
  categories: UnitEditableCategory[]
  unassigned: string[]
}

/** 单元测试用例：划分来源信息（AI 模型 / token / 已失效文件） */
export interface UnitDivisionInfo {
  model: string
  tokens: number
  invalidFiles: string[]
}

/** 单元测试用例：为单个源文件生成的测试目录信息 */
export interface UnitTestScaffoldItem {
  category: string
  category_number: number
  device: string
  device_number: string
  file: string
  file_number: string
  /** 测试目录，相对测试目录根（例如 `1_Serializer/1.1_imx728v3/1.1.1_cdi_imx728`） */
  test_directory: string
  /** mirror 下已复制的源文件 / 头文件（相对测试目录根） */
  mirror_files: string[]
  test_file: string
  /** 交给 AI 工具的单文件提示词，相对测试目录根 */
  prompt_file: string
  makefile: string
  stubs_directory: string
  /** 测试输出产物目录（gtest XML / 日志），相对测试目录根 */
  doc_directory: string
  script: string
}

/** 单元测试用例：固定测试目录模板生成结果 */
export interface UnitTestScaffoldResult {
  test_directory: string
  /** 测试目录根下的总览提示词，相对测试目录根 */
  prompt_file: string
  source_directory: string
  categories: string[]
  directory_count: number
  file_count: number
  tools_directory: string
  tools_copied: boolean
  tools_file_count: number
  created_files: string[]
  skipped_files: string[]
  items: UnitTestScaffoldItem[]
}

/** 生成出的测试用例 */
export interface GeneratedCase {
  key: string
  group: string
  link_index: number
  module: string
  sensor_id: number | null
  /** 测试类型，例如：raw图 */
  test_type: string
  description: string
  prerequisites: string
  steps: string
  expected: string
  priority: string
  /** 需求ID（写入 Excel「需求ID」列，故障测试用例会带上） */
  requirement_id?: string
  /** 导出目标 Sheet（故障测试用例显式标记为「故障测试」） */
  sheet_name?: string
}

/** 手动添加的额外头文件扫描路径校验结果（单条路径） */
export interface IntegrationHeaderScanPathResult {
  path: string
  /** 该扫描目录下识别到的头文件数量 */
  header_count: number
  /** 非空表示路径无效（不存在 / 无权限） */
  error: string
}

/** 手动添加的额外头文件扫描路径校验结果 */
export interface IntegrationHeaderScanResult {
  paths: IntegrationHeaderScanPathResult[]
  valid_paths: string[]
  header_count: number
}

/** 集成测试用例：所选源文件视为一个集成测试套件，直接生成到测试目录根 */
export interface IntegrationTestScaffoldResult {
  test_directory: string
  /** 测试目录根下的 AI 提示词，相对测试目录根 */
  prompt_file: string
  source_directory: string
  suite_name: string
  directory_count: number
  /** 参与集成的源文件总数 */
  file_count: number
  /** 参与集成的源文件（相对源码目录） */
  files: string[]
  /** 本次生成是否开启了头文件复制 */
  copy_headers?: boolean
  /** 随套件复制的头文件数量（同主文件名头文件 + #include 命中的源码目录 / 额外扫描路径头文件） */
  header_count?: number
  /** 其中来自手动添加的额外扫描路径的头文件数量 */
  extra_header_count?: number
  /** 本次实际使用的额外头文件扫描路径（已解析去重） */
  header_scan_paths?: string[]
  /** mirror 下已复制的源文件 / 头文件（相对测试目录根，保留源码相对路径；外部头文件位于 mirror/extra_headers/ 下） */
  mirror_files: string[]
  test_file: string
  makefile: string
  stubs_directory: string
  /** 测试输出产物目录（gtest XML / 日志），相对测试目录根 */
  doc_directory: string
  script: string
  tools_directory: string
  tools_copied: boolean
  tools_file_count: number
  created_files: string[]
  skipped_files: string[]
}
