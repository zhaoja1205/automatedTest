/**
 * 集成测试用例 — 向导页面。
 *
 * 集成测试不划分 Module：输入源码目录 → 勾选参与集成的源文件 →
 * 指定测试目录并生成一个集成测试套件。
 *
 * 所选源文件会保留源码目录下的相对路径复制到该测试目录的 mirror/；
 * 「头文件处理」开关开启时，同主文件名头文件以及代码 #include 引用且在源码目录下找到的头文件一并复制（递归）；
 * 头文件与源码不在同一仓库时，可手动添加额外头文件扫描路径，
 * 命中的头文件复制到 mirror/extra_headers/ 并自动加入 Makefile 的 -I 搜索路径。
 * 关闭「头文件处理」开关后 mirror 只包含所选源文件，不扫描也不复制任何头文件。
 * 用例重点验证文件之间的接口、调用链与错误传播。
 * 当前编辑状态与草稿箱均保存在 sessionStorage，刷新页面不会丢失。
 * 用例由测试目录的 AI_PROMPT.md 指导 AI 工具补充，可在「集成测试执行」页面运行。
 * 测试报告生成功能暂不提供。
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
  Empty,
  Input,
  Popconfirm,
  Select,
  Space,
  Steps,
  Switch,
  Tag,
  Tree,
  Typography,
  message,
} from 'antd'
import type { TreeDataNode } from 'antd'
import {
  FileOutlined,
  FolderOpenOutlined,
  FolderOutlined,
  PlusOutlined,
  ScanOutlined,
  SearchOutlined,
} from '@ant-design/icons'
import { isAxiosError } from 'axios'
import {
  generateIntegrationTestScaffold,
  scanIntegrationHeaderPaths,
  scanIntegrationSourceDirectory,
} from '../../api/integrationApi'
import IntegrationDraftBox from '../../components/casegen/IntegrationDraftBox'
import type {
  SourceCodeFile,
  SourceScanResult,
  IntegrationTestScaffoldResult,
} from '../../types/casegen'
import type { IntegrationAutoSaveData } from '../../utils/casegen/integrationStorage'
import {
  autosaveIntegrationState,
  clearIntegrationAutoSave,
  flushIntegrationAutoSave,
  loadIntegrationAutoSave,
} from '../../utils/casegen/integrationStorage'

const { Title, Paragraph, Text } = Typography

const STEPS = [
  { title: '源码目录', description: '输入本机目录并扫描代码文件' },
  { title: '被测文件', description: '按文件树勾选参与集成的源文件' },
  { title: '生成测试目录', description: '指定测试目录并生成集成测试模板' },
]

/** 各步骤在 STEPS 中的下标，避免魔法数字 */
const STEP_INDEX = {
  source: 0,
  files: 1,
  scaffold: 2,
} as const

/** 扫描返回的代码文件上限，与后端 _MAX_SCAN_FILES 保持一致 */
const MAX_SCAN_FILES = 5000

/** 手动添加的额外头文件扫描路径上限，与后端 _MAX_HEADER_SCAN_PATHS 保持一致 */
const MAX_HEADER_SCAN_PATHS = 20

/** 文件树节点 key 前缀：目录与文件分开，避免同名目录 / 文件 key 冲突 */
const DIR_KEY_PREFIX = 'dir:'
const FILE_KEY_PREFIX = 'file:'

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

