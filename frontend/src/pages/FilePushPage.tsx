/**
 * 文件推送独立页面
 *
 * 使用方式：
 *   1. 输入 PC 本地路径，扫描成文件树
 *   2. 选择要显示的文件后缀（默认 .so）
 *   3. 在树中勾选要推送的文件，或点「全选」一次选中所有匹配文件
 *   4. 为每个文件配置板端目标路径（支持批量填充目录），推送列表里可逐行取消勾选暂不推送
 *   5. 批量推送；Linux 下无写权限的目标可勾选 sudo，经 tmp 目录中转
 *
 * 页面状态（路径、后缀、勾选文件、各文件远端路径、sudo 配置等）会自动
 * 保存到 localStorage，刷新或重启后自动恢复。
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { isAxiosError } from 'axios'
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Empty,
  Input,
  Radio,
  Select,
  Space,
  Table,
  Tag,
  Tooltip,
  Tree,
  Typography,
  message,
} from 'antd'
import type { TreeProps } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import type { DataNode } from 'antd/es/tree'
import {
  CloudUploadOutlined,
  DeleteOutlined,
  FileOutlined,
  FolderOpenOutlined,
  SearchOutlined,
} from '@ant-design/icons'
import {
  pushTreeToBoard,
  scanLocalTree,
  type PushScanNode,
  type PushTreeItemResult,
} from '../api/axios'
import { loadStoredWorkspace } from '../utils/workspaceStorage'

const { Text } = Typography
const STORAGE_KEY = 'file_push_state_v1'
const LEGACY_ROOT_PATH_KEY = 'file_push_root_path'

interface SelectedFile {
  path: string
  rel: string
  name: string
  size: number
  remotePath: string
  useSudo: boolean
  /** 是否参与本次推送（取消勾选后仍保留在列表中，方便稍后恢复） */
  push: boolean
}

/** 持久化到 localStorage 的页面状态，刷新 / 重启后自动恢复。 */
interface PersistedPushState {
  rootPath: string
  extensions: string[]
  remoteBase: string
  boardType: 'linux' | 'qnx'
  tmpDir: string
  checkedKeys: string[]
  selected: SelectedFile[]
  /** 勾选过的全部文件（含暂时取消勾选的），重新勾选时恢复已填路径与 sudo 设置 */
  cachedSelected: SelectedFile[]
  expandedKeys: string[]
}

/** 把 localStorage 里的选择项规整为 SelectedFile（兼容缺少字段的旧数据）。 */
function normalizeSelected(items: unknown): SelectedFile[] {
  if (!Array.isArray(items)) return []
  return items
    .filter((item): item is Partial<SelectedFile> => (
      Boolean(item) && typeof (item as Partial<SelectedFile>).path === 'string'
    ))
    .map(item => ({
      path: String(item.path),
      rel: typeof item.rel === 'string' ? item.rel : String(item.path),
      name: typeof item.name === 'string' ? item.name : String(item.path),
      size: Number(item.size) || 0,
      remotePath: typeof item.remotePath === 'string' ? item.remotePath : '',
      useSudo: Boolean(item.useSudo),
      // 旧状态没有 push 字段，默认参与推送
      push: item.push !== false,
    }))
}

function loadPersistedState(): PersistedPushState | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    const data = JSON.parse(raw) as Partial<PersistedPushState>
    if (!data || typeof data !== 'object') return null

    const extensions = Array.isArray(data.extensions)
      ? data.extensions.filter(
        (ext): ext is string => typeof ext === 'string' && ext.trim() !== '')
      : []

    const selected = normalizeSelected(data.selected)
    const cachedSelected = normalizeSelected(data.cachedSelected)

    const stringList = (value: unknown): string[] => (
      Array.isArray(value) ? value.filter((key): key is string => typeof key === 'string') : []
    )

    return {
      rootPath: typeof data.rootPath === 'string' ? data.rootPath : '',
      extensions: extensions.length > 0 ? extensions : ['.so'],
      remoteBase: typeof data.remoteBase === 'string' ? data.remoteBase : '',
      boardType: data.boardType === 'qnx' ? 'qnx' : 'linux',
      tmpDir: typeof data.tmpDir === 'string' ? data.tmpDir : '/tmp',
      checkedKeys: stringList(data.checkedKeys),
      selected,
      // 旧状态没有单独缓存，直接用当前选择项初始化
      cachedSelected: cachedSelected.length > 0 ? cachedSelected : selected,
      expandedKeys: stringList(data.expandedKeys),
    }
  } catch {
    return null
  }
}

