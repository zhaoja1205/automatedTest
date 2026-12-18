/**
 * 生成测试用例 — 第四步：功能测试生成配置。
 *
 * 全部功能测试用例以「浏览器标签页」的方式组织：
 * - 内置预设标签：raw图 / YUV图 / ro / 内参 / dl el / 起流测试，可切换，也可通过 ×
 *   关闭；关闭后不参与本次生成，点击 + 可从已关闭的预设中重新打开；
 * - 预设与自定义用例使用同一套可编辑字段（描述 / 前置条件 / 步骤 / 预期 /
 *   优先级 / 生成用例的掩码），预设可一键恢复默认模板；
 *   每条用例通过 -m 掩码配置要生成用例的相机，默认是每台已启用相机各一个
 *   单相机掩码，用户可自行添加组合多台相机的掩码；
 * - 点击标签栏末尾的 + ：存在已关闭的预设时弹出选择列表，否则直接新增
 *   自定义用例标签；自定义标签可通过 × 关闭；
 * - 所有文本字段都支持 {config} / {mask} / {sensorid} 等占位符，
 *   生成时按相机属性自动替换。
 * 若已在「Sensors 配置」步骤添加 sensor 配置，会按 Sensor 名称匹配相机，
 * 匹配结果可用于模板中的分辨率 / 帧率等占位符。
 */
import { useEffect, useRef, useState } from 'react'
import {
  Alert,
  Button,
  Checkbox,
  Col,
  Descriptions,
  Divider,
  Empty,
  Input,
  Modal,
  Row,
  Select,
  Space,
  Tabs,
  Tag,
  Tooltip,
  Typography,
} from 'antd'
import {
  buildCaseTemplateContext,
  buildMaskForRows,
  CASE_TEMPLATE_PLACEHOLDERS,
  defaultTemplateMasks,
  isCustomCaseTemplateUsable,
  platformMaskGroupCount,
  presetCaseEditOf,
  renderCaseTemplate,
  orderedFunctionalTabs,
  rowsForMask,
  templateMasks,
} from '../../utils/casegen/functionalCases'
import { findSensorConfig, formatSensorSummary } from '../../utils/casegen/sensors'
import {
  PRESET_CASE_KEYS,
  TEST_TYPE_CUSTOM,
  TEST_TYPE_DL_EL,
  TEST_TYPE_INTRINSIC,
  TEST_TYPE_LIGHTING,
  TEST_TYPE_RO,
  TEST_TYPE_STREAM,
  TEST_TYPE_YUV,
} from '../../types/casegen'
import type {
  CustomCaseTemplate,
  FunctionalTestOptions,
  FunctionalTestSelection,
  PresetCaseEdit,
  PresetCaseKey,
  PlatformConfig,
  SensorConfig,
} from '../../types/casegen'

const { Text } = Typography

interface PresetTab {
  key: PresetCaseKey
  label: string
  tagText: string
  tagColor: string
  description: string
}

/** 内置预设标签：相当于自定义用例中的预置模板，点击标签切换配置 */
const PRESET_TABS: PresetTab[] = [
  {
    key: 'lighting',
    label: TEST_TYPE_LIGHTING,
    tagText: '生成 .raw',
    tagColor: 'blue',
    description: '命令使用 -R 输出 RAW 并关闭 ISP0/1/2，起流后输入 gc 触发出帧。',
  },
  {
    key: 'yuv',
    label: TEST_TYPE_YUV,
    tagText: '生成 .yuv',
    tagColor: 'purple',
    description: '命令默认启用 ISP0、关闭 ISP1/2 输出 YUV，起流后输入 gc 触发出帧。',
  },
  {
    key: 'ro',
    label: TEST_TYPE_RO,
    tagText: '读取 readout',
    tagColor: 'cyan',
    description: '起流后输入 gc 触发出帧，再输入 ro 读取 readout 信息。',
  },
  {
    key: 'intrinsic',
    label: TEST_TYPE_INTRINSIC,
    tagText: '读取内参（CRC 校验）',
    tagColor: 'magenta',
    description: '通过 -e 读取模组内参（寄存器内容）并校验 CRC，-r 4 表示运行 4 秒后自动退出。',
  },
  {
    key: 'dl_el',
    label: TEST_TYPE_DL_EL,
    tagText: 'dl el 热插拔验证',
    tagColor: 'volcano',
    description:
      '起流后输入 gc 触发出帧，再输入 dl 关闭链路、输入 el 恢复链路，验证帧率降为 0 后恢复。',
  },
  {
    key: 'stream',
    label: TEST_TYPE_STREAM,
    tagText: '验证正常起流与帧率',
    tagColor: 'green',
    description:
      '在板端终端使用 sudo 执行起流命令，验证能够正常起流且帧率稳定在 30FPS。',
  },
]

