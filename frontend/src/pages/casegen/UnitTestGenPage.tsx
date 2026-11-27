/**
 * 单元测试用例 — 页面。
 *
 * 已实现：输入被测源码目录路径，由后端直接读取本机目录并识别其中的代码文件
 *        （不上传或复制源码，只返回文件清单与语言 / 行数统计）。
 * 待实现：按函数 / 类生成单元测试用例、预览与导出。
 */
import { useMemo, useState } from 'react'
import {
  Alert,
  Button,
  Card,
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
import { FolderOpenOutlined, ScanOutlined, SearchOutlined } from '@ant-design/icons'
import { isAxiosError } from 'axios'
import { scanSourceDirectory } from '../../api/casegenApi'
import type { SourceCodeFile, SourceScanResult } from '../../types/casegen'

const { Title, Paragraph, Text } = Typography

/** 扫描返回的代码文件上限，与后端 _MAX_SCAN_FILES 保持一致 */
const MAX_SCAN_FILES = 5000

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

const FILE_COLUMNS: ColumnsType<SourceCodeFile> = [
  {
    title: '文件路径',
    dataIndex: 'relative_path',
    key: 'relative_path',
    ellipsis: true,
    render: (value: string) => <Text code>{value}</Text>,
  },
  {
    title: '语言',
    dataIndex: 'language',
    key: 'language',
    width: 140,
    render: (value: string) => <Tag color={languageColor(value)}>{value}</Tag>,
  },
  {
    title: '行数',
    dataIndex: 'line_count',
    key: 'line_count',
    width: 110,
    align: 'right',
    sorter: (a, b) => (a.line_count ?? -1) - (b.line_count ?? -1),
    render: (value: number | null) =>
      value === null ? <Text type="secondary">未统计</Text> : formatNumber(value),
  },
  {
    title: '大小',
    dataIndex: 'size',
    key: 'size',
    width: 110,
    align: 'right',
    sorter: (a, b) => a.size - b.size,
    render: (value: number) => formatBytes(value),
  },
]

export default function UnitTestGenPage() {
  const [path, setPath] = useState('')
  const [scanning, setScanning] = useState(false)
  const [result, setResult] = useState<SourceScanResult | null>(null)
  const [languageFilter, setLanguageFilter] = useState('all')
  const [keyword, setKeyword] = useState('')

  const filteredFiles = useMemo(() => {
    if (!result) return []
    const kw = keyword.trim().toLowerCase()
    return result.files.filter(
      (file) =>
        (languageFilter === 'all' || file.language === languageFilter) &&
        (!kw || file.relative_path.toLowerCase().includes(kw)),
    )
  }, [result, languageFilter, keyword])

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

  return (
    <div>
      <Card style={{ marginBottom: 12 }}>
        <div>
          <Space align="center" size={8}>
            <Title level={4} style={{ margin: 0 }}>单元测试用例</Title>
            <Tag color="processing">开发中</Tag>
          </Space>
          <Paragraph type="secondary" style={{ margin: '8px 0 0' }}>
            输入被测源码目录路径，由后端直接读取本机目录并识别其中的代码文件；单元测试用例的生成与导出待后续版本实现。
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
        <Card title="扫描结果">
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
              <Space wrap style={{ marginBottom: 12 }}>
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
                  style={{ width: 260 }}
                />
                <Text type="secondary">当前展示 {formatNumber(filteredFiles.length)} 个文件</Text>
              </Space>
              <Table<SourceCodeFile>
                size="small"
                rowKey="relative_path"
                columns={FILE_COLUMNS}
                dataSource={filteredFiles}
                scroll={{ x: 720 }}
                pagination={{
                  pageSize: 20,
                  showSizeChanger: true,
                  hideOnSinglePage: filteredFiles.length <= 20,
                  showTotal: (total) => `共 ${formatNumber(total)} 个文件`,
                }}
              />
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
                <Text type="secondary">输入被测源码目录路径后点击「扫描目录」，识别结果会显示在这里</Text>
              </span>
            }
          />
        </Card>
      )}
    </div>
  )
}