function formatSize(size: number): string {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

/** 取路径的文件名部分（兼容 / 与 \ 分隔符）。 */
function fileName(path: string): string {
  const sep = Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\'))
  return sep >= 0 ? path.slice(sep + 1) : path
}

/** 把批量目录与文件名拼成板端目标路径（不拼接文件自身的目录层级）。 */
function joinRemote(base: string, filename: string): string {
  const trimmed = base.trim()
  if (!trimmed) return ''
  return `${trimmed.replace(/\/+$/, '')}/${filename}`
}

/** 后端树 → antd Tree；同时收集文件节点，供勾选时读取元数据。 */
function buildTreeData(node: PushScanNode, fileMap: Map<string, PushScanNode>): DataNode {
  if (!node.is_dir) {
    fileMap.set(node.path, node)
    return {
      key: node.path,
      isLeaf: true,
      icon: <FileOutlined />,
      title: (
        <Space size={6}>
          <Text>{node.name}</Text>
          <Text type="secondary" style={{ fontSize: 12 }}>{formatSize(node.size ?? 0)}</Text>
        </Space>
      ),
    }
  }
  return {
    key: node.path,
    icon: <FolderOpenOutlined />,
    title: <Text strong>{node.name || node.path}</Text>,
    children: (node.children ?? []).map(child => buildTreeData(child, fileMap)),
  }
}

function collectDirKeys(node: PushScanNode, keys: string[]) {
  if (!node.is_dir) return
  keys.push(node.path)
  node.children?.forEach(child => collectDirKeys(child, keys))
}

/** 从文件路径推导所有祖先目录 key（用于取消勾选时同步父节点状态）。 */
function ancestorKeys(path: string): string[] {
  const result: string[] = []
  let current = path
  while (true) {
    const parent = current.slice(0, current.lastIndexOf('/'))
    if (!parent) break
    result.push(parent)
    current = parent
  }
  return result
}

function errorText(err: unknown, fallback: string): string {
  if (!isAxiosError(err)) return fallback
  const detail = err.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  return err.message || fallback
}

export default function FilePushPage() {
  const [savedState] = useState(() => loadPersistedState())

  const [rootPath, setRootPath] = useState(
    () => savedState?.rootPath || localStorage.getItem(LEGACY_ROOT_PATH_KEY) || '',
  )
  const [extensions, setExtensions] = useState<string[]>(
    () => savedState?.extensions ?? ['.so'],
  )
  const [extOptions, setExtOptions] = useState<string[]>(
    () => Array.from(new Set(savedState?.extensions ?? ['.so'])),
  )

  const [scanning, setScanning] = useState(false)
  const [scanned, setScanned] = useState(false)
  const [treeData, setTreeData] = useState<DataNode[]>([])
  const [expandedKeys, setExpandedKeys] = useState<React.Key[]>(
    () => savedState?.expandedKeys ?? [],
  )
  const [fileMap, setFileMap] = useState<Map<string, PushScanNode>>(new Map())
  const [matchedCount, setMatchedCount] = useState(0)
  const [truncated, setTruncated] = useState(false)

  const [checkedKeys, setCheckedKeys] = useState<React.Key[]>(
    () => savedState?.checkedKeys ?? [],
  )
  const [selected, setSelected] = useState<SelectedFile[]>(
    () => savedState?.selected ?? [],
  )

  // 勾选过的文件配置缓存：树上取消勾选后仍保留已填的目标路径 / sudo / 推送标记，
  // 重新勾选时原样恢复，而不是按批量目录重新生成。
  const selectionCacheRef = useRef<Map<string, SelectedFile> | null>(null)
  if (selectionCacheRef.current === null) {
    selectionCacheRef.current = new Map(
      (savedState?.cachedSelected ?? []).map(item => [item.path, item]),
    )
  }

  const [remoteBase, setRemoteBase] = useState(
    () => savedState?.remoteBase || loadStoredWorkspace()?.push_default_remote_path || '',
  )
  const [boardType, setBoardType] = useState<'linux' | 'qnx'>(
    () => savedState?.boardType ?? 'linux',
  )
  const [tmpDir, setTmpDir] = useState(() => savedState?.tmpDir ?? '/tmp')

  const [pushing, setPushing] = useState(false)
  const [failures, setFailures] = useState<PushTreeItemResult[]>([])

  const pushCount = selected.filter(item => item.push).length
  const hasSudoItems = selected.some(item => item.push && item.useSudo)

  const runScan = async (
    rawPath: string,
    exts: string[],
    preserveSelection = false,
  ) => {
    const path = rawPath.trim()
    if (!path) { message.warning('请先填写 PC 本地路径'); return }

    setScanning(true)
    try {
      const res = await scanLocalTree(path, exts)
      const data = res.data
      const map = new Map<string, PushScanNode>()
      const rootNode = buildTreeData(data.tree, map)

      setTreeData([rootNode])
      setFileMap(map)
      setMatchedCount(data.matched_count)
      setTruncated(data.truncated)

      const dirKeys: string[] = []
      collectDirKeys(data.tree, dirKeys)
      const dirKeySet = new Set(dirKeys)

      if (preserveSelection) {
        // 恢复上次的勾选：过滤掉已不存在的文件，保留用户配置的远端路径
        setCheckedKeys(prev => prev.filter(key => {
          const text = String(key)
          return map.has(text) || dirKeySet.has(text)
        }))
        setSelected(prev => prev.filter(item => map.has(item.path)))
        setExpandedKeys(prev => {
          const kept = prev.filter(key => dirKeySet.has(String(key)))
          return kept.length > 0 ? kept : dirKeys
        })
      } else {
        setCheckedKeys([])
        setSelected([])
        setExpandedKeys(dirKeys)
      }
      setFailures([])
      setScanned(true)

      setExtOptions(prev => Array.from(
        new Set([...prev, ...exts, ...data.extensions]),
      ).sort())

      if (data.matched_count === 0) {
        message.info('该路径下未找到匹配后缀的文件')
      }
    } catch (err) {
      setScanned(false)
      setTreeData([])
      setFileMap(new Map())
      setMatchedCount(0)
      setTruncated(false)
      message.error(errorText(err, '扫描失败'))
    } finally {
      setScanning(false)
    }
  }

  // 首次挂载：按上次保存的路径和筛选条件重新扫描，并恢复勾选/远端路径配置
  useEffect(() => {
    if (!rootPath.trim()) return
    void runScan(rootPath, extensions.length > 0 ? extensions : ['.so'], true)
    // 仅在挂载时执行一次，避免后续输入触发重复扫描
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // 选择列表变化时同步到缓存（只增改不删：取消勾选仍保留填好的配置）
  useEffect(() => {
    const cache = selectionCacheRef.current
    if (!cache) return
    selected.forEach(item => cache.set(item.path, item))
  }, [selected])

  // 状态变化即写入 localStorage，刷新 / 重启后自动恢复
  useEffect(() => {
    const payload: PersistedPushState = {
      rootPath,
      extensions,
      remoteBase,
      boardType,
      tmpDir,
      checkedKeys: checkedKeys.map(String),
      selected,
      cachedSelected: Array.from(selectionCacheRef.current?.values() ?? []),
      expandedKeys: expandedKeys.map(String),
    }
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(payload))
    } catch {
      // localStorage 不可用（隐私模式 / 配额已满）时忽略
    }
  }, [rootPath, extensions, remoteBase, boardType, tmpDir, checkedKeys, selected, expandedKeys])

  const handleExtensionsChange = (next: string[]) => {
    setExtensions(next)
    if (scanned) runScan(rootPath, next)
  }

  /** 按勾选的文件更新推送列表：保留已配置的远端路径 / sudo，新增项用批量目录填充。 */
  const applyCheckedFilePaths = (filePaths: string[]) => {
    setSelected(prev => filePaths.map(path => {
      const existing = prev.find(item => item.path === path)
      if (existing) return existing
      const node = fileMap.get(path)
      // 之前在树上取消勾选过：恢复当时填好的路径与 sudo，只刷新文件元信息
      const cached = selectionCacheRef.current?.get(path)
      if (cached) {
        return {
          ...cached,
          rel: node?.rel || cached.rel,
          name: node?.name ?? cached.name,
          size: node?.size ?? cached.size,
        }
      }
      const rel = node?.rel || node?.name || path
      return {
        path,
        rel,
        name: node?.name ?? rel,
        size: node?.size ?? 0,
        remotePath: joinRemote(remoteBase, fileName(path)),
        useSudo: false,
        push: true,
      }
    }))
  }

  const handleCheck: TreeProps['onCheck'] = (checked) => {
    const keys = (Array.isArray(checked) ? checked : checked.checked).map(String)
    setCheckedKeys(keys)
    applyCheckedFilePaths(keys.filter(key => fileMap.has(key)))
  }

  /** 全选：勾选所有已扫描到的文件（目录状态由树自动推导）。 */
  const selectAllFiles = () => {
    const fileKeys = Array.from(fileMap.keys())
    if (fileKeys.length === 0) { message.warning('没有可勾选的文件'); return }
    setCheckedKeys(fileKeys)
    applyCheckedFilePaths(fileKeys)
  }

  /** 取消全选：清空勾选与推送列表。 */
  const clearSelection = () => {
    setCheckedKeys([])
    setSelected([])
  }

  const removeSelected = (path: string) => {
    const nextKeys = checkedKeys.filter(key => {
      const text = String(key)
      return text !== path && !path.startsWith(`${text}/`) && !ancestorKeys(path).includes(text)
    })
    setCheckedKeys(nextKeys)
    setSelected(prev => prev.filter(item => item.path !== path))
    // 明确从列表移除时清掉缓存，再次勾选按批量目录重新填充
    selectionCacheRef.current?.delete(path)
  }

  const updateSelected = (path: string, patch: Partial<SelectedFile>) => {
    setSelected(prev => prev.map(item => (
      item.path === path ? { ...item, ...patch } : item
    )))
  }

  const applyBaseToAll = () => {
    if (selected.length === 0) { message.warning('请先在树中勾选文件'); return }
    const base = remoteBase.trim()
    if (!base) { message.warning('请先填写批量目标目录'); return }
    setSelected(prev => prev.map(item => ({
      ...item,
      remotePath: joinRemote(base, fileName(item.path)),
    })))
    message.success(`已为 ${selected.length} 个文件填充目标路径`)
  }

  const handlePush = async () => {
    if (selected.length === 0) { message.warning('请先在树中勾选要推送的文件'); return }
    const toPush = selected.filter(item => item.push)
    if (toPush.length === 0) { message.warning('请至少勾选一个要推送的文件'); return }
    const missing = toPush.filter(item => !item.remotePath.trim())
    if (missing.length > 0) {
      message.warning(`还有 ${missing.length} 个文件未配置板端目标路径`)
      return
    }
    if (hasSudoItems && boardType === 'linux' && !tmpDir.trim()) {
      message.warning('请填写 sudo 中转目录')
      return
    }

    setPushing(true)
    setFailures([])
    try {
      const res = await pushTreeToBoard(
        toPush.map(item => ({
          local_path: item.path,
          remote_path: item.remotePath.trim(),
          use_sudo: item.useSudo,
        })),
        boardType,
        tmpDir.trim() || '/tmp',
      )
      const data = res.data
      setFailures(data.results.filter(item => !item.ok))
      if (data.fail_count === 0) {
        message.success(data.message)
      } else {
        message.warning(data.message)
      }
    } catch (err) {
      message.error(errorText(err, '文件推送失败'))
    } finally {
      setPushing(false)
    }
  }

  const columns = useMemo<ColumnsType<SelectedFile>>(() => [
    {
      title: (
        <Tooltip title="勾选后才会推送；表头可一键全选 / 全不选">
          <Space size={4}>
            <Checkbox
              checked={selected.length > 0 && pushCount === selected.length}
              indeterminate={pushCount > 0 && pushCount < selected.length}
              onChange={(e) => setSelected(prev => prev.map(item => ({
                ...item,
                push: e.target.checked,
              })))}
            />
            <span>推送</span>
          </Space>
        </Tooltip>
      ),
      key: 'push',
      width: 82,
      render: (_, item) => (
        <Checkbox
          checked={item.push}
          onChange={(e) => updateSelected(item.path, { push: e.target.checked })}
        />
      ),
    },
    {
      title: '文件',
      key: 'file',
      ellipsis: true,
      render: (_, item) => (
        <Tooltip title={item.path}>
          <Space direction="vertical" size={0}>
            <Text>{item.rel}</Text>
            <Text type="secondary" style={{ fontSize: 12 }}>{formatSize(item.size)}</Text>
          </Space>
        </Tooltip>
      ),
    },
    {
      title: '板端目标路径',
      key: 'remote',
      width: '46%',
      render: (_, item) => (
        <Input
          value={item.remotePath}
          placeholder="如 /tmp/so/ 或 /usr/lib/nvsipl_drv/libxxx.so"
          onChange={(e) => updateSelected(item.path, { remotePath: e.target.value })}
        />
      ),
    },
    {
      title: 'sudo 中转',
      key: 'sudo',
      width: 110,
      render: (_, item) => (
        <Tooltip title={boardType === 'qnx'
          ? 'QNX 不支持 sudo，需有目标目录写权限'
          : '勾选后先上传到 tmp 中转目录，再 sudo 复制到目标路径'}>
          <Checkbox
            checked={item.useSudo}
            disabled={boardType === 'qnx'}
            onChange={(e) => updateSelected(item.path, { useSudo: e.target.checked })}
          />
        </Tooltip>
      ),
    },
    {
      title: '',
      key: 'actions',
      width: 48,
      render: (_, item) => (
        <Tooltip title="从选中列表移除">
          <Button
            type="text"
            danger
            size="small"
            icon={<DeleteOutlined />}
            onClick={() => removeSelected(item.path)}
          />
        </Tooltip>
      ),
    },
  ], [boardType, checkedKeys, fileMap, remoteBase, selected, pushCount])

  return (
    <Card
      title={<><CloudUploadOutlined style={{ marginRight: 8 }} />推送文件到板端</>}
      extra={(
        <Space>
          {selected.length > 0 && (
            <Text type="secondary">
              {pushCount === selected.length
                ? `已选 ${selected.length} 个`
                : `已选 ${selected.length} 个，待推送 ${pushCount} 个`}
            </Text>
          )}
          <Button
            type="primary"
            loading={pushing}
            disabled={pushCount === 0}
            onClick={handlePush}
          >
            推送
          </Button>
        </Space>
      )}
      style={{ maxWidth: 1100 }}
    >
      <Space direction="vertical" style={{ width: '100%' }} size="middle">
        <div>
          <Text strong>PC 本地路径：</Text>
          <Space.Compact style={{ width: '100%', marginTop: 4 }}>
            <Input
              prefix={<FolderOpenOutlined />}
              placeholder="如 /media/tstj/2t/so_files/ 或 /home/user/out"
              value={rootPath}
              onChange={(e) => setRootPath(e.target.value)}
              onPressEnter={() => runScan(rootPath, extensions)}
              allowClear
            />
            <Button
              type="primary"
              icon={<SearchOutlined />}
              loading={scanning}
              onClick={() => runScan(rootPath, extensions)}
            >
              扫描
            </Button>
          </Space.Compact>
        </div>

        <div>
          <Text strong>显示的文件后缀：</Text>
          <Select
            mode="multiple"
            allowClear
            style={{ width: '100%', marginTop: 4 }}
            value={extensions}
            options={extOptions.map(ext => ({ label: ext || '(无后缀)', value: ext }))}
            onChange={handleExtensionsChange}
            tokenSeparators={[',', ' ']}
            placeholder="默认 .so，可输入其它后缀后回车添加"
          />
        </div>

        {scanned && (
          <Space size={8} wrap>
            <Tag color="blue">匹配 {matchedCount} 个文件</Tag>
            <Tag color="green">
              已选 {selected.length} 个{pushCount < selected.length ? `（待推送 ${pushCount} 个）` : ''}
            </Tag>
            {truncated && <Tag color="orange">文件过多，结果已截断</Tag>}
          </Space>
        )}

        {scanned && (
          <div style={{
            border: '1px solid #f0f0f0',
            borderRadius: 6,
            padding: 8,
            maxHeight: 380,
            overflow: 'auto',
          }}>
            <Space size={8} wrap style={{ marginBottom: 8 }}>
              <Button
                size="small"
                disabled={matchedCount === 0}
                onClick={selectAllFiles}
              >
                全选
              </Button>
              <Button
                size="small"
                disabled={selected.length === 0}
                onClick={clearSelection}
              >
                取消全选
              </Button>
              <Text type="secondary" style={{ fontSize: 12 }}>
                勾选或全选后，文件会出现在下方推送列表
              </Text>
            </Space>
            {matchedCount > 0 ? (
              <Tree
                checkable
                showIcon
                treeData={treeData}
                checkedKeys={checkedKeys}
                expandedKeys={expandedKeys}
                onExpand={(keys) => setExpandedKeys(keys)}
                onCheck={handleCheck}
                virtual
                height={360}
              />
            ) : (
              <Empty description="该路径下没有匹配后缀的文件" />
            )}
          </div>
        )}

        {selected.length > 0 && (
          <>
            <div>
              <Text strong>批量目标目录：</Text>
              <Input
                style={{ marginTop: 4 }}
                placeholder="如 /tmp/so/，所有文件直接推送到该目录（不拼接子目录）"
                value={remoteBase}
                onChange={(e) => setRemoteBase(e.target.value)}
                addonAfter={(
                  <Button type="link" size="small" onClick={applyBaseToAll} style={{ padding: 0 }}>
                    应用到全部
                  </Button>
                )}
              />
            </div>

            <div>
              <Space wrap>
                <Text strong>板端系统：</Text>
                <Radio.Group
                  value={boardType}
                  onChange={(e) => setBoardType(e.target.value)}
                >
                  <Radio value="linux">Linux（支持 sudo 中转）</Radio>
                  <Radio value="qnx">QNX</Radio>
                </Radio.Group>
                <Text strong>sudo 中转目录：</Text>
                <Tooltip title="Linux 下勾选 sudo 的文件会先上传到该目录，再用 sudo 复制到最终路径">
                  <Input
                    style={{ width: 160 }}
                    value={tmpDir}
                    disabled={boardType === 'qnx'}
                    onChange={(e) => setTmpDir(e.target.value)}
                  />
                </Tooltip>
              </Space>
            </div>

            <Table<SelectedFile>
              rowKey="path"
              size="small"
              columns={columns}
              dataSource={selected}
              pagination={selected.length > 10 ? { pageSize: 10, size: 'small' } : false}
            />
          </>
        )}

        {failures.length > 0 && (
          <Alert
            type="error"
            showIcon
            closable
            onClose={() => setFailures([])}
            message={`${failures.length} 个文件推送失败`}
            description={(
              <Space direction="vertical" size={2} style={{ width: '100%' }}>
                {failures.map(item => (
                  <Text key={item.local_path} type="danger" style={{ fontSize: 12 }}>
                    {item.local_path}: {item.message}
                  </Text>
                ))}
              </Space>
            )}
          />
        )}
      </Space>
    </Card>
  )
}
