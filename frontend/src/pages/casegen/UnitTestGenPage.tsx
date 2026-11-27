/**
 * 单元测试用例 — 页面。
 *
 * 流程：输入被测源码目录 → 后端识别代码文件并展示文件树 → 勾选被测文件
 *      → 调用 AI 按「固定类别 → 器件 → 文件」三级划分 Module → 手动调整。
 * 待实现：按划分结果生成单元测试用例、预览与导出。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Key } from 'react'
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Dropdown,
  Empty,
  Input,
  Popconfirm,
  Select,
  Space,
  Tag,
  Tree,
  Typography,
  message,
} from 'antd'
import type { MenuProps, TreeDataNode } from 'antd'
import {
  DeleteOutlined,
  FileOutlined,
  FolderOpenOutlined,
  FolderOutlined,
  PlusOutlined,
  RobotOutlined,
  ScanOutlined,
  SearchOutlined,
  SwapOutlined,
} from '@ant-design/icons'
import { isAxiosError } from 'axios'
import { divideUnitModules, scanSourceDirectory } from '../../api/casegenApi'
import type {
  SourceCodeFile,
  SourceScanResult,
  UnitModuleDivisionResult,
} from '../../types/casegen'
import { UNIT_MODULE_CATEGORIES } from '../../types/casegen'

const { Title, Paragraph, Text } = Typography

/** 扫描返回的代码文件上限，与后端 _MAX_SCAN_FILES 保持一致 */
const MAX_SCAN_FILES = 5000

/** 文件树节点 key 前缀：目录与文件分开，避免同名目录 / 文件 key 冲突 */
const DIR_KEY_PREFIX = 'dir:'
const FILE_KEY_PREFIX = 'file:'

/** 文件「调整归属」菜单里表示移出器件的 key */
const UNASSIGN_KEY = '__unassign__'

/** 语言标签配色，未收录的语言回退为默认色 */
const LANGUAGE_COLORS: Record<string, string> = {
  C: 'blue',
  'C/C++': 'geekblue',
  'C++': 'geekblue',
  CUDA: 'green',
  Python: 'gold',
  Java: 'orange',
  Kotlin: 'purple',
  'C#': 'cyan',
  Go: 'cyan',
  Rust: 'red',
  Swift: 'volcano',
  'Objective-C': 'magenta',
  'Objective-C++': 'magenta',
  JavaScript: 'gold',
  TypeScript: 'blue',
  Shell: 'default',
}

/** 可编辑的 Module 划分结构（前端本地状态，便于手动调整） */
interface EditableDevice {
  id: string
  name: string
  files: string[]
}

interface EditableCategory {
  key: string
  devices: EditableDevice[]
}

interface EditableDivision {
  categories: EditableCategory[]
  unassigned: string[]
}

interface DivisionInfo {
  model: string
  tokens: number
  fromCache: boolean
  invalidFiles: string[]
}

let deviceIdSequence = 0

function nextDeviceId(): string {
  deviceIdSequence += 1
  return `module-device-${deviceIdSequence}`
}

function languageColor(language: string): string {
  return LANGUAGE_COLORS[language] ?? 'default'
}

