/**
 * 说明书条目：YUV 抓图
 *
 * 只保留使用方法与注意事项。
 */
import { Card, Table, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'

const { Paragraph, Text } = Typography

/* ---------------- 样式小工具 ---------------- */

const CARD_STYLE = { marginBottom: 12, border: '1px solid #dfe1e6' } as const

function Code({ children }: { children: string }) {
  return (
    <pre
      style={{
        margin: '8px 0 0',
        padding: '10px 12px',
        background: '#f6f8fa',
        border: '1px solid #e4e7ea',
        borderRadius: 4,
        fontSize: 12,
        lineHeight: 1.7,
        overflowX: 'auto',
        whiteSpace: 'pre',
      }}
    >
      {children}
    </pre>
  )
}

function Section({ id, title, extra, children }: {
  id: string
  title: string
  extra?: string
  children: React.ReactNode
}) {
  return (
    <Card
      id={id}
      size="small"
      title={<span style={{ fontSize: 15, fontWeight: 600 }}>{title}</span>}
      extra={extra ? <Text type="secondary" style={{ fontSize: 12 }}>{extra}</Text> : null}
      style={CARD_STYLE}
      styles={{ body: { padding: '12px 16px' } }}
    >
      {children}
    </Card>
  )
}

/* ---------------- 格式表 ---------------- */

interface FormatRow {
  key: string
  name: string
  aliases: string
  usage: string
}

const FORMAT_ROWS: FormatRow[] = [
  {
    key: 'nv12',
    name: 'nv12',
    aliases: 'NV12',
    usage: '420，写尺寸即可',
  },
  {
    key: 'i420',
    name: 'i420',
    aliases: 'I420、YUV420P',
    usage: '420，写尺寸即可',
  },
  {
    key: 'yuyv',
    name: 'yuyv',
    aliases: 'YUYV、YUY2、YUYV422',
    usage: '422 打包，尺寸和格式必须都写',
  },
  {
    key: 'uyvy',
    name: 'uyvy',
    aliases: 'UYVY、UYVY422、Y422、UYNV',
    usage: '422 打包，尺寸和格式必须都写',
  },
]

const FORMAT_COLUMNS: ColumnsType<FormatRow> = [
  {
    title: '规范名',
    dataIndex: 'name',
    width: 100,
    render: (v: string) => <Tag color="blue">{v}</Tag>,
  },
  { title: '预期结果里可写的别名（不区分大小写）', dataIndex: 'aliases', width: 260 },
  { title: '写法', dataIndex: 'usage' },
]

export default function YuvCaptureManual() {
  return (
    <div>
      <Section id="usage" title="使用方法" extra="抓图 → 下载 → 本机出图">
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>① 打开下载开关。</Text>
          进入「工作区配置 → 拍图下载配置」，勾选
          <Text code>执行后下载图片到后端服务器（并清理板端）</Text>
          ，无需填写路径：后端会按「前端 IP + 测试用例文件名」自动创建图片目录。
          不开启时不会下载，也不会转 PNG。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>② 预期结果写清尺寸与格式（常见尺寸可自动识别）</Text>

        </Paragraph>
        <Code>{`# 单条标注：作用于该用例所有 .yuv
# 420（NV12 / I420）：只需写尺寸
yuv图（1920x1536）可正常查看

# 422 打包：尺寸 + 格式必须都写
yuv图（1920x1080, uyvy）可正常查看

# 多条标注：按文件名里的 cam_<序号> 匹配（序号从 0 开始）
cam0：（1920x1080, uyvy）可正常查看
cam1：（1920x1536, nv12）可正常查看`}</Code>
        <Paragraph style={{ margin: '8px 0 0', fontSize: 12 }}>
          多条标注的序号取自文件名，例如 <Text code>default_cam_10_out_0.yuv</Text>{' '}
          对应 <Text code>cam10：（...）</Text>；没写序号的标注作为默认，作用于所有未命中的 .yuv。
        </Paragraph>
        <Table<FormatRow>
          size="small"
          style={{ marginTop: 10 }}
          pagination={false}
          rowKey="key"
          columns={FORMAT_COLUMNS}
          dataSource={FORMAT_ROWS}
        />
        <Paragraph style={{ margin: '10px 0 4px' }}>
          <Text strong>③ 执行后看图。</Text>
          两处入口：
        </Paragraph>
        <Paragraph style={{ marginBottom: 2 }}>
          · <Text strong>「测试执行」页 / 「执行记录详情」页的实际结果栏</Text>：
          预期结果提到 yuv 且后端已有 PNG 时，该行出现图片按钮（弹窗标题
          <Text code>YUV 出图 - 用例ID</Text>），与 PASS/FAIL 无关。
        </Paragraph>
        <Paragraph style={{ marginBottom: 0 }}>
          · <Text strong>后端服务器图片目录</Text>：PNG 与原 .yuv 同名，放在
          <Text code>backend/runtime/case_images/&lt;前端IP&gt;/&lt;测试用例名&gt;/&lt;Sheet&gt;/&lt;case_id&gt;/</Text>
          下；前端图片弹窗里可单张下载或「下载全部图片」（zip），导出结果 Excel 时 PNG 也会内嵌到对应行的实际结果格。
        </Paragraph>
      </Section>

      <Section id="notes" title="注意事项" extra="当前实现的边界">
        <Paragraph style={{ marginBottom: 6 }}>
          1. 目前只支持 <Text code>nv12</Text> / <Text code>i420</Text> / <Text code>yuyv</Text> /{' '}
          <Text code>uyvy</Text> 四种格式。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          2. <Text strong>YUYV 与 UYVY 帧长完全相同，无法自动区分。</Text>
          不标注时一律按 yuyv 转，画面红蓝错位即可判定实际是 UYVY，需标注
          <Text code>, uyvy</Text>。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          3. 分辨率优先取对应标注里的 <Text code>宽x高</Text>；没写则按文件大小在常见
          分辨率里推断。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          4. 同一用例可写多条 <Text code>cam序号：（...）</Text> 标注，按 .yuv 文件名里的
          <Text code>cam_&lt;序号&gt;</Text> 匹配；混拍不同分辨率时建议逐路标注，
          未命中的 .yuv 会回退默认标注或按文件大小推断。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          5. 标注格式与实际帧长不符时会回退自动识别，
          此时出图可能是错的。
        </Paragraph>
        <Paragraph style={{ marginBottom: 0 }}>
          6. 图片目录由后端按「前端 IP + 测试用例文件名」自动隔离，不同前端/不同用例互不冲突，无需手工配置路径。
        </Paragraph>
      </Section>
    </div>
  )
}
