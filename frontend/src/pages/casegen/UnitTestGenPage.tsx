/**
 * 单元测试用例 — 向导页面。
 *
 * 流程：源码目录 → 被测文件 → Module 划分（AI 三级划分 + 手动调整）
 *      → 生成测试目录（按划分给每个源文件生成固定模板）。
 * 当前编辑状态与草稿箱均保存在 sessionStorage，刷新页面不会丢失。
 * 待实现：补充 gtest 用例代码、预览与导出。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Key } from 'react'
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Divider,
  Drawer,
  Dropdown,
  Empty,
  Input,
  Popconfirm,
  Select,
  Space,
  Steps,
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
import {
  divideUnitModules,
  generateUnitTestScaffold,
  scanSourceDirectory,
} from '../../api/casegenApi'
import UnitDraftBox from '../../components/casegen/UnitDraftBox'
import type {
  SourceCodeFile,
  SourceScanResult,
  UnitDivisionInfo,
  UnitEditableDivision,
  UnitModuleDivisionResult,
  UnitTestScaffoldResult,
} from '../../types/casegen'
import { UNIT_MODULE_CATEGORIES } from '../../types/casegen'
import type { UnitAutoSaveData } from '../../utils/casegen/unitStorage'
import {
  autosaveUnitState,
  clearUnitAutoSave,
  flushUnitAutoSave,
  loadUnitAutoSave,
} from '../../utils/casegen/unitStorage'

const { Title, Paragraph, Text } = Typography

const STEPS = [
  { title: '源码目录', description: '输入本机目录并扫描代码文件' },
  { title: '被测文件', description: '按文件树勾选被测文件' },
  { title: 'Module 划分', description: 'AI 三级划分并手动调整' },
  { title: '生成测试目录', description: '指定测试目录并生成固定模板' },
]

/** 各步骤在 STEPS 中的下标，避免魔法数字 */
const STEP_INDEX = {
  source: 0,
  files: 1,
  division: 2,
  scaffold: 3,
} as const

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

let deviceIdSequence = 0