function errorMessage(error: unknown, fallback: string): string {
  if (isAxiosError<{ detail?: string }>(error))
    return error.response?.data?.detail || error.message || fallback
  if (error instanceof Error) return error.message
  return fallback
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function formatNumber(value: number): string {
  return value.toLocaleString('zh-CN')
}

/** 扫描后默认展开全部目录 */
function collectDirectoryKeys(files: SourceCodeFile[]): string[] {
  const dirs = new Set<string>()
  for (const file of files) {
    const segments = file.relative_path.split('/').slice(0, -1)
    let path = ''
    for (const segment of segments) {
      path = path ? `${path}/${segment}` : segment
      dirs.add(`${DIR_KEY_PREFIX}${path}`)
    }
  }
  return Array.from(dirs)
}

/** 把扁平的代码文件清单按相对路径组装成 antd Tree 数据 */
function buildTreeData(
  files: SourceCodeFile[],
  onFileToggle: (filePath: string) => void,
): TreeDataNode[] {
  interface DirAccumulator {
    name: string
    path: string
    dirs: Map<string, DirAccumulator>
    files: SourceCodeFile[]
  }

  const rootDir: DirAccumulator = { name: '', path: '', dirs: new Map(), files: [] }
  for (const file of files) {
    const segments = file.relative_path.split('/')
    let dir = rootDir
    let path = ''
    for (const segment of segments.slice(0, -1)) {
      path = path ? `${path}/${segment}` : segment
      let child = dir.dirs.get(segment)
      if (!child) {
        child = { name: segment, path, dirs: new Map(), files: [] }
        dir.dirs.set(segment, child)
      }
      dir = child
    }
    dir.files.push(file)
  }

  const convert = (dir: DirAccumulator): { nodes: TreeDataNode[]; count: number } => {
    const dirNodes: TreeDataNode[] = []
    let count = dir.files.length

    const childDirs = Array.from(dir.dirs.values()).sort((a, b) => a.name.localeCompare(b.name))
    for (const child of childDirs) {
      const converted = convert(child)
      count += converted.count
      dirNodes.push({
        key: `${DIR_KEY_PREFIX}${child.path}`,
        title: (
          <Space size={6}>
            <FolderOutlined />
            <Text strong>{child.name}</Text>
            <Text type="secondary">{formatNumber(converted.count)} 个代码文件</Text>
          </Space>
        ),
        children: converted.nodes,
      })
    }

    const fileNodes: TreeDataNode[] = dir.files
      .slice()
      .sort((a, b) => a.name.localeCompare(b.name))
      .map((file) => ({
        key: `${FILE_KEY_PREFIX}${file.relative_path}`,
        isLeaf: true,
        title: (
          <Space
            size={6}
            style={{ cursor: 'pointer' }}
            onClick={(event) => {
              // 点击文件名也能勾选 / 取消，不用非得点中复选框
              event.stopPropagation()
              onFileToggle(file.relative_path)
            }}
          >
            <FileOutlined />
            <Text>{file.name}</Text>
            <Tag color={languageColor(file.language)} style={{ marginInlineEnd: 0 }}>
              {file.language}
            </Tag>
            {file.line_count !== null && (
              <Text type="secondary">{formatNumber(file.line_count)} 行</Text>
            )}
          </Space>
        ),
      }))

    return { nodes: [...dirNodes, ...fileNodes], count }
  }

  return convert(rootDir).nodes
}

/** 把 AI 返回的划分结果转成可编辑结构：固定类别顺序，缺失 / 未归属的文件进入未分配 */
function createDivisionFromResult(
  response: UnitModuleDivisionResult,
  selectedPaths: string[],
): EditableDivision {
  const selected = new Set(selectedPaths)
  const categories = UNIT_MODULE_CATEGORIES.map((category) => {
    const found = response.modules.find((item) => item.category === category)
    const devices = (found?.devices ?? [])
      .map((device) => ({
        id: nextDeviceId(),
        name: device.name,
        files: device.files.filter((file) => selected.has(file)),
      }))
      .filter((device) => device.files.length > 0)
    return { key: category, devices }
  })

  const assigned = new Set(
    categories.flatMap((category) => category.devices.flatMap((device) => device.files)),
  )
  const unassigned = selectedPaths.filter((file) => !assigned.has(file))
  return { categories, unassigned }
}

/** 手动创建空白划分：全部文件先放到未分配 */
function createEmptyDivision(selectedPaths: string[]): EditableDivision {
  return {
    categories: UNIT_MODULE_CATEGORIES.map((category) => ({ key: category, devices: [] })),
    unassigned: [...selectedPaths],
  }
}

export default function UnitTestGenPage() {
  const [path, setPath] = useState('')
  const [scanning, setScanning] = useState(false)
  const [result, setResult] = useState<SourceScanResult | null>(null)
  const [languageFilter, setLanguageFilter] = useState('all')
  const [keyword, setKeyword] = useState('')
  const [selectedPaths, setSelectedPaths] = useState<string[]>([])
  const [expandedKeys, setExpandedKeys] = useState<string[]>([])

  // ── Module 划分 ────────────────────────────────────────────────────
  const [division, setDivision] = useState<EditableDivision | null>(null)
  const [divisionInfo, setDivisionInfo] = useState<DivisionInfo | null>(null)
  const [dividing, setDividing] = useState(false)
  // AI 请求期间用户可能继续增删勾选，回来后按最新勾选结果裁剪划分
  const selectedPathsRef = useRef<string[]>(selectedPaths)
  selectedPathsRef.current = selectedPaths

  /** 应用语言筛选与路径搜索后的文件，用于生成文件树 */
  const filteredFiles = useMemo(() => {
    if (!result) return []
    const kw = keyword.trim().toLowerCase()
    return result.files.filter(
      (file) =>
        (languageFilter === 'all' || file.language === languageFilter) &&
        (!kw || file.relative_path.toLowerCase().includes(kw)),
    )
  }, [result, languageFilter, keyword])

  /** 点击文件节点标题时切换勾选状态 */
  const toggleFile = useCallback((filePath: string) => {
    setSelectedPaths((previous) =>
      previous.includes(filePath)
        ? previous.filter((item) => item !== filePath)
        : [...previous, filePath],
    )
  }, [])

  const treeData = useMemo(
    () => buildTreeData(filteredFiles, toggleFile),
    [filteredFiles, toggleFile],
  )

  const selectedFileSet = useMemo(() => new Set(selectedPaths), [selectedPaths])

  /** 已选文件数量与总行数（按扫描清单统计，隐藏行数的大文件不计入行数） */
  const selectedStats = useMemo(() => {
    if (!result) return { count: 0, lines: 0 }
    let lines = 0
    for (const file of result.files) {
      if (selectedFileSet.has(file.relative_path)) lines += file.line_count ?? 0
    }
    return { count: selectedFileSet.size, lines }
  }, [result, selectedFileSet])

  const checkedFileKeys = useMemo(
    () => selectedPaths.map((filePath) => `${FILE_KEY_PREFIX}${filePath}`),
    [selectedPaths],
  )

  /** 文件元数据（名称 / 语言），勾选文件全部来自本次扫描结果 */
  const fileMeta = useMemo(() => {
    const map = new Map<string, { name: string; language: string }>()
    for (const file of result?.files ?? []) {
      map.set(file.relative_path, { name: file.name, language: file.language })
    }
    return map
  }, [result])

  const fileDisplayName = useCallback(
    (filePath: string) => fileMeta.get(filePath)?.name ?? filePath.split('/').pop() ?? filePath,
    [fileMeta],
  )
  const fileLanguage = useCallback(
    (filePath: string) => fileMeta.get(filePath)?.language ?? '',
    [fileMeta],
  )

  // 勾选变化时同步划分：取消勾选的文件从器件中移除，新勾选的文件进入未分配
  useEffect(() => {
    if (selectedPaths.length === 0) {
      setDivision(null)
      setDivisionInfo(null)
      return
    }
    setDivision((previous) => {
      if (!previous) return previous
      const selected = new Set(selectedPaths)
      let changed = false

      const categories = previous.categories.map((category) => ({
        ...category,
        devices: category.devices.map((device) => {
          const files = device.files.filter((file) => selected.has(file))
          if (files.length !== device.files.length) changed = true
          return { ...device, files }
        }),
      }))
      const assigned = new Set(
        categories.flatMap((category) => category.devices.flatMap((device) => device.files)),
      )
      const unassigned = previous.unassigned.filter((file) => selected.has(file))
      for (const file of selectedPaths) {
        if (!assigned.has(file) && !unassigned.includes(file)) {
          unassigned.push(file)
          changed = true
        }
      }
      if (!changed && unassigned.length === previous.unassigned.length) return previous
      return { categories, unassigned }
    })
  }, [selectedPaths])

  const divisionStats = useMemo(() => {
    if (!division) return null
    let deviceCount = 0
    let assignedCount = 0
    for (const category of division.categories) {
      deviceCount += category.devices.length
      for (const device of category.devices) assignedCount += device.files.length
    }
    return { deviceCount, assignedCount, unassignedCount: division.unassigned.length }
  }, [division])

  const handleScan = async () => {
    const trimmed = path.trim()
    if (!trimmed) {
      message.warning('请输入被测源码目录路径')
      return
    }
    setScanning(true)
    try {
      const res = await scanSourceDirectory(trimmed)
      setResult(res.data)
      setLanguageFilter('all')
      setKeyword('')
      setSelectedPaths([])
      setExpandedKeys(collectDirectoryKeys(res.data.files))
      if (res.data.file_count === 0) {
        message.warning('目录下未识别到代码文件')
      } else {
        message.success(`已识别 ${res.data.file_count} 个代码文件`)
      }
    } catch (error) {
      message.error(errorMessage(error, '扫描源码目录失败'))
    } finally {
      setScanning(false)
    }
  }

  /** 勾选 / 取消勾选：只保存文件节点，目录的选中 / 半选状态由 Tree 自行派生 */
  const handleCheck = (checked: Key[] | { checked: Key[]; halfChecked: Key[] }) => {
    const keys = Array.isArray(checked) ? checked : checked.checked
    setSelectedPaths(
      keys
        .filter((key): key is string => typeof key === 'string' && key.startsWith(FILE_KEY_PREFIX))
        .map((key) => key.slice(FILE_KEY_PREFIX.length)),
    )
  }

  const handleTreeExpand = (keys: Key[]) => {
    setExpandedKeys(keys.filter((key): key is string => typeof key === 'string'))
  }

  /** 全选当前筛选结果（保留筛选之外已勾选的文件） */
  const handleSelectVisible = () => {
    setSelectedPaths((previous) => {
      const next = new Set(previous)
      for (const file of filteredFiles) next.add(file.relative_path)
      return Array.from(next)
    })
  }

  const handleClearSelection = () => setSelectedPaths([])

  // ── Module 划分操作 ────────────────────────────────────────────────

  const handleDivideModules = async (forceRefresh: boolean) => {
    if (!result) {
      message.warning('请先扫描源码目录')
      return
    }
    const files = selectedPathsRef.current
    if (files.length === 0) {
      message.warning('请先选择被测文件')
      return
    }
    setDividing(true)
    try {
      const res = await divideUnitModules({
        directory: result.path,
        files,
        force_refresh: forceRefresh,
      })
      const currentFiles = selectedPathsRef.current
      const nextDivision = createDivisionFromResult(res.data, currentFiles)
      setDivision(nextDivision)
      setDivisionInfo({
        model: res.data._model ?? '',
        tokens: res.data._tokens ?? 0,
        fromCache: Boolean(res.data._from_cache),
        invalidFiles: res.data.invalid_files ?? [],
      })

      const assignedCount = nextDivision.categories.reduce(
        (total, category) =>
          total + category.devices.reduce((sum, device) => sum + device.files.length, 0),
        0,
      )
      message.success(`AI 已划分 ${assignedCount} 个文件，未分配 ${nextDivision.unassigned.length} 个`)
      if (res.data._from_cache) {
        message.info('本次复用缓存的 AI 划分结果，可点击「重新 AI 划分」强制刷新')
      }
    } catch (error) {
      message.error(errorMessage(error, 'AI 划分失败'))
    } finally {
      setDividing(false)
    }
  }

  const handleManualDivision = () => {
    if (selectedPaths.length === 0) {
      message.warning('请先选择被测文件')
      return
    }
    setDivision(createEmptyDivision(selectedPaths))
    setDivisionInfo(null)
    message.success('已创建空白划分，可新增器件并归入文件')
  }

  const handleClearDivision = () => {
    setDivision(null)
    setDivisionInfo(null)
  }

  const renameDevice = (categoryKey: string, deviceId: string, name: string) => {
    setDivision((previous) =>
      previous
        ? {
            ...previous,
            categories: previous.categories.map((category) =>
              category.key !== categoryKey
                ? category
                : {
                    ...category,
                    devices: category.devices.map((device) =>
                      device.id === deviceId ? { ...device, name } : device,
                    ),
                  },
            ),
          }
        : previous,
    )
  }

  const addDevice = (categoryKey: string) => {
    setDivision((previous) =>
      previous
        ? {
            ...previous,
            categories: previous.categories.map((category) =>
              category.key !== categoryKey
                ? category
                : {
                    ...category,
                    devices: [
                      ...category.devices,
                      { id: nextDeviceId(), name: '新器件', files: [] },
                    ],
                  },
            ),
          }
        : previous,
    )
  }

  /** 手动调整器件所属的第一级类别（连同器件下的文件一起移动） */
  const changeDeviceCategory = (
    fromCategoryKey: string,
    deviceId: string,
    toCategoryKey: string,
  ) => {
    if (fromCategoryKey === toCategoryKey) return
    setDivision((previous) => {
      if (!previous) return previous
      const targetCategory = previous.categories.find((category) => category.key === toCategoryKey)
      const device = previous.categories
        .find((category) => category.key === fromCategoryKey)
        ?.devices.find((item) => item.id === deviceId)
      if (!targetCategory || !device) return previous

      const categories = previous.categories.map((category) => {
        if (category.key === fromCategoryKey) {
          return {
            ...category,
            devices: category.devices.filter((item) => item.id !== deviceId),
          }
        }
        if (category.key === toCategoryKey) {
          return { ...category, devices: [...category.devices, device] }
        }
        return category
      })
      return { ...previous, categories }
    })
  }

  const deleteDevice = (categoryKey: string, deviceId: string) => {
    setDivision((previous) => {
      if (!previous) return previous
      let freedFiles: string[] = []
      const categories = previous.categories.map((category) => {
        if (category.key !== categoryKey) return category
        const target = category.devices.find((device) => device.id === deviceId)
        if (target) freedFiles = target.files
        return {
          ...category,
          devices: category.devices.filter((device) => device.id !== deviceId),
        }
      })
      const unassigned = [...previous.unassigned]
      for (const file of freedFiles) {
        if (!unassigned.includes(file)) unassigned.push(file)
      }
      return { categories, unassigned }
    })
  }

  const moveFileToDevice = (filePath: string, targetDeviceId: string) => {
    setDivision((previous) => {
      if (!previous) return previous
      const targetExists = previous.categories.some((category) =>
        category.devices.some((device) => device.id === targetDeviceId),
      )
      if (!targetExists) return previous

      const categories = previous.categories.map((category) => ({
        ...category,
        devices: category.devices.map((device) => {
          const files = device.files.filter((file) => file !== filePath)
          return device.id === targetDeviceId
            ? { ...device, files: [...files, filePath] }
            : { ...device, files }
        }),
      }))
      return {
        categories,
        unassigned: previous.unassigned.filter((file) => file !== filePath),
      }
    })
  }

  const unassignFile = (filePath: string) => {
    setDivision((previous) => {
      if (!previous || previous.unassigned.includes(filePath)) return previous
      const categories = previous.categories.map((category) => ({
        ...category,
        devices: category.devices.map((device) => ({
          ...device,
          files: device.files.filter((file) => file !== filePath),
        })),
      }))
      return { categories, unassigned: [...previous.unassigned, filePath] }
    })
  }

  /** 「调整归属」菜单：列出除当前器件外的所有器件 */
  const buildDeviceMenuItems = (excludeDeviceId?: string): NonNullable<MenuProps['items']> => {
    if (!division) return []
    const items: NonNullable<MenuProps['items']> = []
    division.categories.forEach((category, categoryIndex) => {
      category.devices.forEach((device, deviceIndex) => {
        if (device.id === excludeDeviceId) return
        items.push({
          key: device.id,
          label: `${categoryIndex + 1}.${deviceIndex + 1} ${device.name || '未命名器件'}（${category.key}）`,
        })
      })
    })
    return items
  }

  const buildFileMenuItems = (deviceId: string): NonNullable<MenuProps['items']> => [
    ...buildDeviceMenuItems(deviceId),
    { type: 'divider' as const },
    { key: UNASSIGN_KEY, label: '移出器件（放到未分配）' },
  ]

  const handleFileMenuClick = (filePath: string, key: string) => {
    if (key === UNASSIGN_KEY) unassignFile(filePath)
    else moveFileToDevice(filePath, key)
  }

  return (
    <div>
      <Card style={{ marginBottom: 12 }}>
        <div>
          <Space align="center" size={8}>
            <Title level={4} style={{ margin: 0 }}>单元测试用例</Title>
            <Tag color="processing">开发中</Tag>
          </Space>
          <Paragraph type="secondary" style={{ margin: '8px 0 0' }}>
            输入被测源码目录路径，由后端直接读取本机目录并识别其中的代码文件；扫描结果按文件树展示，可勾选被测文件，下一步调用 AI 按「固定类别 → 器件 → 文件」三级划分 Module。用例生成与导出待后续版本实现。
          </Paragraph>
        </div>
      </Card>

      <Card style={{ marginBottom: 12 }}>
        <Space direction="vertical" size={8} style={{ width: '100%' }}>
          <Text strong>被测源码目录</Text>
          <Space.Compact style={{ width: '100%' }}>
            <Input
              value={path}
              onChange={(e) => setPath(e.target.value)}
              onPressEnter={() => void handleScan()}
              prefix={<FolderOpenOutlined />}
              placeholder="源码目录绝对路径，例如 /home/user/project/src"
              allowClear
            />
            <Button
              type="primary"
              icon={<ScanOutlined />}
              loading={scanning}
              onClick={() => void handleScan()}
            >
              扫描目录
            </Button>
          </Space.Compact>
          <Text type="secondary">
            路径在后端所在机器上解析，相对路径相对于 backend/ 目录。扫描只读取文件名、大小与行数，不会上传或复制源码。
          </Text>
        </Space>
      </Card>

      {result ? (
        <Card title="扫描结果" style={{ marginBottom: 12 }}>
          {result.truncated && (
            <Alert
              type="warning"
              showIcon
              style={{ marginBottom: 16 }}
              message={`代码文件超过 ${formatNumber(MAX_SCAN_FILES)} 个，仅展示前 ${formatNumber(MAX_SCAN_FILES)} 个，请缩小扫描目录范围`}
            />
          )}

          <Descriptions size="small" column={{ xs: 1, sm: 1, md: 2 }} bordered style={{ marginBottom: 16 }}>
            <Descriptions.Item label="目录" span={2}>
              <Text copyable>{result.path}</Text>
            </Descriptions.Item>
            <Descriptions.Item label="代码文件">
              {formatNumber(result.file_count)} 个
            </Descriptions.Item>
            <Descriptions.Item label="总行数">
              {formatNumber(result.total_lines)} 行
            </Descriptions.Item>
            <Descriptions.Item label="总大小">
              {formatBytes(result.total_size)}
            </Descriptions.Item>
            <Descriptions.Item label="语言">
              <Space wrap size={[4, 4]}>
                {result.languages.length > 0
                  ? result.languages.map((item) => (
                      <Tag key={item.language} color={languageColor(item.language)}>
                        {item.language} {item.file_count} 个 / {formatNumber(item.line_count)} 行
                      </Tag>
                    ))
                  : '-'}
              </Space>
            </Descriptions.Item>
          </Descriptions>

          {result.file_count === 0 ? (
            <Empty description="目录下未识别到代码文件，请确认路径是否正确（已跳过依赖、构建产物与隐藏目录）" />
          ) : (
            <>
              <div
                style={{
                  display: 'flex',
                  flexWrap: 'wrap',
                  gap: 8,
                  justifyContent: 'space-between',
                  marginBottom: 12,
                }}
              >
                <Space wrap>
                  <Select
                    value={languageFilter}
                    onChange={setLanguageFilter}
                    style={{ width: 200 }}
                    options={[
                      { value: 'all', label: `全部语言（${result.file_count}）` },
                      ...result.languages.map((item) => ({
                        value: item.language,
                        label: `${item.language}（${item.file_count}）`,
                      })),
                    ]}
                  />
                  <Input
                    value={keyword}
                    onChange={(e) => setKeyword(e.target.value)}
                    prefix={<SearchOutlined />}
                    placeholder="按文件路径筛选"
                    allowClear
                    style={{ width: 240 }}
                  />
                  <Button onClick={handleSelectVisible} disabled={filteredFiles.length === 0}>
                    全选当前
                  </Button>
                  <Button onClick={handleClearSelection} disabled={selectedPaths.length === 0}>
                    清空选择
                  </Button>
                </Space>
                <Text type="secondary">
                  已选择 {formatNumber(selectedStats.count)} 个文件，共 {formatNumber(selectedStats.lines)} 行
                </Text>
              </div>

              {filteredFiles.length === 0 ? (
                <Empty description="当前筛选条件下没有匹配的代码文件" />
              ) : (
                <div
                  style={{
                    border: '1px solid #f0f0f0',
                    borderRadius: 8,
                    padding: '8px 12px',
                    maxHeight: 560,
                    overflow: 'auto',
                  }}
                >
                  <Tree
                    checkable
                    selectable={false}
                    blockNode
                    showLine
                    treeData={treeData}
                    checkedKeys={checkedFileKeys}
                    onCheck={handleCheck}
                    expandedKeys={expandedKeys}
                    onExpand={handleTreeExpand}
                  />
                </div>
              )}
            </>
          )}
        </Card>
      ) : (
        <Card>
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={
              <span>
                <Text strong>尚未扫描源码目录</Text>
                <br />
                <Text type="secondary">输入被测源码目录路径后点击「扫描目录」，识别结果会以文件树形式显示在这里</Text>
              </span>
            }
          />
        </Card>
      )}

      {result && (
        <Card
          title="Module 划分"
          extra={
            division ? (
              <Space>
                <Popconfirm
                  title="重新 AI 划分？"
                  description="会覆盖当前的手动调整"
                  okText="重新划分"
                  cancelText="取消"
                  onConfirm={() => void handleDivideModules(true)}
                >
                  <Button size="small" icon={<RobotOutlined />} loading={dividing}>
                    重新 AI 划分
                  </Button>
                </Popconfirm>
                <Popconfirm
                  title="清空当前划分？"
                  description="已手动调整的结构会全部丢失"
                  okText="清空"
                  cancelText="取消"
                  onConfirm={handleClearDivision}
                >
                  <Button size="small">清空划分</Button>
                </Popconfirm>
              </Space>
            ) : undefined
          }
        >
          {selectedPaths.length === 0 ? (
            <Empty description="请先在上方文件树中勾选被测文件，再进行 Module 划分" />
          ) : !division ? (
            <Space direction="vertical" size={12} style={{ width: '100%' }}>
              <Text type="secondary">
                将已选的 {formatNumber(selectedPaths.length)} 个文件按「固定类别 → 器件 → 文件」三级划分：
                第一级固定为 Serializer / Deserializer / EEPROM / CameraModule / nvsipl_camera / nvsipl_multicast / PMIC，
                AI 根据文件名与目录判断器件归属，划分后可手动调整。
              </Text>
              <Space wrap>
                <Button
                  type="primary"
                  icon={<RobotOutlined />}
                  loading={dividing}
                  onClick={() => void handleDivideModules(false)}
                >
                  AI 划分 Module
                </Button>
                <Button onClick={handleManualDivision}>手动创建空白划分</Button>
              </Space>
            </Space>
          ) : (
            <Space direction="vertical" size={12} style={{ width: '100%' }}>
              <Space wrap>
                <Text>
                  共 {formatNumber(divisionStats?.deviceCount ?? 0)} 个器件 /
                  {' '}{formatNumber(divisionStats?.assignedCount ?? 0)} 个文件已归入，
                  {' '}{formatNumber(divisionStats?.unassignedCount ?? 0)} 个未分配
                </Text>
                {divisionInfo?.model && <Tag color="blue">AI 模型：{divisionInfo.model}</Tag>}
                {divisionInfo?.fromCache && <Tag>缓存结果</Tag>}
              </Space>

              {divisionInfo && divisionInfo.invalidFiles.length > 0 && (
                <Alert
                  type="warning"
                  showIcon
                  message={`有 ${divisionInfo.invalidFiles.length} 个文件在扫描后已不存在，未参与 AI 划分：${divisionInfo.invalidFiles.join('、')}`}
                />
              )}

              {division.categories.map((category, categoryIndex) => {
                const categoryFileCount = category.devices.reduce(
                  (total, device) => total + device.files.length,
                  0,
                )
                return (
                  <Card
                    key={category.key}
                    size="small"
                    title={
                      <Space wrap size={8}>
                        <Text code>{categoryIndex + 1}</Text>
                        <Text strong>{category.key}</Text>
                        <Text type="secondary">
                          {formatNumber(category.devices.length)} 个器件 /
                          {' '}{formatNumber(categoryFileCount)} 个文件
                        </Text>
                      </Space>
                    }
                    extra={
                      <Button
                        size="small"
                        icon={<PlusOutlined />}
                        onClick={() => addDevice(category.key)}
                      >
                        新增器件
                      </Button>
                    }
                  >
                    {category.devices.length === 0 ? (
                      <Text type="secondary">暂无器件，可点击「新增器件」后手动归入文件</Text>
                    ) : (
                      <Space direction="vertical" size={8} style={{ width: '100%' }}>
                        {category.devices.map((device, deviceIndex) => (
                          <Card
                            key={device.id}
                            size="small"
                            type="inner"
                            title={
                              <Space wrap size={8}>
                                <Text code>{`${categoryIndex + 1}.${deviceIndex + 1}`}</Text>
                                <Input
                                  value={device.name}
                                  onChange={(e) =>
                                    renameDevice(category.key, device.id, e.target.value)
                                  }
                                  placeholder="器件名称，例如 imx728v3"
                                  style={{ width: 220 }}
                                />
                                <Select
                                  size="small"
                                  value={category.key}
                                  style={{ width: 190 }}
                                  options={UNIT_MODULE_CATEGORIES.map((name, index) => ({
                                    value: name,
                                    label: `${index + 1} ${name}`,
                                  }))}
                                  onChange={(value) =>
                                    changeDeviceCategory(category.key, device.id, value)
                                  }
                                />
                                <Text type="secondary">
                                  {formatNumber(device.files.length)} 个文件
                                </Text>
                              </Space>
                            }
                            extra={
                              <Popconfirm
                                title="删除该器件？"
                                description="器件下的文件会移到「未分配文件」"
                                okText="删除"
                                cancelText="取消"
                                onConfirm={() => deleteDevice(category.key, device.id)}
                              >
                                <Button size="small" danger type="text" icon={<DeleteOutlined />} />
                              </Popconfirm>
                            }
                          >
                            {device.files.length === 0 ? (
                              <Text type="secondary">尚未分配文件</Text>
                            ) : (
                              device.files.map((filePath, fileIndex) => (
                                <div
                                  key={filePath}
                                  style={{
                                    display: 'flex',
                                    alignItems: 'center',
                                    gap: 8,
                                    padding: '4px 0',
                                    borderBottom: '1px solid #fafafa',
                                  }}
                                >
                                  <Text type="secondary" style={{ width: 64, flexShrink: 0 }}>
                                    {`${categoryIndex + 1}.${deviceIndex + 1}.${fileIndex + 1}`}
                                  </Text>
                                  <FileOutlined />
                                  <Text
                                    ellipsis={{ tooltip: filePath }}
                                    style={{ flex: 1, minWidth: 0 }}
                                  >
                                    {fileDisplayName(filePath)}
                                  </Text>
                                  {fileLanguage(filePath) && (
                                    <Tag
                                      color={languageColor(fileLanguage(filePath))}
                                      style={{ marginInlineEnd: 0 }}
                                    >
                                      {fileLanguage(filePath)}
                                    </Tag>
                                  )}
                                  <Dropdown
                                    trigger={['click']}
                                    menu={{
                                      items: buildFileMenuItems(device.id),
                                      onClick: ({ key }) => handleFileMenuClick(filePath, key),
                                    }}
                                  >
                                    <Button size="small" icon={<SwapOutlined />}>
                                      调整归属
                                    </Button>
                                  </Dropdown>
                                </div>
                              ))
                            )}
                          </Card>
                        ))}
                      </Space>
                    )}
                  </Card>
                )
              })}

              <Card
                size="small"
                title={
                  <Space size={8}>
                    <Text strong>未分配文件</Text>
                    <Text type="secondary">
                      {formatNumber(division.unassigned.length)} 个
                    </Text>
                  </Space>
                }
              >
                {division.unassigned.length === 0 ? (
                  <Text type="secondary">所有选中文件都已归入器件</Text>
                ) : (
                  <Space direction="vertical" size={0} style={{ width: '100%' }}>
                    {division.unassigned.map((filePath) => (
                      <div
                        key={filePath}
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: 8,
                          padding: '4px 0',
                          borderBottom: '1px solid #fafafa',
                        }}
                      >
                        <FileOutlined />
                        <Text ellipsis={{ tooltip: filePath }} style={{ flex: 1, minWidth: 0 }}>
                          {fileDisplayName(filePath)}
                        </Text>
                        {fileLanguage(filePath) && (
                          <Tag
                            color={languageColor(fileLanguage(filePath))}
                            style={{ marginInlineEnd: 0 }}
                          >
                            {fileLanguage(filePath)}
                          </Tag>
                        )}
                        <Dropdown
                          trigger={['click']}
                          disabled={buildDeviceMenuItems().length === 0}
                          menu={{
                            items: buildDeviceMenuItems(),
                            onClick: ({ key }) => moveFileToDevice(filePath, key),
                          }}
                        >
                          <Button size="small">归入器件</Button>
                        </Dropdown>
                      </div>
                    ))}
                  </Space>
                )}
              </Card>
            </Space>
          )}
        </Card>
      )}
    </div>
  )
}