const isPresetKey = (key: string): key is PresetCaseKey =>
  (PRESET_CASE_KEYS as readonly string[]).includes(key)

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

/** 标签页左上角的状态圆点：启用为绿色 / 自定义为橙色，禁用为灰色 */
const tabDotStyle = (
  enabled: boolean,
  activeColor = '#52c41a',
): React.CSSProperties => ({
  display: 'inline-block',
  width: 6,
  height: 6,
  borderRadius: 3,
  background: enabled ? activeColor : '#d9d9d9',
})

/** 新建自定义用例标签时填写的默认内容，用于展示常用占位符的用法 */
const createDefaultCustomCase = (): CustomCaseTemplate => ({
  id: `custom-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
  test_type: TEST_TYPE_CUSTOM,
  description: '验证 group{group} linkindex{link_index}: {module} 的自定义测试情况',
  prerequisites: '1、模组 {module} 已正确连接\n2、板端已上电，驱动已加载',
  steps: [
    '1、输入命令：./nvsipl_camera -c {config} -m "{mask}" -R -0 -1 -2 -s -f ./picture/ --skipFrames 10 --writeFrames 1 -Z',
    '2、输入gc {sensorid}',
  ].join('\n'),
  expected: '1、执行命令无报错\n2、结果符合预期',
  priority: 'P1',
  enabled: true,
})

/** 在测试步骤末尾追加占位符 */
const appendPlaceholderText = (steps: string, placeholder: string): string => {
  const current = steps || ''
  const separator = current && !current.endsWith('\n') ? '\n' : ''
  return `${current}${separator}${placeholder}`
}

interface Props {
  visible: boolean
  platform: PlatformConfig | null
  options: FunctionalTestOptions
  onOptionsChange: (options: FunctionalTestOptions) => void
  selection: FunctionalTestSelection
  onSelectionChange: (selection: FunctionalTestSelection) => void
  onGenerate: () => void
  /** 已添加的 sensor 配置（可为空） */
  sensors?: SensorConfig[]
}

export default function FunctionalGenStep({
  visible,
  platform,
  options,
  onOptionsChange,
  selection,
  onSelectionChange,
  onGenerate,
  sensors,
}: Props) {
  /** 当前激活的标签页，默认选中 raw图预设 */
  const [activeCaseTab, setActiveCaseTab] = useState<string>('lighting')
  /** 点击 + 时若存在已关闭的预设，弹出选择框 */
  const [presetPickerOpen, setPresetPickerOpen] = useState(false)
  /** 拖拽中的标签（只保存尺寸信息，位置通过 ref 直接改 DOM，避免跟随鼠标时整页重渲染） */
  const [dragTab, setDragTab] = useState<{
    key: string
    width: number
    height: number
  } | null>(null)
  /** 浮动标签元素 */
  const dragGhostRef = useRef<HTMLDivElement>(null)
  /** 标签栏容器，用于查询标签元素位置 */
  const tabsWrapperRef = useRef<HTMLDivElement>(null)
  /** 拖拽会话（保存在 ref 中供全局 pointer 事件读取） */
  const dragSessionRef = useRef<{
    key: string
    startX: number
    startY: number
    offsetX: number
    offsetY: number
    width: number
    height: number
    started: boolean
    rects: Array<{
      key: string
      left: number
      right: number
      top: number
      bottom: number
    }>
    needsRelayout: boolean
  } | null>(null)
  /** 拖拽结束后抑制随之而来的 click，避免误触发标签切换 */
  const suppressTabClickRef = useRef(false)
  /** 待执行的排帧回调（合并同一帧内的多次 pointermove） */
  const frameRef = useRef<number | null>(null)
  /** 最近一次鼠标位置 */
  const latestPointerRef = useRef<{ x: number; y: number } | null>(null)

  const enabledCameraEntries = (platform?.topology ?? [])
    .map((row, index) => ({ row, index }))
    .filter(({ row }) => row.enabled !== false)
  const enabledCameras = enabledCameraEntries.map(({ row }) => row)
  const maskGroupCount = platformMaskGroupCount(platform)
  /** 默认掩码：每台已启用相机各一个单相机掩码 */
  const defaultMasks = defaultTemplateMasks(enabledCameraEntries, maskGroupCount)
  const defaultMaskOptions = defaultMasks.map((mask) => ({
    value: mask,
    label: mask,
  }))

  // 已关闭的预设标签：不显示、不参与生成；+ 可重新打开
  const closedPresets = options.closed_presets ?? []
  const visiblePresetTabs = PRESET_TABS.filter(
    (preset) => !closedPresets.includes(preset.key),
  )
  const closedPresetTabs = PRESET_TABS.filter((preset) =>
    closedPresets.includes(preset.key),
  )

  /** 取内置预设的有效可编辑内容（用户编辑优先，否则使用默认模板） */
  const effectivePresetEdit = (key: PresetCaseKey): PresetCaseEdit => ({
    ...presetCaseEditOf(key),
    ...(options.preset_cases?.[key] ?? {}),
  })

  // 预设用例条数：仅统计未关闭且已启用的类型，每个掩码各生成一条
  const presetCaseCount = PRESET_CASE_KEYS.reduce((total, key) => {
    if (!selection[key] || closedPresets.includes(key)) return total
    const edit = effectivePresetEdit(key)
    return total + templateMasks(edit.masks, enabledCameraEntries, maskGroupCount).length
  }, 0)

  const enabledPresetTypes = PRESET_CASE_KEYS.filter(
    (key) => selection[key] && !closedPresets.includes(key),
  ).length

  // 自定义用例：仅统计「参与本次生成」且内容有效的模板
  const customTemplates = options.custom_cases ?? []
  const usableCustomTemplates = customTemplates.filter(
    (template) => template.enabled !== false && isCustomCaseTemplateUsable(template),
  )
  const selectedTypes =
    enabledPresetTypes + (usableCustomTemplates.length > 0 ? 1 : 0)
  const customCaseCount = usableCustomTemplates.reduce(
    (total, template) =>
      total + templateMasks(template.masks, enabledCameraEntries, maskGroupCount).length,
    0,
  )
  const caseCount = presetCaseCount + customCaseCount

  const platformSensors = platform
    ? Array.from(new Set(enabledCameras.map((row) => row.sensor).filter(Boolean)))
    : []
  const matchedSensors = platformSensors.map((name) => ({
    name,
    config: findSensorConfig(sensors, name),
  }))
  const matchedCount = matchedSensors.filter((item) => item.config).length

  // 标签页顺序：按用户拖拽保存的 tab_order 排列，未列出的预设在前、自定义用例在后
  // 与生成用例时的顺序保持一致（orderedFunctionalTabs）
  const orderedTabKeys = orderedFunctionalTabs(options)
  const visibleTabKeys = orderedTabKeys
  const visibleTabKeySignature = visibleTabKeys.join('|')
  useEffect(() => {
    if (visibleTabKeys.length === 0) {
      if (activeCaseTab !== '') setActiveCaseTab('')
      return
    }
    if (!visibleTabKeys.includes(activeCaseTab)) {
      setActiveCaseTab(visibleTabKeys[0])
    }
  }, [activeCaseTab, visibleTabKeySignature])

  /** 更新自定义用例模板列表 */
  const setCustomTemplates = (next: CustomCaseTemplate[]) => {
    onOptionsChange({ ...options, custom_cases: next })
  }

  /** 新增一条自定义用例标签，并切换到该标签 */
  const addCustomTemplate = () => {
    const template = createDefaultCustomCase()
    setCustomTemplates([...customTemplates, template])
    setActiveCaseTab(template.id)
  }

  /** 修改单条自定义模板字段 */
  const updateCustomTemplate = (id: string, patch: Partial<CustomCaseTemplate>) => {
    setCustomTemplates(
      customTemplates.map((template) =>
        template.id === id ? { ...template, ...patch } : template,
      ),
    )
  }

  /** 删除单条自定义模板（浏览器式标签的 × / 关闭操作） */
  const removeCustomTemplate = (id: string) => {
    setCustomTemplates(customTemplates.filter((template) => template.id !== id))
  }

  /** 拖拽上下文，供全局 pointer 事件读取最新的顺序与回调 */
  const dragContextRef = useRef({ options, onOptionsChange, orderedTabKeys })
  dragContextRef.current = { options, onOptionsChange, orderedTabKeys }

  /** 读取当前标签行布局（拖拽开始时缓存，换位后重新测量） */
  const readTabLayout = () => {
    const wrapper = tabsWrapperRef.current
    if (!wrapper) return []
    return Array.from(
      wrapper.querySelectorAll<HTMLElement>('.ant-tabs-tab[data-node-key]'),
    ).map((el) => {
      const rect = el.getBoundingClientRect()
      return {
        key: el.getAttribute('data-node-key') ?? '',
        left: rect.left,
        right: rect.right,
        top: rect.top,
        bottom: rect.bottom,
      }
    })
  }

  /** 根据鼠标位置把拖拽标签插入到所在行的对应位置 */
  const reorderTabByPointer = (pointerX: number, pointerY: number) => {
    const session = dragSessionRef.current
    if (!session) return
    const tabRects = session.rects
    if (tabRects.length === 0) return

    // 按行分组（标签多时可能换行），取鼠标所在行或距离最近的一行
    const rows = new Map<number, typeof tabRects>()
    tabRects.forEach((rect) => {
      const top = Math.round(rect.top)
      const list = rows.get(top)
      if (list) list.push(rect)
      else rows.set(top, [rect])
    })
    let rowTabs: typeof tabRects = []
    let bestDistance = Infinity
    rows.forEach((list) => {
      const top = Math.min(...list.map((rect) => rect.top))
      const bottom = Math.max(...list.map((rect) => rect.bottom))
      const centerY = (top + bottom) / 2
      const distance =
        pointerY >= top && pointerY <= bottom ? 0 : Math.abs(pointerY - centerY)
      if (distance < bestDistance) {
        bestDistance = distance
        rowTabs = list
      }
    })
    if (rowTabs.length === 0) return

    const others = rowTabs.filter((rect) => rect.key !== session.key)
    // 找到第一个中心点在鼠标右侧的标签，把拖拽标签插到它前面
    const beforeRect = others.find(
      (rect) => pointerX < (rect.left + rect.right) / 2,
    )
    const lastOthersKey = others[others.length - 1]?.key ?? null

    const ctx = dragContextRef.current
    const next = ctx.orderedTabKeys.filter((key) => key !== session.key)
    const insertAt = beforeRect
      ? next.indexOf(beforeRect.key)
      : lastOthersKey
        ? next.indexOf(lastOthersKey) + 1
        : next.length
    if (insertAt < 0) return
    next.splice(insertAt, 0, session.key)
    if (next.join('|') === ctx.orderedTabKeys.join('|')) return
    ctx.onOptionsChange({ ...ctx.options, tab_order: next })
    // 换位后 DOM 布局会变化，下一帧重新测量
    session.needsRelayout = true
  }

  // 全局监听拖拽移动与结束：浮动标签通过 DOM 直接跟随鼠标（每帧最多更新一次），
  // 经过其他标签中点时实时换位
  useEffect(() => {
    const updateGhost = (x: number, y: number) => {
      const session = dragSessionRef.current
      const ghost = dragGhostRef.current
      if (!session || !ghost) return
      ghost.style.transform = `translate3d(${x - session.offsetX}px, ${
        y - session.offsetY
      }px, 0)`
    }
    const flushFrame = () => {
      frameRef.current = null
      const session = dragSessionRef.current
      if (!session) return
      const pointer = latestPointerRef.current
      const ghost = dragGhostRef.current
      if (pointer && ghost) {
        ghost.style.transform = `translate3d(${pointer.x - session.offsetX}px, ${
          pointer.y - session.offsetY
        }px, 0)`
      }
      if (session.needsRelayout) {
        session.rects = readTabLayout()
        session.needsRelayout = false
      }
      if (pointer) reorderTabByPointer(pointer.x, pointer.y)
    }
    const scheduleFrame = () => {
      if (frameRef.current !== null) return
      frameRef.current = window.requestAnimationFrame(flushFrame)
    }
    const tabElementOf = (key: string): HTMLElement | null => {
      const wrapper = tabsWrapperRef.current
      if (!wrapper) return null
      const escaped = window.CSS?.escape ? window.CSS.escape(key) : key
      return wrapper.querySelector<HTMLElement>(
        `.ant-tabs-tab[data-node-key="${escaped}"]`,
      )
    }
    const finishDrag = () => {
      const session = dragSessionRef.current
      if (!session) return
      if (frameRef.current !== null) {
        window.cancelAnimationFrame(frameRef.current)
        frameRef.current = null
      }
      const tabEl = tabElementOf(session.key)
      if (tabEl) tabEl.style.opacity = ''
      if (session.started) {
        document.body.style.userSelect = ''
        document.body.style.cursor = ''
        suppressTabClickRef.current = true
        window.setTimeout(() => {
          suppressTabClickRef.current = false
        }, 0)
      }
      dragSessionRef.current = null
      latestPointerRef.current = null
      setDragTab(null)
    }
    const handlePointerMove = (e: PointerEvent) => {
      const session = dragSessionRef.current
      if (!session) return
      if (!session.started) {
        const dx = e.clientX - session.startX
        const dy = e.clientY - session.startY
        if (Math.hypot(dx, dy) < 4) return
        session.started = true
        document.body.style.userSelect = 'none'
        document.body.style.cursor = 'grabbing'
        const tabEl = tabElementOf(session.key)
        if (tabEl) tabEl.style.opacity = '0.4'
        session.rects = readTabLayout()
        setDragTab({ key: session.key, width: session.width, height: session.height })
      }
      latestPointerRef.current = { x: e.clientX, y: e.clientY }
      // 先直接更新一次，保证跟手；再排帧做换位判断
      updateGhost(e.clientX, e.clientY)
      scheduleFrame()
    }
    const handlePointerUp = () => finishDrag()
    window.addEventListener('pointermove', handlePointerMove)
    window.addEventListener('pointerup', handlePointerUp)
    window.addEventListener('pointercancel', handlePointerUp)
    return () => {
      window.removeEventListener('pointermove', handlePointerMove)
      window.removeEventListener('pointerup', handlePointerUp)
      window.removeEventListener('pointercancel', handlePointerUp)
      if (frameRef.current !== null) window.cancelAnimationFrame(frameRef.current)
    }
  }, [])

  /** 在标签标题上按下鼠标开始拖拽（移动超过阈值才进入拖拽，不影响普通点击切换） */
  const handleTabPointerDown = (key: string, e: React.PointerEvent<HTMLSpanElement>) => {
    if (e.button !== 0) return
    const tabEl = e.currentTarget.closest<HTMLElement>('.ant-tabs-tab')
    const rect = (tabEl ?? e.currentTarget).getBoundingClientRect()
    dragSessionRef.current = {
      key,
      startX: e.clientX,
      startY: e.clientY,
      offsetX: e.clientX - rect.left,
      offsetY: e.clientY - rect.top,
      width: rect.width,
      height: rect.height,
      started: false,
      rects: [],
      needsRelayout: false,
    }
  }

  /** 可拖拽的标签标题：按下后由浮动标签整体跟随鼠标，实时调整标签顺序 */
  const draggableTabLabel = (key: string, label: React.ReactNode) => (
    <span
      onPointerDown={(e) => handleTabPointerDown(key, e)}
      onClickCapture={(e) => {
        if (suppressTabClickRef.current) {
          e.preventDefault()
          e.stopPropagation()
        }
      }}
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        cursor: 'grab',
        userSelect: 'none',
        touchAction: 'none',
      }}
      title="拖动可调整标签顺序"
    >
      {label}
    </span>
  )

  /** 关闭内置预设标签：仅隐藏，不修改启用状态与编辑内容 */
  const closePresetTab = (key: PresetCaseKey) => {
    if (closedPresets.includes(key)) return
    onOptionsChange({ ...options, closed_presets: [...closedPresets, key] })
  }

  /** 重新打开内置预设标签，并切换到该标签 */
  const reopenPresetTab = (key: PresetCaseKey) => {
    onOptionsChange({
      ...options,
      closed_presets: closedPresets.filter((item) => item !== key),
    })
    setActiveCaseTab(key)
    setPresetPickerOpen(false)
  }

  /** 点击标签栏 +：存在已关闭预设时弹出选择框，否则直接新增自定义用例 */
  const handleAddTab = () => {
    if (closedPresets.length === 0) {
      addCustomTemplate()
      return
    }
    setPresetPickerOpen(true)
  }

  /** 修改内置预设字段；首次修改时保存一份完整可编辑内容 */
  const updatePresetTemplate = (
    key: PresetCaseKey,
    patch: Partial<PresetCaseEdit>,
  ) => {
    const current = effectivePresetEdit(key)
    onOptionsChange({
      ...options,
      preset_cases: {
        ...options.preset_cases,
        [key]: { ...current, ...patch },
      },
    })
  }

  /** 恢复内置预设的默认模板 */
  const resetPresetTemplate = (key: PresetCaseKey) => {
    const next = { ...options.preset_cases }
    delete next[key]
    onOptionsChange({ ...options, preset_cases: next })
  }

  /** 标签栏的 + 新增 / × 关闭 */
  const handleTabEdit = (
    targetKey: React.MouseEvent | React.KeyboardEvent | string,
    action: 'add' | 'remove',
  ) => {
    if (action === 'add') {
      handleAddTab()
      return
    }
    if (typeof targetKey !== 'string') return
    if (isPresetKey(targetKey)) {
      closePresetTab(targetKey)
    } else {
      removeCustomTemplate(targetKey)
    }
  }

  /** 标签页标题：状态圆点 + 名称，禁用时置灰 */
  const presetTabLabel = (preset: PresetTab) => (
    <Space size={6}>
      <span style={tabDotStyle(selection[preset.key])} />
      <span style={{ color: selection[preset.key] ? undefined : 'rgba(0, 0, 0, 0.45)' }}>
        {preset.label}
      </span>
    </Space>
  )

  const customTabLabel = (template: CustomCaseTemplate, index: number) => (
    <Space size={6}>
      <span style={tabDotStyle(template.enabled !== false, '#fa8c16')} />
      <span
        style={{
          color: template.enabled !== false ? undefined : 'rgba(0, 0, 0, 0.45)',
        }}
      >
        {template.test_type?.trim() || `自定义用例 ${index + 1}`}
      </span>
    </Space>
  )

  /**
   * 预设与自定义用例共用的可编辑字段。
   *
   * testTypeField 用于自定义用例插入「测试类型」输入框；预设的测试类型固定，
   * 不传该字段。
   */
  const renderEditableCaseFields = (
    fields: PresetCaseEdit,
    onChange: (patch: Partial<PresetCaseEdit>) => void,
    testTypeField?: React.ReactNode,
  ) => (
    <Space direction="vertical" size={10} style={{ width: '100%' }}>
      <Row gutter={12}>
        {testTypeField && (
          <Col xs={24} md={8}>
            {testTypeField}
          </Col>
        )}
        <Col xs={12} md={6}>
          <Text type="secondary">优先级</Text>
          <Input
            value={fields.priority}
            onChange={(e) => onChange({ priority: e.target.value })}
            placeholder="P1"
          />
        </Col>
      </Row>

      <div>
        <Text type="secondary">生成用例的掩码（-m，默认每台已启用相机一个单相机掩码，可直接输入掩码后回车添加）</Text>
        {(() => {
          const effectiveMasks = templateMasks(fields.masks, enabledCameraEntries, maskGroupCount)
          return (
            <>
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
                  onChange({ masks: sameAsDefault ? undefined : cleaned })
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
                    onClick={() => onChange({ masks: [] })}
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
                      onChange({ masks: sameAsDefault ? undefined : nextMasks })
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
                        onChange({ masks: sameAsDefault ? undefined : nextMasks })
                      }
                    }}
                  >
                    全体相机
                  </Button>
                </Space>
                {effectiveMasks.length === 0 && (
                  <div style={{ marginTop: 4 }}>
                    <Text type="danger" style={{ fontSize: 12 }}>
                      未配置任何掩码，该用例不会生成
                    </Text>
                  </div>
                )}
              </div>
            </>
          )
        })()}
      </div>

      <div>
        <Text type="secondary">用例描述</Text>
        <Input.TextArea
          autoSize={{ minRows: 2, maxRows: 4 }}
          value={fields.description}
          onChange={(e) => onChange({ description: e.target.value })}
        />
      </div>

      <div>
        <Text type="secondary">前置条件</Text>
        <Input.TextArea
          autoSize={{ minRows: 2, maxRows: 4 }}
          value={fields.prerequisites}
          onChange={(e) => onChange({ prerequisites: e.target.value })}
        />
      </div>

      <div>
        <Text type="secondary">测试步骤（支持占位符）</Text>
        <Input.TextArea
          autoSize={{ minRows: 4, maxRows: 12 }}
          value={fields.steps}
          onChange={(e) => onChange({ steps: e.target.value })}
          style={{ fontFamily: 'monospace' }}
        />
        <div style={{ marginTop: 6 }}>
          <Text type="secondary" style={{ fontSize: 12 }}>
            点击占位符追加到测试步骤末尾：
          </Text>
          <div style={{ marginTop: 4 }}>
            <Space wrap size={[4, 4]}>
              {CASE_TEMPLATE_PLACEHOLDERS.map((item) => (
                <Tooltip key={item.key} title={item.label}>
                  <Tag
                    color="geekblue"
                    style={{ cursor: 'pointer', marginInlineEnd: 0, fontSize: 12 }}
                    onClick={() =>
                      onChange({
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
          onChange={(e) => onChange({ expected: e.target.value })}
        />
      </div>

      {(() => {
        const masks = templateMasks(fields.masks, enabledCameraEntries, maskGroupCount)
        const previewMask = masks[0]
        const previewRows = previewMask
          ? rowsForMask(previewMask, enabledCameraEntries, maskGroupCount)
          : []
        const previewEntry = previewRows[0] ?? enabledCameraEntries[0]
        if (!platform || !previewEntry) return null
        const previewContext = buildCaseTemplateContext(
          platform,
          previewEntry.row,
          sensors,
          maskGroupCount,
          previewMask,
        )
        if (previewRows.length > 1) {
          previewContext.group = previewRows.map(({ row }) => row.group).join('+')
          previewContext.module = previewRows.map(({ row }) => row.module || '-').join('+')
        }
        return (
          <div>
            <Text type="secondary" style={{ fontSize: 12 }}>
              测试步骤预览（{previewMask ? `掩码 ${previewMask} · ` : ''}
              {previewEntry.row.group}: {previewEntry.row.link_index}: {previewEntry.row.module}）
            </Text>
            <pre style={codeStyle}>{renderCaseTemplate(fields.steps, previewContext)}</pre>
          </div>
        )
      })()}
    </Space>
  )

  /** 预设标签面板：与自定义用例使用同一套可编辑字段 */
  const renderPresetPanel = (key: PresetCaseKey) => {
    const preset = PRESET_TABS.find((item) => item.key === key)!
    const fields = effectivePresetEdit(key)
    const edited = Boolean(options.preset_cases?.[key])
    return (
      <Space direction="vertical" size={12} style={{ width: '100%' }}>
        <Space wrap align="center">
          <Checkbox
            checked={selection[key]}
            onChange={(e) =>
              onSelectionChange({ ...selection, [key]: e.target.checked })
            }
          >
            参与本次生成
          </Checkbox>
          <Text type="secondary">测试类型：</Text>
          <Tag color={preset.tagColor}>{preset.label}</Tag>
          <Tag color={preset.tagColor}>{preset.tagText}</Tag>
          {edited && (
            <Button size="small" onClick={() => resetPresetTemplate(key)}>
              恢复默认
            </Button>
          )}
        </Space>
        <Text type="secondary" style={{ fontSize: 12 }}>
          {preset.description}
        </Text>


        {renderEditableCaseFields(fields, (patch) => updatePresetTemplate(key, patch))}
      </Space>
    )
  }

  /** 自定义用例标签面板：与预设共用同一套可编辑字段 */
  const renderCustomPanel = (template: CustomCaseTemplate) => (
    <Space direction="vertical" size={10} style={{ width: '100%' }}>
      <Space wrap align="center">
        <Checkbox
          checked={template.enabled !== false}
          onChange={(e) =>
            updateCustomTemplate(template.id, { enabled: e.target.checked })
          }
        >
          参与本次生成
        </Checkbox>
        <Text type="secondary" style={{ fontSize: 12 }}>
          在描述 / 前置条件 / 测试步骤 / 预期结果中可使用
          {` {config} {mask} {sensorid} `}
          等占位符，生成时按相机自动替换；点击标签上的 × 可移除该用例。
        </Text>
      </Space>

      {template.enabled !== false && !isCustomCaseTemplateUsable(template) && (
        <Text type="danger" style={{ fontSize: 12 }}>
          请填写描述 / 测试步骤 / 预期结果之一，否则该标签不会生成用例。
        </Text>
      )}

      {renderEditableCaseFields(
        template,
        (patch) => updateCustomTemplate(template.id, patch),
        (
          <>
            <Text type="secondary">测试类型</Text>
            <Input
              value={template.test_type}
              onChange={(e) =>
                updateCustomTemplate(template.id, { test_type: e.target.value })
              }
              placeholder={TEST_TYPE_CUSTOM}
            />
          </>
        ),
      )}
    </Space>
  )

  /** 标签页列表：按拖拽后的顺序排列预设与自定义用例，均可通过 × 关闭 */
  const caseTabItems = orderedTabKeys.flatMap((key) => {
    if (isPresetKey(key)) {
      const preset = visiblePresetTabs.find((item) => item.key === key)
      if (!preset) return []
      return [
        {
          key: preset.key,
          label: draggableTabLabel(preset.key, presetTabLabel(preset)),
          closable: true,
          children: renderPresetPanel(preset.key),
        },
      ]
    }
    const template = customTemplates.find((item) => item.id === key)
    if (!template) return []
    const index = customTemplates.findIndex((item) => item.id === key)
    return [
      {
        key: template.id,
        label: draggableTabLabel(template.id, customTabLabel(template, index)),
        closable: true,
        children: renderCustomPanel(template),
      },
    ]
  })

  return (
    <div style={{ display: visible ? undefined : 'none' }}>
      {dragTab && (
        <div
          ref={dragGhostRef}
          style={{
            position: 'fixed',
            left: 0,
            top: 0,
            width: dragTab.width,
            height: dragTab.height,
            display: 'flex',
            alignItems: 'center',
            padding: '0 12px',
            background: '#fff',
            border: '1px solid #1677ff',
            borderRadius: 8,
            boxShadow: '0 6px 16px rgba(0, 0, 0, 0.18)',
            pointerEvents: 'none',
            zIndex: 1100,
            boxSizing: 'border-box',
            cursor: 'grabbing',
            whiteSpace: 'nowrap',
          }}
        >
          {isPresetKey(dragTab.key)
            ? (() => {
                const preset = PRESET_TABS.find((item) => item.key === dragTab.key)
                return preset ? presetTabLabel(preset) : null
              })()
            : (() => {
                const index = customTemplates.findIndex((item) => item.id === dragTab.key)
                const template = index >= 0 ? customTemplates[index] : null
                return template ? customTabLabel(template, index) : null
              })()}
        </div>
      )}
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="功能测试：标签页切换测试类型，+ 新增自定义用例或重新打开已关闭的预设"
        description="内置预设（raw图 / YUV图 / ro / 内参 / dl el / 起流测试）与自定义用例统一以标签页组织，均可直接编辑描述 / 前置条件 / 测试步骤 / 预期结果，预设可一键恢复默认模板。点击 × 可关闭任意标签；关闭的预设不参与本次生成，点击标签栏末尾的 + 时，若存在已关闭的预设会弹出选择列表，没有任何已关闭预设时直接新增自定义用例。文本支持 {config}、{mask}、{sensorid} 等占位符，生成时按相机自动替换。每条用例可通过「生成用例的掩码」配置参与生成的相机：默认是每台已启用相机各一个单相机掩码，也可自行添加组合多台相机的掩码。"
      />

      {!platform ? (
        <Empty description="请先在「平台配置」步骤选择平台配置" style={{ padding: '32px 0' }} />
      ) : (
        <>
          <Descriptions size="small" column={3} bordered style={{ marginBottom: 16 }}>
            <Descriptions.Item label="平台配置">
              <Text code>{platform.name}</Text>
            </Descriptions.Item>
            <Descriptions.Item label="Group 数">{platform.group_count}</Descriptions.Item>
            <Descriptions.Item label="相机数">{enabledCameras.length}（已启用）</Descriptions.Item>
            <Descriptions.Item label="Sensor 配置" span={3}>
              {matchedSensors.length === 0 ? (
                <Text type="secondary">平台中没有相机</Text>
              ) : (
                <Space wrap size={4}>
                  {matchedSensors.map((item) =>
                    item.config ? (
                      <Tooltip key={item.name} title={formatSensorSummary(item.config)}>
                        <Tag color="green">{item.name} 已配置</Tag>
                      </Tooltip>
                    ) : (
                      <Tag key={item.name}>{item.name} 未配置</Tag>
                    ),
                  )}
                </Space>
              )}
              <div style={{ marginTop: 4 }}>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  {sensors && sensors.length > 0
                    ? `已匹配 ${matchedCount}/${matchedSensors.length} 种 sensor，模板中的分辨率 / 帧率等占位符会按匹配到的 sensor 取值。`
                    : '未添加 sensor 配置（可在「Sensors 配置」步骤添加），模板中的分辨率 / 帧率等占位符将为空。'}
                </Text>
              </div>
            </Descriptions.Item>
          </Descriptions>

          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            <div>
              <Text type="secondary" style={{ fontSize: 12 }}>
                点击标签切换测试类型；预设与自定义用例的字段均可编辑，任意标签都可通过 × 关闭；拖动标签可调整标签顺序。关闭的预设不参与本次生成，+ 会优先列出已关闭的预设供重新打开；没有任何已关闭预设时直接新增自定义用例。
              </Text>
            </div>

            <div ref={tabsWrapperRef}>
              <Tabs
                type="editable-card"
                activeKey={activeCaseTab}
                onChange={setActiveCaseTab}
                onEdit={handleTabEdit}
                items={caseTabItems}
                hideAdd={false}
                style={{ width: '100%' }}
              />
            </div>

            <Modal
              title="重新打开预设标签"
              open={presetPickerOpen}
              onCancel={() => setPresetPickerOpen(false)}
              footer={null}
              width={440}
            >
              <Text type="secondary" style={{ fontSize: 12 }}>
                关闭的预设不参与本次生成；重新打开后会恢复原有的启用状态与编辑内容。
              </Text>
              <Space direction="vertical" size={8} style={{ width: '100%', marginTop: 12 }}>
                {closedPresetTabs.map((preset) => (
                  <Button
                    key={preset.key}
                    block
                    onClick={() => reopenPresetTab(preset.key)}
                    style={{
                      height: 'auto',
                      padding: '8px 12px',
                      display: 'flex',
                      justifyContent: 'flex-start',
                    }}
                  >
                    <Space size={8} wrap>
                      <span style={tabDotStyle(selection[preset.key])} />
                      <Tag color={preset.tagColor} style={{ marginInlineEnd: 0 }}>
                        {preset.label}
                      </Tag>
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        {preset.tagText}
                      </Text>
                      {selection[preset.key] && <Tag color="green">已启用</Tag>}
                    </Space>
                  </Button>
                ))}
              </Space>
              <Divider style={{ margin: '12px 0' }} />
              <Button
                block
                onClick={() => {
                  setPresetPickerOpen(false)
                  addCustomTemplate()
                }}
              >
                + 新增自定义用例
              </Button>
            </Modal>

            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                gap: 12,
              }}
            >
              <Text type="secondary">
                {selectedTypes === 0
                  ? '请至少启用一种测试类型或填写一条自定义用例'
                  : `将生成 ${caseCount} 条用例`}
              </Text>
              <Button type="primary" disabled={selectedTypes === 0} onClick={onGenerate}>
                生成用例
              </Button>
            </div>
          </Space>
        </>
      )}
    </div>
  )
}