/** 恢复草稿后把器件 id 序号推到已有最大值，避免新增器件与恢复的器件 id 冲突 */
function syncDeviceIdSequence(division: UnitEditableDivision | null): void {
  if (!division) return
  for (const category of division.categories) {
    for (const device of category.devices) {
      const match = /^module-device-(\d+)$/.exec(device.id)
      if (match) deviceIdSequence = Math.max(deviceIdSequence, Number(match[1]))
    }
  }
}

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
): UnitEditableDivision {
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
function createEmptyDivision(selectedPaths: string[]): UnitEditableDivision {
  return {
    categories: UNIT_MODULE_CATEGORIES.map((category) => ({ key: category, devices: [] })),
    unassigned: [...selectedPaths],
  }
}

export default function UnitTestGenPage() {
  // ── 自动保存 / 草稿恢复 ────────────────────────────────────────────
  // 首次渲染时只读取一次 sessionStorage，之后由各状态初始化函数使用同一份快照，
  // 避免扫描结果较大时重复解析 JSON。
  const [initialSnapshot] = useState(() => loadUnitAutoSave())
  const [current, setCurrent] = useState(() =>
    Math.min(Math.max(initialSnapshot?.current ?? 0, 0), STEP_INDEX.scaffold),
  )
  const skipAutosaveRef = useRef(false)
  const [showDraftBox, setShowDraftBox] = useState(false)

  const [path, setPath] = useState(() => initialSnapshot?.path ?? '')
  const [scanning, setScanning] = useState(false)
  const [result, setResult] = useState<SourceScanResult | null>(
    () => initialSnapshot?.scanResult ?? null,
  )
  const [languageFilter, setLanguageFilter] = useState(
    () => initialSnapshot?.languageFilter ?? 'all',
  )
  const [keyword, setKeyword] = useState(() => initialSnapshot?.keyword ?? '')
  const [selectedPaths, setSelectedPaths] = useState<string[]>(
    () => initialSnapshot?.selectedPaths ?? [],
  )
  const [expandedKeys, setExpandedKeys] = useState<string[]>(() => {
    const saved = initialSnapshot?.expandedKeys
    if (saved && saved.length > 0) return saved
    return collectDirectoryKeys(initialSnapshot?.scanResult?.files ?? [])
  })

  // ── Module 划分 ────────────────────────────────────────────────────
  const [division, setDivision] = useState<UnitEditableDivision | null>(() => {
    syncDeviceIdSequence(initialSnapshot?.division ?? null)
    return initialSnapshot?.division ?? null
  })
  const [divisionInfo, setDivisionInfo] = useState<UnitDivisionInfo | null>(
    () => initialSnapshot?.divisionInfo ?? null,
  )
  const [dividing, setDividing] = useState(false)

  // ── 生成测试目录 ──────────────────────────────────────────────────
  const [testDirectory, setTestDirectory] = useState(
    () => initialSnapshot?.testDirectory ?? '',
  )
  const [scaffoldResult, setScaffoldResult] = useState<UnitTestScaffoldResult | null>(
    () => initialSnapshot?.scaffoldResult ?? null,
  )
  const [scaffolding, setScaffolding] = useState(false)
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

  /** 生成计划预览：按后端相同的「1 / 1.1 / 1.1.1」编号展开每个源文件 */
  const scaffoldPlan = useMemo(() => {
    if (!division) return []
    return division.categories.flatMap((category) => {
      const categoryIndex = UNIT_MODULE_CATEGORIES.indexOf(
        category.key as (typeof UNIT_MODULE_CATEGORIES)[number],
      ) + 1
      return category.devices.flatMap((device, deviceIndex) =>
        device.files.map((file, fileIndex) => ({
          category: category.key,
          device: device.name || '未命名器件',
          file,
          number: `${categoryIndex}.${deviceIndex + 1}.${fileIndex + 1}`,
        })),
      )
    })
  }, [division])

  // ── 生成测试目录 ──────────────────────────────────────────────────

  const handleGenerateScaffold = async () => {
    if (!result) {
      message.warning('请先扫描被测源码目录')
      return
    }
    if (!division || division.categories.every((category) => category.devices.length === 0)) {
      message.warning('请先在「Module 划分」步骤生成或手动创建划分')
      return
    }
    if (division.unassigned.length > 0) {
      message.warning(
        `还有 ${division.unassigned.length} 个文件未归入器件，请先处理「未分配文件」`,
      )
      return
    }
    const target = testDirectory.trim()
    if (!target) {
      message.warning('请输入测试目录路径')
      return
    }

    setScaffolding(true)
    try {
      const res = await generateUnitTestScaffold({
        source_directory: result.path,
        test_directory: target,
        modules: division.categories.map((category) => ({
          category: category.key,
          devices: category.devices
            .filter((device) => device.files.length > 0)
            .map((device) => ({ name: device.name, files: device.files })),
        })),
        files: selectedPaths,
        unassigned_files: division.unassigned,
      })
      setScaffoldResult(res.data)
      const skipped = res.data.skipped_files.length
      message.success(
        `已生成 ${res.data.directory_count} 个测试目录，新建 ${res.data.created_files.length} 个文件` +
          (skipped > 0 ? `，跳过已存在的 ${skipped} 个文件` : ''),
      )
    } catch (error) {
      message.error(errorMessage(error, '生成测试目录失败'))
    } finally {
      setScaffolding(false)
    }
  }

  // ── 自动保存 / 草稿 ────────────────────────────────────────────────

  /** 当前状态的完整快照，自动保存与草稿箱共用 */
  const buildSnapshot = useCallback(
    (): UnitAutoSaveData => ({
      current,
      path,
      scanResult: result,
      languageFilter,
      keyword,
      selectedPaths,
      expandedKeys,
      division,
      divisionInfo,
      testDirectory,
      scaffoldResult,
      timestamp: Date.now(),
    }),
    [
      current,
      path,
      result,
      languageFilter,
      keyword,
      selectedPaths,
      expandedKeys,
      division,
      divisionInfo,
      testDirectory,
      scaffoldResult,
    ],
  )

  // 任意编辑状态变化后防抖写入 sessionStorage；「清空」后的第一次变更跳过，
  // 避免清空后又立刻把空快照写回存储。
  useEffect(() => {
    if (skipAutosaveRef.current) {
      skipAutosaveRef.current = false
      return
    }
    autosaveUnitState(buildSnapshot())
  }, [buildSnapshot])

  // 页面关闭 / 切到后台时立即落盘，避免防抖窗口内的最后修改丢失
  useEffect(() => {
    const handleBeforeUnload = () => flushUnitAutoSave()
    const handleVisibility = () => {
      if (document.visibilityState === 'hidden') flushUnitAutoSave()
    }
    window.addEventListener('beforeunload', handleBeforeUnload)
    document.addEventListener('visibilitychange', handleVisibility)
    return () => {
      window.removeEventListener('beforeunload', handleBeforeUnload)
      document.removeEventListener('visibilitychange', handleVisibility)
      flushUnitAutoSave()
    }
  }, [])

  /** 从草稿 / 自动保存快照恢复页面状态 */
  const applySnapshot = useCallback((snapshot: UnitAutoSaveData) => {
    setCurrent(Math.min(Math.max(snapshot.current ?? 0, 0), STEP_INDEX.scaffold))
    setPath(snapshot.path ?? '')
    setResult(snapshot.scanResult ?? null)
    setLanguageFilter(snapshot.languageFilter ?? 'all')
    setKeyword(snapshot.keyword ?? '')
    setSelectedPaths(snapshot.selectedPaths ?? [])
    const savedExpanded = snapshot.expandedKeys ?? []
    setExpandedKeys(
      savedExpanded.length > 0
        ? savedExpanded
        : collectDirectoryKeys(snapshot.scanResult?.files ?? []),
    )
    syncDeviceIdSequence(snapshot.division ?? null)
    setDivision(snapshot.division ?? null)
    setDivisionInfo(snapshot.divisionInfo ?? null)
    setTestDirectory(snapshot.testDirectory ?? '')
    setScaffoldResult(snapshot.scaffoldResult ?? null)
  }, [])

  const handleRestoreDraft = useCallback(
    (snapshot: UnitAutoSaveData) => {
      applySnapshot(snapshot)
      setShowDraftBox(false)
      message.success('已恢复草稿，可继续调整')
    },
    [applySnapshot],
  )

  /** 向导步骤跳转：向后跨越步骤时校验前置条件 */
  const handleStepChange = (target: number) => {
    if (target === current) return
    if (target < current) {
      setCurrent(target)
      return
    }
    if (target >= STEP_INDEX.files) {
      if (!result) {
        message.warning('请先扫描被测源码目录')
        return
      }
      if (result.file_count === 0) {
        message.warning('目录下未识别到代码文件，请更换目录后重新扫描')
        return
      }
    }
    if (target >= STEP_INDEX.division && selectedPaths.length === 0) {
      message.warning('请先在「被测文件」步骤勾选需要划分的文件')
      return
    }
    if (target >= STEP_INDEX.scaffold) {
      if (!division) {
        message.warning('请先在「Module 划分」步骤生成或手动创建划分')
        return
      }
      if (division.unassigned.length > 0) {
        message.warning(
          `还有 ${division.unassigned.length} 个文件未归入器件，请先处理「未分配文件」`,
        )
        return
      }
    }
    setCurrent(target)
  }

  const handleNext = () => {
    if (current >= STEPS.length - 1) {
      // 立即写入最新快照，避免防抖窗口内的最后修改丢失
      autosaveUnitState(buildSnapshot())
      flushUnitAutoSave()
      message.success('当前流程已完成并自动保存；gtest 用例补充与导出待后续版本实现')
      return
    }
    handleStepChange(current + 1)
  }

  const handlePrev = () => {
    if (current > 0) setCurrent((previous) => previous - 1)
  }

  /** 清空当前编辑内容（不影响草稿箱中手动保存的草稿） */
  const handleClearAll = () => {
    skipAutosaveRef.current = true
    clearUnitAutoSave()
    setCurrent(STEP_INDEX.source)
    setPath('')
    setResult(null)
    setLanguageFilter('all')
    setKeyword('')
    setSelectedPaths([])
    setExpandedKeys([])
    setDivision(null)
    setDivisionInfo(null)
    setTestDirectory('')
    setScaffoldResult(null)
    message.success('已清空当前编辑内容')
  }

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
      setDivision(null)
      setDivisionInfo(null)
      setScaffoldResult(null)
      if (res.data.file_count === 0) {
        message.warning('目录下未识别到代码文件')
      } else {
        message.success(`已识别 ${res.data.file_count} 个代码文件`)
        // 扫描成功后直接进入「被测文件」步骤，下一步勾选文件
        setCurrent(STEP_INDEX.files)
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
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <Space align="center" size={8}>
              <Title level={4} style={{ margin: 0 }}>单元测试用例</Title>
              <Tag color="processing">开发中</Tag>
            </Space>
            <Paragraph type="secondary" style={{ margin: '8px 0 0' }}>
              按向导分阶段完成：输入被测源码目录 → 勾选被测文件 → AI 三级划分 Module 并手动调整 →
              指定测试目录并按划分生成每个源文件的固定测试模板。
              当前编辑内容自动保存在 sessionStorage，刷新页面不会丢失；也可在草稿箱中保存命名快照。
              gtest 用例代码补充与导出待后续版本实现。
            </Paragraph>
          </div>
          <Space>
            <Button onClick={() => setShowDraftBox(true)}>📋 草稿箱</Button>
            <Popconfirm
              title="清空当前编辑内容？"
              description="扫描结果、被测文件选择与 Module 划分都会清空；草稿箱中手动保存的草稿不受影响"
              okText="清空"
              cancelText="取消"
              onConfirm={handleClearAll}
            >
              <Button danger>清空</Button>
            </Popconfirm>
          </Space>
        </div>
      </Card>

      <Card>
        <Steps
          current={current}
          items={STEPS}
          onChange={handleStepChange}
        />
        <Divider />

        <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 16 }}>
          <Button onClick={handlePrev} disabled={current === 0}>
            上一步
          </Button>
          <Space>
            <Button onClick={() => setShowDraftBox(true)}>💾 保存草稿</Button>
            <Button type="primary" onClick={handleNext}>
              {current === STEPS.length - 1 ? '完成' : '下一步'}
            </Button>
          </Space>
        </div>

        {current === STEP_INDEX.source && (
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
              {result && (
                <Alert
                  type="info"
                  showIcon
                  message={`已扫描：${result.path}（识别 ${formatNumber(result.file_count)} 个代码文件）`}
                  action={
                    result.file_count > 0 ? (
                      <Button size="small" onClick={() => setCurrent(STEP_INDEX.files)}>
                        去选择被测文件
                      </Button>
                    ) : undefined
                  }
                />
              )}
            </Space>
          </Card>
        )}

        {current === STEP_INDEX.files && (result ? (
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
                <Text type="secondary">请返回「源码目录」步骤输入路径并扫描，识别结果会以文件树形式显示在这里</Text>
              </span>
            }
          >
            <Button type="primary" onClick={() => setCurrent(STEP_INDEX.source)}>
              返回源码目录
            </Button>
          </Empty>
        </Card>
      ))}

      {current === STEP_INDEX.division && (result ? (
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
            <Empty description="请先在「被测文件」步骤勾选被测文件，再进行 Module 划分">
              <Button onClick={() => setCurrent(STEP_INDEX.files)}>返回选择被测文件</Button>
            </Empty>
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
      ) : (
        <Card>
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={
              <span>
                <Text strong>尚未扫描源码目录</Text>
                <br />
                <Text type="secondary">请先返回「源码目录」步骤扫描被测目录，再勾选文件进行 Module 划分</Text>
              </span>
            }
          >
            <Button type="primary" onClick={() => setCurrent(STEP_INDEX.source)}>
              返回源码目录
            </Button>
          </Empty>
        </Card>
      ))}

      {current === STEP_INDEX.scaffold && (
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Card title="测试目录">
            <Space direction="vertical" size={8} style={{ width: '100%' }}>
              <Text type="secondary">
                按当前 Module 划分，为每个源文件生成一个测试目录，包含：
                <Text code>mirror/</Text>（源文件与同目录同主文件名的头文件）、
                <Text code>Makefile</Text>、
                <Text code>test_源文件名.cpp</Text>（空白占位，后续补充 gtest 代码）、
                <Text code>AI_PROMPT.md</Text>（给 AI 工具的单文件提示词：源码项目路径、头文件拷贝、static direct-call wrappers、桩、固定 Case 注释格式和未覆盖部分报告格式）、
                <Text code>stubs/</Text>（空目录，供后续按源文件依赖补充）、
                <Text code>doc/</Text>（测试输出产物：gtest XML、日志与覆盖率报告）、
                <Text code>run.sh</Text>（依次执行 build、gtest 与 coverage，产物写入 doc/）。
                测试目录根下另存一份内置的 <Text code>tools/</Text>（gtest + lcov）。
                当前阶段只生成固定模板，不分析源代码内容。
              </Text>
              <Space.Compact style={{ width: '100%' }}>
                <Input
                  value={testDirectory}
                  onChange={(event) => setTestDirectory(event.target.value)}
                  onPressEnter={() => void handleGenerateScaffold()}
                  prefix={<FolderOpenOutlined />}
                  placeholder="测试目录绝对路径，例如 /home/user/project/unit_tests"
                  allowClear
                  disabled={scaffolding}
                />
                <Button
                  type="primary"
                  loading={scaffolding}
                  onClick={() => void handleGenerateScaffold()}
                >
                  生成测试目录
                </Button>
              </Space.Compact>
              <Text type="secondary">
                路径在后端所在机器上解析，相对路径相对于 backend/ 目录。生成时已存在的文件会被跳过，
                不会覆盖后续补充的 gtest / stubs 代码或 Makefile 调整。
              </Text>
            </Space>
          </Card>

          {!division ? (
            <Card>
              <Empty description="请先在「Module 划分」步骤生成或手动创建划分">
                <Button type="primary" onClick={() => setCurrent(STEP_INDEX.division)}>
                  返回 Module 划分
                </Button>
              </Empty>
            </Card>
          ) : division.unassigned.length > 0 ? (
            <Alert
              type="warning"
              showIcon
              message={`还有 ${division.unassigned.length} 个文件未归入器件，无法为每个源文件生成测试目录`}
              description={`未分配：${division.unassigned.slice(0, 5).join('、')}${division.unassigned.length > 5 ? ' …' : ''}`}
              action={
                <Button size="small" onClick={() => setCurrent(STEP_INDEX.division)}>
                  返回处理
                </Button>
              }
            />
          ) : (
            <Card
              title="生成计划"
              extra={
                <Tag color="blue">{formatNumber(scaffoldPlan.length)} 个源文件目录</Tag>
              }
            >
              {scaffoldPlan.length === 0 ? (
                <Empty description="当前划分中没有已分配的源文件" />
              ) : (
                <>
                  <Text type="secondary" style={{ display: 'block', marginBottom: 8 }}>
                    目录格式：<Text code>1_类别/1.1_器件/1.1.1_源文件主名</Text>，
                    每个目录下包含 mirror、Makefile、test_源文件名.cpp、空的 stubs、doc 产物目录、run.sh。
                  </Text>
                  <div
                    style={{
                      maxHeight: 360,
                      overflow: 'auto',
                      border: '1px solid #f0f0f0',
                      borderRadius: 8,
                      padding: '8px 12px',
                    }}
                  >
                  {scaffoldPlan.map((item) => (
                    <div
                      key={item.number + item.file}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: 8,
                        padding: '4px 0',
                        borderBottom: '1px solid #fafafa',
                      }}
                    >
                      <Text type="secondary" style={{ width: 72, flexShrink: 0 }}>
                        {item.number}
                      </Text>
                      <FileOutlined />
                      <Text
                        ellipsis={{ tooltip: item.file }}
                        style={{ flex: 1, minWidth: 0 }}
                      >
                        {item.file.split('/').pop()}
                      </Text>
                      <Text type="secondary" ellipsis={{ tooltip: item.file }}>
                        {item.category} / {item.device}
                      </Text>
                    </div>
                  ))}
                  </div>
                </>
              )}
            </Card>
          )}

          {scaffoldResult && (
            <Card
              title="生成结果"
              extra={
                <Tag color={scaffoldResult.skipped_files.length > 0 ? 'gold' : 'green'}>
                  {scaffoldResult.skipped_files.length > 0 ? '已补齐缺失文件' : '已生成'}
                </Tag>
              }
            >
              <Space direction="vertical" size={12} style={{ width: '100%' }}>
                <Descriptions size="small" column={{ xs: 1, sm: 1, md: 2 }} bordered>
                  <Descriptions.Item label="测试目录" span={2}>
                    <Text copyable>{scaffoldResult.test_directory}</Text>
                  </Descriptions.Item>
                  <Descriptions.Item label="测试目录数">
                    {formatNumber(scaffoldResult.directory_count)} 个
                  </Descriptions.Item>
                  <Descriptions.Item label="源文件数">
                    {formatNumber(scaffoldResult.file_count)} 个
                  </Descriptions.Item>
                  <Descriptions.Item label="新建文件">
                    {formatNumber(scaffoldResult.created_files.length)} 个
                  </Descriptions.Item>
                  <Descriptions.Item label="跳过已存在">
                    {formatNumber(scaffoldResult.skipped_files.length)} 个
                  </Descriptions.Item>
                  <Descriptions.Item label="内置工具" span={2}>
                    {scaffoldResult.tools_copied ? (
                      <Tag color="green">
                        已复制 gtest + lcov（{formatNumber(scaffoldResult.tools_file_count)} 个文件）
                      </Tag>
                    ) : (
                      <Tag>测试目录中已存在 tools/，未重复复制</Tag>
                    )}
                  </Descriptions.Item>
                  <Descriptions.Item label="AI 提示词" span={2}>
                    <Space direction="vertical" size={0}>
                      {scaffoldResult.prompt_file && (
                        <Text copyable>
                          {scaffoldResult.test_directory}/{scaffoldResult.prompt_file}
                        </Text>
                      )}
                      <Text type="secondary">
                        根目录一份总览提示词，每个源文件测试目录另有一份单文件提示词；AI 完成覆盖率分析后需在 <Text code>doc/UNCOVERED_REPORT.md</Text> 按固定格式生成未覆盖部分报告
                      </Text>
                    </Space>
                  </Descriptions.Item>
                </Descriptions>

                <Text type="secondary">
                  每个测试目录包含固定的 mirror / Makefile / 空白 test 文件 / AI_PROMPT.md / 空的 stubs / doc 产物目录 / run.sh；
                  若再次调整 Module 划分，重新生成会补齐新增目录，已存在的文件不会被覆盖。
                </Text>

                <div
                  style={{
                    maxHeight: 320,
                    overflow: 'auto',
                    border: '1px solid #f0f0f0',
                    borderRadius: 8,
                    padding: '8px 12px',
                  }}
                >
                  {scaffoldResult.items.map((item) => (
                    <div
                      key={item.test_directory}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: 8,
                        padding: '4px 0',
                        borderBottom: '1px solid #fafafa',
                      }}
                    >
                      <Text type="secondary" style={{ width: 72, flexShrink: 0 }}>
                        {item.file_number}
                      </Text>
                      <FileOutlined />
                      <Text
                        ellipsis={{ tooltip: item.file }}
                        style={{ flex: 1, minWidth: 0 }}
                      >
                        {item.file.split('/').pop()}
                      </Text>
                      <Text type="secondary" ellipsis={{ tooltip: item.test_directory }}>
                        → {item.test_directory}
                      </Text>
                    </div>
                  ))}
                </div>
              </Space>
            </Card>
          )}
        </Space>
      )}
      </Card>

      <Drawer
        title="单元测试用例草稿箱"
        placement="right"
        width={540}
        open={showDraftBox}
        onClose={() => setShowDraftBox(false)}
      >
        <UnitDraftBox
          currentData={buildSnapshot()}
          onRestore={handleRestoreDraft}
          onSaveCallback={() => setShowDraftBox(false)}
        />
      </Drawer>
    </div>
  )
}
