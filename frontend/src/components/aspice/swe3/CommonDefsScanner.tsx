/**
 * SWE.3 第 13 章 —— 自动识别面板。
 *
 * 用户在此直接选工程文件（不离开第 13 章），后端规则识别五类：
 *   常量 / 变量 / 枚举 / 结构体 / 配置文件，AI 只补说明。
 * 结果直接并入 `swe3.common_defs`（导出时第 13 章读的就是这份），
 * 用户在下面的各 Tab 里可继续改。
 */
import { useEffect, useMemo, useState } from 'react'
import {
  Alert, Button, Empty, Input, Space, Tag, Tree, message, Spin, Typography,
} from 'antd'
import type { DataNode } from 'antd/es/tree'
import {
  FileSearchOutlined, ReloadOutlined, SearchOutlined,
  FolderOutlined, FileTextOutlined,
} from '@ant-design/icons'
import type { Swe3CommonDefs } from '../../../types/aspice'
import { listCommonDefFiles, scanCommonDefs } from '../../../api/aspiceApi'

interface Props {
  projectId: string | null
  /** 工程代码已上传的文件数；undefined/0 表示还没上传。
   *  作为 reloadKey：上传完成后父组件刷新 store，这里据此重新拉文件列表。 */
  engineeringFiles?: number
  onScanned: (cd: Swe3CommonDefs) => void
}

interface FileRow { path: string; kind: 'source' | 'config' }

/** 把扁平路径列表组装成 antd Tree 的节点树。 */
function buildTree(files: FileRow[]): DataNode[] {
  type Dir = { children: Map<string, Dir>; files: FileRow[] }
  const root: Dir = { children: new Map(), files: [] }
  for (const f of files) {
    const parts = f.path.split('/')
    let cur = root
    for (const seg of parts.slice(0, -1)) {
      let next = cur.children.get(seg)
      if (!next) { next = { children: new Map(), files: [] }; cur.children.set(seg, next) }
      cur = next
    }
    cur.files.push(f)
  }
  const toNodes = (dir: Dir, prefix: string): DataNode[] => {
    const dirs = [...dir.children.entries()].sort(([a], [b]) => a.localeCompare(b))
      .map(([name, sub]) => ({
        key: `d:${prefix}${name}`,
        title: name,
        icon: <FolderOutlined />,
        children: toNodes(sub, `${prefix}${name}/`),
      }))
    const fls = dir.files.sort((a, b) => a.path.localeCompare(b.path)).map((f) => ({
      key: f.path,
      title: (
        <span>
          {f.path.split('/').pop()}
          {f.kind === 'config' && <Tag color="orange" style={{ marginLeft: 6 }}>配置</Tag>}
        </span>
      ),
      icon: <FileTextOutlined />,
      isLeaf: true,
    }))
    return [...dirs, ...fls]
  }
  return toNodes(root, '')
}