export default function IntegrationTestGenPage() {
  // ── 自动保存 / 草稿恢复 ────────────────────────────────────────────
  // 首次渲染时只读取一次 sessionStorage，之后由各状态初始化函数使用同一份快照，
  // 避免扫描结果较大时重复解析 JSON。
  const [initialSnapshot] = useState(() => loadIntegrationAutoSave())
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

  // ── 生成测试目录 ──────────────────────────────────────────────────
  const [copyHeaders, setCopyHeaders] = useState(
    () => initialSnapshot?.copyHeaders ?? true,
  )
  const [headerScanPaths, setHeaderScanPaths] = useState<string[]>(
    () => initialSnapshot?.headerScanPaths ?? [],
  )
  const [headerPathInput, setHeaderPathInput] = useState('')
  const [headerPathChecking, setHeaderPathChecking] = useState(false)
  const [testDirectory, setTestDirectory] = useState(
    () => initialSnapshot?.testDirectory ?? '',
  )
  const [scaffoldResult, setScaffoldResult] = useState<IntegrationTestScaffoldResult | null>(
    () => initialSnapshot?.scaffoldResult ?? null,
  )
  const [scaffolding, setScaffolding] = useState(false)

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

  /** 生成计划预览：所选文件共同组成一个集成测试套件。 */
  const scaffoldPlan = useMemo(() => {
    if (!result || selectedPaths.length === 0) return null
    const suiteName = result.path.split('/').filter(Boolean).pop() || 'integration'
    return {
      suiteName,
      files: selectedPaths,
      fileCount: selectedPaths.length,
    }
  }, [result, selectedPaths])

  // ── 生成测试目录 ──────────────────────────────────────────────────

  const handleCopyHeadersChange = (checked: boolean) => {
    setCopyHeaders(checked)
    setScaffoldResult(null)
  }

  /** 手动添加额外头文件扫描路径：先调用后端接口校验路径并统计头文件数量 */
  const handleAddHeaderScanPath = async () => {
    if (!copyHeaders) {
      message.warning('请先开启头文件复制')
      return
    }
    const raw = headerPathInput.trim()
    if (!raw) {
      message.warning('请输入额外头文件扫描路径')
      return
    }
    if (headerScanPaths.length >= MAX_HEADER_SCAN_PATHS) {
      message.warning(`最多添加 ${MAX_HEADER_SCAN_PATHS} 个额外扫描路径`)
      return
    }
    if (headerScanPaths.includes(raw)) {
      message.info('该扫描路径已添加')
      return
    }

    setHeaderPathChecking(true)
    try {
      const res = await scanIntegrationHeaderPaths([raw])
      const entry = res.data.paths[0]
      if (!entry || entry.error) {
        message.error(entry?.error || '扫描路径无效')
        return
      }
      if (headerScanPaths.includes(entry.path)) {
        message.info('该扫描路径已添加')
        return
      }
      setHeaderScanPaths((previous) => [...previous, entry.path])
      setHeaderPathInput('')
      setScaffoldResult(null)
      message.success(`已添加扫描路径，识别到 ${entry.header_count} 个头文件`)
    } catch (error) {
      message.error(errorMessage(error, '校验扫描路径失败'))
    } finally {
      setHeaderPathChecking(false)
    }
  }

  const handleRemoveHeaderScanPath = (path: string) => {
    setHeaderScanPaths((previous) => previous.filter((item) => item !== path))
    setScaffoldResult(null)
  }

  const handleGenerateScaffold = async () => {
    if (!result) {
      message.warning('请先扫描被测源码目录')
      return
    }
    if (selectedPaths.length === 0) {
      message.warning('请先在「被测文件」步骤勾选参与集成的源文件')
      return
    }
    const target = testDirectory.trim()
    if (!target) {
      message.warning('请输入测试目录路径')
      return
    }

    setScaffolding(true)
    try {
      const res = await generateIntegrationTestScaffold({
        source_directory: result.path,
        test_directory: target,
        files: selectedPaths,
        copy_headers: copyHeaders,
        header_scan_paths: copyHeaders ? headerScanPaths : [],
      })
      setScaffoldResult(res.data)
      const skipped = res.data.skipped_files.length
      const headers = res.data.header_count ?? 0
      const headerSummary = copyHeaders ? `${headers} 个头文件` : '未复制头文件'
      message.success(
        `已生成集成测试套件（${res.data.file_count} 个源文件，${headerSummary}），` +
          `新建 ${res.data.created_files.length} 个文件` +
          (skipped > 0 ? `，跳过已存在的 ${skipped} 个文件` : ''),
      )
    } catch (error) {
      message.error(errorMessage(error, '生成集成测试目录失败'))
    } finally {
      setScaffolding(false)
    }
  }

  // ── 自动保存 / 草稿 ────────────────────────────────────────────────

  /** 当前状态的完整快照，自动保存与草稿箱共用 */
  const buildSnapshot = useCallback(
    (): IntegrationAutoSaveData => ({
      current,
      path,
      scanResult: result,
      languageFilter,
      keyword,
      selectedPaths,
      expandedKeys,
      copyHeaders,
      headerScanPaths,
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
      copyHeaders,
      headerScanPaths,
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
    autosaveIntegrationState(buildSnapshot())
  }, [buildSnapshot])

  // 页面关闭 / 切到后台时立即落盘，避免防抖窗口内的最后修改丢失
  useEffect(() => {
    const handleBeforeUnload = () => flushIntegrationAutoSave()
    const handleVisibility = () => {
      if (document.visibilityState === 'hidden') flushIntegrationAutoSave()
    }
    window.addEventListener('beforeunload', handleBeforeUnload)
    document.addEventListener('visibilitychange', handleVisibility)
    return () => {
      window.removeEventListener('beforeunload', handleBeforeUnload)
      document.removeEventListener('visibilitychange', handleVisibility)
      flushIntegrationAutoSave()
    }
  }, [])

  /** 从草稿 / 自动保存快照恢复页面状态 */
  const applySnapshot = useCallback((snapshot: IntegrationAutoSaveData) => {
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
    setCopyHeaders(snapshot.copyHeaders ?? true)
    setHeaderScanPaths(snapshot.headerScanPaths ?? [])
    setHeaderPathInput('')
    setTestDirectory(snapshot.testDirectory ?? '')
    setScaffoldResult(snapshot.scaffoldResult ?? null)
  }, [])

  const handleRestoreDraft = useCallback(
    (snapshot: IntegrationAutoSaveData) => {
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
    if (target >= STEP_INDEX.scaffold && selectedPaths.length === 0) {
      message.warning('请先在「被测文件」步骤勾选参与集成的源文件')
      return
    }
    setCurrent(target)
  }

  const handleNext = () => {
    if (current >= STEPS.length - 1) {
      // 立即写入最新快照，避免防抖窗口内的最后修改丢失
      autosaveIntegrationState(buildSnapshot())
      flushIntegrationAutoSave()
      message.success('当前流程已完成并自动保存；请将测试目录的 AI_PROMPT.md 交给 AI 工具补充集成测试用例')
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
    clearIntegrationAutoSave()
    setCurrent(STEP_INDEX.source)
    setPath('')
    setResult(null)
    setLanguageFilter('all')
    setKeyword('')
    setSelectedPaths([])
    setExpandedKeys([])
    setCopyHeaders(true)
    setHeaderScanPaths([])
    setHeaderPathInput('')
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
      const res = await scanIntegrationSourceDirectory(trimmed)
      setResult(res.data)
      setLanguageFilter('all')
      setKeyword('')
      setSelectedPaths([])
      setExpandedKeys(collectDirectoryKeys(res.data.files))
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

  return (
    <div>
      <Card style={{ marginBottom: 12 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <Title level={4} style={{ margin: 0 }}>集成测试用例</Title>
            <Paragraph type="secondary" style={{ margin: '8px 0 0' }}>
              按向导分阶段完成：输入被测源码目录 → 勾选参与集成的源文件 →
              指定测试目录并生成集成测试模板。
              集成测试不划分 Module，所选源文件共同组成一个集成测试套件；
              测试目录的 mirror 保留源码相对路径；可在生成步骤通过「头文件处理」开关决定是否复制头文件，
              开启时会包含同主文件名头文件及代码 `#include` 命中的源码目录头文件，
              头文件在其他仓库时还可手动添加额外扫描路径。
              目录内的 test_源目录名.cpp 为空白占位，将同目录的 AI_PROMPT.md 作为提示词交给 AI 编程工具，
              按提示词完成文件之间接口、调用链与错误传播的集成测试用例编写。
              随后可在「集成测试执行」页面运行用例并查看 gtest 结果与日志。
              当前编辑内容自动保存在 sessionStorage，刷新页面不会丢失；也可在草稿箱中保存命名快照。
            </Paragraph>
          </div>
          <Space>
            <Button onClick={() => setShowDraftBox(true)}>📋 草稿箱</Button>
            <Popconfirm
              title="清空当前编辑内容？"
              description="扫描结果、被测文件选择与测试目录设置都会清空；草稿箱中手动保存的草稿不受影响"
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

        {current === STEP_INDEX.scaffold && (
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            <Card title="头文件处理">
              <Space direction="vertical" size={8} style={{ width: '100%' }}>
                <Space align="center" wrap>
                  <Switch
                    checked={copyHeaders}
                    onChange={handleCopyHeadersChange}
                    disabled={scaffolding}
                  />
                  <Text strong>生成套件时复制头文件</Text>
                  <Text type="secondary">
                    关闭后 mirror 仅包含所选源文件，不扫描也不复制任何头文件
                  </Text>
                </Space>
                {copyHeaders ? (
                  <>
                    <Text type="secondary">
                      开启后会自动复制同主文件名头文件，并递归扫描代码 `#include` 命中的源码目录头文件。
                      当被测代码引用的头文件与源码不在同一仓库时，可在下面手动添加额外的头文件扫描目录：
                      生成套件时会递归扫描这些目录，把代码 `#include` 命中的头文件复制到
                      <Text code>mirror/extra_headers/</Text> 下，并自动加入 Makefile 的 <Text code>-I</Text> 搜索路径；
                      未命中的头文件不会复制。
                    </Text>
                    <Space.Compact style={{ width: '100%' }}>
                      <Input
                        value={headerPathInput}
                        onChange={(event) => setHeaderPathInput(event.target.value)}
                        onPressEnter={() => void handleAddHeaderScanPath()}
                        prefix={<FolderOpenOutlined />}
                        placeholder="额外头文件目录绝对路径，例如 /home/user/sdk/include"
                        allowClear
                        disabled={scaffolding}
                      />
                      <Button
                        icon={<PlusOutlined />}
                        loading={headerPathChecking}
                        disabled={scaffolding}
                        onClick={() => void handleAddHeaderScanPath()}
                      >
                        添加路径
                      </Button>
                    </Space.Compact>
                    {headerScanPaths.length > 0 ? (
                      <Space wrap size={[8, 8]}>
                        {headerScanPaths.map((scanPath) => (
                          <Tag
                            key={scanPath}
                            color="blue"
                            closable={!scaffolding}
                            onClose={(event) => {
                              event.preventDefault()
                              handleRemoveHeaderScanPath(scanPath)
                            }}
                          >
                            {scanPath}
                          </Tag>
                        ))}
                      </Space>
                    ) : (
                      <Text type="secondary">
                        尚未添加额外扫描路径，生成时仅扫描源码目录内的头文件。
                      </Text>
                    )}
                    <Text type="secondary">
                      额外扫描路径在后端所在机器上解析，相对路径相对于 backend/ 目录；最多添加 {MAX_HEADER_SCAN_PATHS} 个。
                      源码目录中能找到的头文件优先使用源码目录内的版本。
                    </Text>
                  </>
                ) : (
                  <Space direction="vertical" size={4} style={{ width: '100%' }}>
                    <Text type="secondary">
                      已关闭头文件复制：不复制同主文件名头文件、不扫描 `#include`，
                      所有缺失头文件由 AI 按提示词在 <Text code>stubs/</Text> 中建立 shadow 头文件。
                    </Text>
                    {headerScanPaths.length > 0 && (
                      <Text type="secondary">
                        已配置的 {headerScanPaths.length} 个额外扫描路径会保留，但本次不会生效；重新开启后继续使用。
                      </Text>
                    )}
                  </Space>
                )}
              </Space>
            </Card>

            <Card title="测试目录">
              <Space direction="vertical" size={8} style={{ width: '100%' }}>
                <Text type="secondary">
                  把所有已选源文件作为一个集成测试套件，生成到下面的测试目录。目录内包含：
                  <Text code>mirror/</Text>（所选源文件，保留源码相对路径；开启「头文件处理」时复制同主文件名头文件及代码 `#include` 命中的源码目录 / 额外扫描路径头文件，额外头文件位于 <Text code>mirror/extra_headers/</Text>）、
                  <Text code>Makefile</Text>（递归编译 mirror 下全部源文件与 stubs）、
                  <Text code>test_源目录名.cpp</Text>（空白占位，按 AI_PROMPT.md 补充集成测试用例）、
                  <Text code>AI_PROMPT.md</Text>（给 AI 工具的集成测试提示词）、
                  <Text code>stubs/</Text>（空目录，供后续按外部依赖补充）、
                  <Text code>doc/</Text>（测试输出产物：gtest XML 与日志）、
                  <Text code>run.sh</Text>（依次执行 build 与 gtest，产物写入 doc/）。
                  测试目录下另存一份内置的 <Text code>tools/</Text>（gtest）。
                  当前阶段只生成固定模板，不分析源代码内容。
                </Text>
                <Space.Compact style={{ width: '100%' }}>
                  <Input
                    value={testDirectory}
                    onChange={(event) => setTestDirectory(event.target.value)}
                    onPressEnter={() => void handleGenerateScaffold()}
                    prefix={<FolderOpenOutlined />}
                    placeholder="测试目录绝对路径，例如 /home/user/project/integration_tests"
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

            {!scaffoldPlan ? (
              <Card>
                <Empty description="请先在「被测文件」步骤勾选参与集成的源文件">
                  <Button type="primary" onClick={() => setCurrent(STEP_INDEX.files)}>
                    返回选择文件
                  </Button>
                </Empty>
              </Card>
            ) : (
              <Card
                title="生成计划"
                extra={
                  <Tag color="blue">
                    {`1 个集成测试套件 / ${formatNumber(scaffoldPlan.fileCount)} 个源文件`}
                  </Tag>
                }
              >
                <Descriptions size="small" column={{ xs: 1, sm: 1, md: 2 }} bordered style={{ marginBottom: 12 }}>
                  <Descriptions.Item label="测试套件" span={2}>
                    <Tag color="blue">{scaffoldPlan.suiteName}</Tag>
                    <Text type="secondary">（所选源文件共同组成一个套件，不划分 Module）</Text>
                  </Descriptions.Item>
                  <Descriptions.Item label="测试目录">
                    <Text code copyable>{testDirectory || '尚未填写'}</Text>
                  </Descriptions.Item>
                  <Descriptions.Item label="测试文件">
                    <Text code>test_{scaffoldPlan.suiteName}.cpp</Text>
                  </Descriptions.Item>
                  <Descriptions.Item label="头文件复制" span={2}>
                    {copyHeaders ? (
                      <Tag color="green">开启</Tag>
                    ) : (
                      <Tag>关闭</Tag>
                    )}
                    <Text type="secondary">
                      {copyHeaders
                        ? '自动复制同主文件名头文件与 #include 命中的头文件'
                        : 'mirror 仅包含所选源文件，不扫描也不复制头文件'}
                    </Text>
                  </Descriptions.Item>
                  <Descriptions.Item label="额外扫描路径" span={2}>
                    {!copyHeaders ? (
                      <Text type="secondary">
                        {headerScanPaths.length > 0
                          ? `已配置 ${headerScanPaths.length} 个，本次不生效`
                          : '头文件复制已关闭，无需额外扫描路径'}
                      </Text>
                    ) : headerScanPaths.length > 0 ? (
                      <Space wrap size={[4, 4]}>
                        {headerScanPaths.map((scanPath) => (
                          <Tag key={scanPath} color="blue">{scanPath}</Tag>
                        ))}
                      </Space>
                    ) : (
                      <Text type="secondary">未添加（仅扫描源码目录内的头文件）</Text>
                    )}
                  </Descriptions.Item>
                </Descriptions>
                <div
                  style={{
                    maxHeight: 360,
                    overflow: 'auto',
                    border: '1px solid #f0f0f0',
                    borderRadius: 8,
                    padding: '8px 12px',
                  }}
                >
                  {scaffoldPlan.files.map((file) => (
                    <div
                      key={file}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: 8,
                        padding: '4px 0',
                        borderBottom: '1px solid #fafafa',
                      }}
                    >
                      <FileOutlined />
                      <Text ellipsis={{ tooltip: file }} style={{ flex: 1, minWidth: 0 }}>
                        {file}
                      </Text>
                    </div>
                  ))}
                </div>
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
                    <Descriptions.Item label="集成测试套件">
                      {scaffoldResult.suite_name}
                    </Descriptions.Item>
                    <Descriptions.Item label="源文件数">
                      {formatNumber(scaffoldResult.file_count)} 个
                    </Descriptions.Item>
                    <Descriptions.Item label="复制头文件">
                      {formatNumber(
                        scaffoldResult.header_count
                        ?? scaffoldResult.mirror_files.filter(file =>
                          /\.(h|hpp|hh|hxx|cuh|inl)$/i.test(file)).length,
                      )} 个
                      {scaffoldResult.copy_headers === false ? (
                        <Text type="secondary">（未开启头文件复制）</Text>
                      ) : (scaffoldResult.extra_header_count ?? 0) > 0 && (
                        <Text type="secondary">
                          （其中额外扫描路径 {formatNumber(scaffoldResult.extra_header_count ?? 0)} 个）
                        </Text>
                      )}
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
                          已复制 gtest（{formatNumber(scaffoldResult.tools_file_count)} 个文件）
                        </Tag>
                      ) : (
                        <Tag>测试目录中已存在 tools/，未重复复制</Tag>
                      )}
                    </Descriptions.Item>
                    <Descriptions.Item label="AI 提示词" span={2}>
                      <Text copyable>
                        {scaffoldResult.test_directory}/{scaffoldResult.prompt_file}
                      </Text>
                    </Descriptions.Item>
                  </Descriptions>

                  <Text type="secondary">
                    测试目录根即集成测试套件，包含固定的 mirror（所选源文件）/ Makefile / 空白 test 文件 /
                    AI_PROMPT.md / 空的 stubs / doc 产物目录 / run.sh；
                    若再次生成，已存在的文件不会被覆盖。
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
                    {scaffoldResult.mirror_files.map((file) => (
                      <div
                        key={file}
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: 8,
                          padding: '4px 0',
                          borderBottom: '1px solid #fafafa',
                        }}
                      >
                        <FolderOutlined />
                        <Text ellipsis={{ tooltip: file }} style={{ flex: 1, minWidth: 0 }}>
                          {file}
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
        title="集成测试用例草稿箱"
        placement="right"
        width={540}
        open={showDraftBox}
        onClose={() => setShowDraftBox(false)}
      >
        <IntegrationDraftBox
          currentData={buildSnapshot()}
          onRestore={handleRestoreDraft}
          onSaveCallback={() => setShowDraftBox(false)}
        />
      </Drawer>
    </div>
  )
}