export default function CommonDefsScanner({ projectId, engineeringFiles, onScanned }: Props) {
  const [files, setFiles] = useState<FileRow[]>([])
  const [loading, setLoading] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const [keyword, setKeyword] = useState('')
  const [checked, setChecked] = useState<string[]>([])
  const [scanning, setScanning] = useState(false)
  const [expanded, setExpanded] = useState<string[]>([])

  const load = async (kw = '') => {
    if (!projectId) return
    setLoading(true)
    try {
      const res = await listCommonDefFiles(projectId, kw)
      setFiles(res.data.files || [])
      setLoaded(true)
      if (!expanded.length) {
        setExpanded([...new Set((res.data.files || []).map((f) => {
          const parts = f.path.split('/')
          return parts.length > 1 ? `d:${parts[0]}` : ''
        }).filter(Boolean))].slice(0, 20))
      }
    } catch (e: any) {
      message.error(e?.response?.data?.detail || '读取工程文件失败（是否已上传工程代码？）')
    } finally {
      setLoading(false)
    }
  }

  // 工程上传完成（engineeringFiles 变化）后自动重新拉取；否则面板会停在"暂无文件"
  useEffect(() => { load() }, [projectId, engineeringFiles])

  const treeData = useMemo(() => buildTree(files), [files])

  // 过滤关键词后自动展开所有目录
  useEffect(() => {
    if (!keyword.trim()) return
    const dirs = new Set<string>()
    files.forEach((f) => {
      const parts = f.path.split('/')
      let acc = ''
      parts.slice(0, -1).forEach((p) => { acc += p; dirs.add(`d:${acc}`); acc += '/' })
    })
    setExpanded([...dirs])
  }, [files, keyword])

  const handleScan = async () => {
    if (!projectId) return
    if (!checked.length) { message.warning('请先勾选文件'); return }
    setScanning(true)
    try {
      const res = await scanCommonDefs(projectId, checked, true)
      const cd = res.data.common_defs
      onScanned(cd)
      const n = ['constants', 'variables', 'enums', 'structures', 'config_files']
        .map((k) => (cd as any)[k]?.length || 0)
      message.success(
        `识别完成：常量 ${n[0]} / 变量 ${n[1]} / 枚举 ${n[2]} / 结构体 ${n[3]} / 配置文件 ${n[4]}`,
      )
      if (!res.data.ai_ok) message.info('AI 未生成说明，可在下方 Tab 手填')
      if (res.data.skipped?.length) {
        message.warning(`${res.data.skipped.length} 个文件未识别（见下方提示）`)
      }
    } catch (e: any) {
      message.error(e?.response?.data?.detail || '识别失败')
    } finally {
      setScanning(false)
    }
  }

  const onCheck = (keys: any) => {
    // 只保留文件 key（目录 key 以 'd:' 开头）
    setChecked((keys as string[]).filter((k) => !k.startsWith('d:')))
  }

  return (
    <Space direction="vertical" style={{ width: '100%', marginBottom: 12 }}>
      <Alert type="info" showIcon
        message="在第 13 章直接选文件，自动识别常量 / 变量 / 枚举 / 结构体 / 配置文件"
        description={
          <span>
            勾选一个或多个源码/配置文件（可多目录），点「自动识别」。规则负责抽出名字、类型、取值、
            枚举值、结构体字段和配置文件位置；AI 只补写中文说明。结果会并入下方各 Tab，可继续手工修改。
          </span>
        } />
      <Space wrap>
        <Input allowClear
          prefix={<SearchOutlined />}
          style={{ width: 280 }}
          placeholder="按文件名/路径过滤，如 config、a.h"
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
          onPressEnter={() => load(keyword)} />
        <Button icon={<ReloadOutlined />} loading={loading} onClick={() => load(keyword)}>刷新文件</Button>
        <Tag color="blue">已选 {checked.length} 个</Tag>
        <Button size="small" onClick={() => setChecked([])} disabled={!checked.length}>清空选择</Button>
        <Button type="primary" icon={<FileSearchOutlined />}
          loading={scanning} onClick={handleScan}>自动识别</Button>
      </Space>
      <Spin spinning={loading}>
        {files.length === 0 ? (
          <Empty description={
            !engineeringFiles
              ? '工程代码尚未上传，请先在上方「🗂 工程代码上传」导入'
              : keyword.trim()
                ? `没有匹配「${keyword.trim()}」的文件，试试清空关键词`
                : loaded ? '工程里没有可识别的源码/配置文件' : '读取中…'
          } />
        ) : (
          <div style={{ maxHeight: 320, overflow: 'auto', border: '1px solid #f0f0f0',
                        borderRadius: 6, padding: 8 }}>
            <Tree
              checkable
              selectable={false}
              showIcon
              treeData={treeData}
              checkedKeys={checked}
              expandedKeys={expanded}
              onExpand={(k) => setExpanded(k as string[])}
              onCheck={onCheck}
            />
          </div>
        )}
      </Spin>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        支持 .h/.hpp/.c/.cpp 等源码，以及 .ini/.json/.xml/.yaml/.csv/.xlsx 等配置与参数文件。
      </Typography.Text>
    </Space>
  )
}
