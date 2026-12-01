/**
 * 说明书条目：YUV 抓图
 *
 * 讲清 YUV 出图的配置前提、预期结果标注写法、
 * 自动识别的规则边界，以及踩坑较多的地方。
 */
import { Alert, Card, Table, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'

const { Paragraph, Text, Link } = Typography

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

/* ---------------- 数据表 ---------------- */

interface FormatRow {
  key: string
  name: string
  aliases: string
  layout: string
  bytes: string
  auto: string
}

const FORMAT_ROWS: FormatRow[] = [
  {
    key: 'nv12',
    name: 'nv12',
    aliases: 'NV12',
    layout: 'Y 平面 w*h + UV 交错平面 w*h/2（U 在前）',
    bytes: 'w*h*1.5',
    auto: '自动识别（色度行宽 ≈ w）',
  },
  {
    key: 'i420',
    name: 'i420',
    aliases: 'I420、YUV420P、YV12',
    layout: 'Y + U + V 三平面，色度各 w*h/4',
    bytes: 'w*h*1.5',
    auto: '自动识别（色度行宽 ≈ w/2）',
  },
  {
    key: 'yuyv',
    name: 'yuyv',
    aliases: 'YUYV、YUY2、YUYV422',
    layout: '打包 422，每 4 字节 Y0 U Y1 V',
    bytes: 'w*h*2',
    auto: '只能判出「422 打包」，默认给 yuyv',
  },
  {
    key: 'uyvy',
    name: 'uyvy',
    aliases: 'UYVY、UYVY422、Y422、UYNV',
    layout: '打包 422，每 4 字节 U Y0 V Y1',
    bytes: 'w*h*2',
    auto: '无法自动识别，必须标注',
  },
]

const FORMAT_COLUMNS: ColumnsType<FormatRow> = [
  {
    title: '规范名',
    dataIndex: 'name',
    width: 100,
    render: (v: string) => <Tag color="blue">{v}</Tag>,
  },
  { title: '预期结果里可写的别名（不区分大小写）', dataIndex: 'aliases', width: 240 },
  { title: '内存布局', dataIndex: 'layout' },
  { title: '单帧字节数', dataIndex: 'bytes', width: 110 },
  { title: 'auto 识别能力', dataIndex: 'auto', width: 220 },
]

interface CliRow {
  key: string
  param: string
  desc: string
  def: string
}

const CLI_ROWS: CliRow[] = [
  { key: 'input', param: 'input', desc: '输入 .yuv 文件（必填）', def: '—' },
  { key: 'wh', param: '-W / -H', desc: '宽 / 高（必须与实际出图一致）', def: '3840 / 2160' },
  {
    key: 'f',
    param: '-f',
    desc: '像素格式：auto / nv12 / i420 / yuyv / uyvy',
    def: 'auto',
  },
  { key: 'r', param: '-r', desc: '色彩范围：limited（TV range） / full（PC range）', def: 'limited' },
  { key: 'o', param: '-o', desc: '输出路径；多帧时自动追加 _0000 序号', def: '同名 .png' },
  { key: 'jpg', param: '--jpg / --quality', desc: '输出 JPG 及质量（默认 PNG）', def: 'PNG / 95' },
  { key: 'frame', param: '--frame', desc: '只转第 N 帧（从 0 开始）', def: '全部帧' },
  { key: 'max', param: '--max-frames', desc: '最多转多少帧', def: '全部帧' },
  { key: 'ac', param: '--autocontrast', desc: '对亮度做自动对比度拉伸（偏暗时用）', def: '关闭' },
]

const CLI_COLUMNS: ColumnsType<CliRow> = [
  {
    title: '参数',
    dataIndex: 'param',
    width: 170,
    render: (v: string) => <Text code>{v}</Text>,
  },
  { title: '说明', dataIndex: 'desc' },
  { title: '默认', dataIndex: 'def', width: 120 },
]

interface TroubleRow {
  key: string
  symptom: string
  reason: string
  fix: string
}

const TROUBLE_ROWS: TroubleRow[] = [
  {
    key: 'noentry',
    symptom: '实际结果栏没有图片按钮',
    reason: '未开启「执行后下载图片到 PC」（默认关闭），或该用例目录下没有 PNG',
    fix: '先开启「执行后下载图片到 PC」并填本地路径；再看执行日志里文件检查是否找到 .yuv',
  },
  {
    key: 'nopng',
    symptom: '日志提示「无法确定分辨率，已跳过 PNG 转换」',
    reason: '预期结果没写分辨率，且文件大小对不上候选分辨率表',
    fix: '在预期结果里补上「（宽x高）」，如（1288x972）',
  },
  {
    key: 'redblue',
    symptom: '红蓝互换、整体偏色',
    reason: '实际是 UYVY 被当成 YUYV；或实际是 NV21 / YV12（顺序与 NV12 / I420 相反）',
    fix: '422 必须标注 uyvy；NV21 目前不支持，需先转成 NV12 再抓图',
  },
  {
    key: 'shift',
    symptom: '图像错位、斜条纹、马赛克、上下半帧撕裂',
    reason: '分辨率或像素格式标注与实际数据不一致',
    fix: '核对板端起流打印的宽高与像素格式，按实际值写进预期结果',
  },
  {
    key: 'gray',
    symptom: '图像发灰、对比度低、高光溢出',
    reason: '色彩范围不匹配（片源 full 却按 limited 解析）',
    fix: '命令行加 --range full 单独验证；后端自动转换目前固定按 limited 解析',
  },
  {
    key: 'fallback',
    symptom: '日志出现「按 xxx 转换失败，已改用自动识别」',
    reason: '标注的格式与实际帧长不符（写错格式或写错分辨率）',
    fix: '修正标注；别把它当成转换成功，先确认出图颜色是否正常',
  },
  {
    key: 'firstonly',
    symptom: '抓了多帧，结果只看得到第一张',
    reason: '后端自动转换只处理第 0 帧',
    fix: '用命令行 --frame N / --max-frames 批量出图，或拆分用例',
  },
  {
    key: 'tooSmall',
    symptom: '报「文件太小」「不是 1.5/2 倍」',
    reason: '宽高或格式写错，算出来的单帧长度大于文件实际大小',
    fix: '按 420 = w*h*1.5、422 = w*h*2 手算核对',
  },
]

const TROUBLE_COLUMNS: ColumnsType<TroubleRow> = [
  { title: '现象', dataIndex: 'symptom', width: 240 },
  { title: '常见原因', dataIndex: 'reason', width: 300 },
  { title: '处理办法', dataIndex: 'fix' },
]

const TOC = [
  { id: 'quick-start', label: '快速开始' },
  { id: 'flow', label: '整体流程' },
  { id: 'expected', label: '预期结果怎么写' },
  { id: 'auto-detect', label: '自动识别规则' },
  { id: 'cli', label: '命令行工具' },
  { id: 'limits', label: '局限性与注意事项' },
  { id: 'trouble', label: '常见问题排查' },
  { id: 'code-map', label: '对应代码位置' },
]

export default function YuvCaptureManual() {
  return (
    <div style={{ display: 'flex', gap: 16, alignItems: 'flex-start' }}>
      {/* 左侧目录：竖向排列，随内容区滚动时吸附在顶部 */}
      <div style={{ width: 168, flex: 'none', position: 'sticky', top: 0 }}>
        <Card
          size="small"
          style={{ border: '1px solid #dfe1e6' }}
          styles={{ body: { padding: '10px 12px' } }}
        >
          <Text strong style={{ display: 'block', fontSize: 13, marginBottom: 8 }}>目录</Text>
          {TOC.map((item) => (
            <Link
              key={item.id}
              href={`#${item.id}`}
              style={{ display: 'block', fontSize: 13, lineHeight: '20px', marginBottom: 6 }}
            >
              {item.label}
            </Link>
          ))}
        </Card>
      </div>

      {/* 右侧正文 */}
      <div style={{ flex: 1, minWidth: 0 }}>
        <Section id="quick-start" title="1. 快速开始（三步）">
        <Paragraph style={{ marginBottom: 4 }}>
          <Text strong>① 打开开关。</Text>
          进入「工作区配置 → 拍图下载配置」，勾选
          <Text code>执行后下载图片到 PC（并清理板端）</Text>
          ，并填写 PC 本地保存路径。不开启时不会下载，也不会转 PNG。
        </Paragraph>
        <Paragraph style={{ marginBottom: 4 }}>
          <Text strong>② 预期结果写清尺寸与格式。</Text>
          分辨率建议一定要写；打包 422（YUYV/UYVY）必须写格式，否则识别不出来。
          两者都不写时按下面的「默认行为」处理。
        </Paragraph>
        <Code>{`yuv图（1920x1536）可正常查看
yuv图（1920x1080, uyvy）可正常查看`}</Code>
        <Paragraph style={{ margin: '8px 0 4px' }}>
          <Text strong>③ 执行后看图（两处入口，外加本地路径）。</Text>
        </Paragraph>
        <Paragraph style={{ marginBottom: 2 }}>
          · <Text strong>「测试执行」页的实际结果栏</Text>：预期结果提到 yuv 且本机已有 PNG 时，
          该行出现图片按钮（悬浮提示「查看生成的 YUV 图（PNG）」），点开弹窗标题为
          <Text code>YUV 出图 - 用例ID</Text>，可看大图。入口只看本机是否已生成 PNG，与 PASS/FAIL 无关。
        </Paragraph>
        <Paragraph style={{ marginBottom: 2 }}>
          · <Text strong>「执行记录详情」页的实际结果栏</Text>：同一个图片按钮，查看该次运行留下的图。
        </Paragraph>
        <Paragraph style={{ marginBottom: 2 }}>
          · <Text strong>工作区配置里设定的本地路径</Text>：PNG 与原 .yuv 同名，放在
          <Text code>本地路径/Sheet/case_id/</Text>
          下，可直接用系统看图工具浏览；导出结果 Excel 时 PNG 也会内嵌到对应行的实际结果格。
        </Paragraph>

        <Alert
          type="warning"
          showIcon
          style={{ marginTop: 8 }}
          message="默认行为（不配置、不标注时）"
          description={
            <>
              <div>
                · <Text strong>默认关闭。</Text>「拍图下载配置」未勾选
                <Text code>执行后下载图片到 PC（并清理板端）</Text>
                （默认未勾选）时，不下载、不转 PNG、不清理板端；勾选了但本地路径为空同样不出图，
                结果栏也就不会出现图片按钮。
              </div>
              <div>
                · <Text strong>分辨率。</Text>优先取预期结果括号内的<Text strong>第一个</Text> WxH；
                没有标注时按文件大小在 12 个常见分辨率里推断（优先正好单帧，其次面积最大）；
                两者都没有就直接跳过转图，日志提示「无法确定分辨率」。
              </div>
              <div>
                · <Text strong>像素格式。</Text>优先取标注；没有标注时读首帧自动识别：总大小为
                <Text code>w*h*2</Text> 的整数倍按 422 打包处理并<Text strong>默认取 yuyv</Text>；
                否则按 420，用色度行宽区分 <Text code>i420</Text> / <Text code>nv12</Text>。
              </div>
              <div>
                · <Text strong>色彩范围。</Text>后端自动转换固定按 limited（Y 16-235 / C 16-240）解析，
                没有 full 选项。
              </div>
              <div>
                · <Text strong>帧与输出。</Text>只转第 0 帧；PNG 与 .yuv 同名，落在设定的本地路径下，
                原 .yuv 保留不删。
              </div>
              <div>
                · <Text strong>板端清理。</Text>只在本轮下载成功后删除板端文件；下载失败不删除。
              </div>
              <div>
                · <Text strong>标注无效时回退。</Text>标注的格式转换失败会改用自动识别，日志提示
                「已改用自动识别」。
              </div>
            </>
          }
        />
      </Section>

        <Section id="flow" title="2. 整体流程" extra="从板端抓图到本机看图">
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>① 板端抓图。</Text>
          用例步骤执行带 <Text code>-f</Text> 的 nvsipl_camera 等命令，在板端目录写出
          <Text code>xxx_cam_N_out_M.yuv</Text>。若开启了「Image 存储路径（-f 参数替换）」，
          框架会把命令里的 <Text code>-f</Text> 路径统一改写到配置目录，并在执行前自动创建该目录。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>② 执行后文件检查。</Text>
          按 .raw / .yuv 后缀查找产物；配置了存储路径时同时查配置目录与命令实际写入目录。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>③ 下载到 PC。</Text>
          逐个文件用 SFTP（必要时回退 scp）下载，目录结构为
          <Text code>PC本地路径/Sheet/case_id/</Text>
          （旧布局无 Sheet 时为 <Text code>PC本地路径/case_id/</Text>）。
          下载失败的文件会单独告警，但不会中断用例。
        </Paragraph>
        <Paragraph style={{ marginBottom: 0 }}>
          <Text strong>④ 转首帧 PNG 并清理板端。</Text>
          下载成功的 <Text code>.yuv</Text> 立即在本地转出同名 <Text code>.png</Text>
          （只取第 0 帧）；随后删除板端文件，避免影响后续用例的文件检查。转换细节只进
          WebSocket 实时日志，不写入用例日志。
        </Paragraph>
      </Section>

        <Section id="expected" title="3. 预期结果怎么写（关键）" extra="写得越准，出图越稳">
        <Paragraph style={{ marginBottom: 6 }}>
          程序从预期结果文本里取两项信息：括号内的 <Text code>宽x高</Text> 和
          像素格式关键字。写法要求：<Text strong>尺寸写在括号里</Text>，允许
          <Text code>宽x高</Text>、<Text code>宽X高</Text>、<Text code>宽×高</Text>；
          宽高各 3~5 位数字；括号内可再跟格式说明，也可以只写格式不写尺寸（尺寸随后按文件大小推断）。
        </Paragraph>
        <Code>{`# 420（NV12 / I420）：只需写尺寸，格式自动识别
yuv图（1920x1536）可正常查看

# 422 打包：尺寸 + 格式必须都写
yuv图（1920x1080, uyvy）可正常查看

# 只有格式没有尺寸也行，但会走文件大小推断（可能不准）
yuv图（uyvy）可正常查看`}</Code>
        <Table<FormatRow>
          size="small"
          style={{ marginTop: 10 }}
          pagination={false}
          rowKey="key"
          columns={FORMAT_COLUMNS}
          dataSource={FORMAT_ROWS}
        />
        <Alert
          type="warning"
          showIcon
          style={{ marginTop: 8 }}
          message="注意两个匹配细节"
          description={
            <>
              <div>
                · 分辨率取预期结果全文<Text strong>第一个</Text>括号里的 WxH。若正文另写了
                「（3840x2160）sensor 原生分辨率」，会被先取到，导致按错误尺寸切帧。
              </div>
              <div>
                · 格式名是<Text strong>全文</Text>匹配，不要求写在尺寸括号里。正文里出现
                <Text code>nv12</Text> 等字样就会被当成标注，建议与尺寸写在同一个括号内以免歧义。
              </div>
            </>
          }
        />
      </Section>

        <Section id="auto-detect" title="4. 自动识别规则（没写标注时会怎样）">
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>分辨率：</Text>
          先看标注；没有标注则按文件大小反推，只在下列常见车载分辨率里找能整除的候选，
          优先「正好单帧」，其次「面积最大」：
        </Paragraph>
        <Code>{`1920x1536 (IMX623)   3840x2160 (IMX728)   1920x1080   1280x720
1280x960              2560x1440             2592x1944   2880x1860
3840x1920             2048x1536             1920x1200   2560x1920`}</Code>
        <Paragraph style={{ margin: '8px 0 6px' }}>
          <Text strong>像素格式：</Text>
          先看标注；没有标注时读第一帧做统计判断：
        </Paragraph>
        <Paragraph style={{ marginBottom: 4 }}>
          · 总大小能被 <Text code>w*h*2</Text> 整除 → 判为 422 打包，格式默认 <Text code>yuyv</Text>
          （YUYV 与 UYVY 帧长完全相同，无法区分）。
        </Paragraph>
        <Paragraph style={{ marginBottom: 4 }}>
          · 否则必须能被 <Text code>w*h*1.5</Text> 整除，再比较色度区的行间相关性：
          按 <Text code>w/2</Text> 平移的平均差明显小于按 <Text code>w</Text> 平移 → <Text code>i420</Text>，否则 → <Text code>nv12</Text>。
        </Paragraph>
        <Paragraph style={{ marginBottom: 0 }} type="secondary">
          标注的格式若与实际帧长不符导致转换失败，会回退自动识别再试一次，并在日志里提示
          「已改用自动识别」。
        </Paragraph>
      </Section>

        <Section id="cli" title="5. 命令行工具 yuv2img.py" extra="批量转换 / 手工排查用">
        <Paragraph style={{ marginBottom: 0 }}>
          脚本位于 <Text code>backend/app/core/yuv2img.py</Text>，纯标准库也能跑（无 Pillow 时改用内置编码器，
          仅支持单帧 PNG，且 <Text code>--autocontrast</Text> 无效）。
        </Paragraph>
        <Table<CliRow>
          size="small"
          style={{ marginTop: 10 }}
          pagination={false}
          rowKey="key"
          columns={CLI_COLUMNS}
          dataSource={CLI_ROWS}
        />
        <Paragraph style={{ margin: '10px 0 0' }}>
          <Text strong>常用示例：</Text>
        </Paragraph>
        <Code>{`# 自动识别 420 家族，转第一张 PNG
python3 yuv2img.py in.yuv -W 3840 -H 2160

# 明确 I420（色度平面 V 在后）
python3 yuv2img.py in.yuv -W 1920 -H 1080 -f i420 -o out.png

# UYVY 打包 422，取第 2 帧存 JPG
python3 yuv2img.py in.yuv -W 1920 -H 1080 -f uyvy --frame 2 --jpg

# 片源是全范围（PC range），或画面偏暗
python3 yuv2img.py in.yuv -W 1920 -H 1080 --range full --autocontrast`}</Code>
      </Section>

        <Section id="limits" title="6. 局限性与注意事项" extra="当前实现的边界">
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 10 }}
          message="只支持 4 种像素格式：nv12 / i420 / yuyv / uyvy。"
          description={
            <>
              不支持 NV21、严格顺序的 YV12、NV16/NV61（422 半平面）、YUV422P/I422（422 三平面）、
              YUV444，以及 P010/P210 等 10/12bit 格式。
            </>
          }
        />
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>1. 别名表里 YV12 被映射成了 I420。</Text>
          两者色度平面顺序相反（YV12 是 V 在前）。写 <Text code>YV12</Text> 大概率得到偏色图，
          建议不要使用该别名；按板端实际顺序写 <Text code>I420</Text>，或先确认再标注。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>2. NV21 会被悄悄当成 NV12。</Text>
          NV21 没有别名，自动识别也只能判出「420 + 色度行宽 = w」，
          结果 Cb/Cr 互换、红蓝偏色。需要先让板端按 NV12 抓图，或补转换支持。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>3. 422 打包永远认不出「是 YUYV 还是 UYVY」。</Text>
          必须标注 <Text code>, uyvy</Text>；未标注时一律按 yuyv 转，画面红蓝错位即可判定实际是 UYVY。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>4. 分辨率来源只有两条：标注，或 12 个候选分辨率。</Text>
          自定义分辨率（裁切 ROI、1288x972 之类）必须写标注，否则直接跳过出图并提示
          「无法确定分辨率」。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>5. 按文件大小推断尺寸会撞车。</Text>
          例如单帧 1920x1080 的 YUYV 恰好是 4,147,200 字节，与 1280x720 的 3 帧 420 数据等长，
          未标注时会被推成 1280x720 三帧，出图错位。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>6. 多帧 420 数据可能被误判成 422。</Text>
          当 420 帧数是 4 的倍数时，总大小同样能被 <Text code>w*h*2</Text> 整除，自动识别会先判成
          yuyv。批量转换时请显式 <Text code>-f i420</Text>（或 <Text code>-f nv12</Text>）。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>7. 后端自动转换只出首帧。</Text>
          要看第 2 帧及之后、或一次导出一串帧，请用命令行的
          <Text code>--frame</Text> / <Text code>--max-frames</Text>。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>8. 色彩范围固定按 limited 解析。</Text>
          后端自动转换不读标注、无 <Text code>--range</Text> 等价参数；片源为 full range 时会发灰。
          先用命令行 <Text code>--range full</Text> 验证，必要时再扩展后端。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>9. 同一用例内的多个 .yuv 共用同一组标注。</Text>
          该用例混拍不同分辨率时，会按同一个宽高切帧；请把不同分辨率的抓图拆到不同用例，
          或只用命令行分别转。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>10. 422 打包要求宽为正偶数。</Text>
          色度平面按 <Text code>w/2</Text> 建，宽度为奇数会花屏。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>11. 标注格式无效时会静默回退。</Text>
          日志出现「已改用自动识别」说明标注与实际数据不符，此时出图可能是错的，
          不要只看「有图」就判定通过。
        </Paragraph>
        <Paragraph style={{ marginBottom: 0 }}>
          <Text strong>12. 未下载成功就不会出图。</Text>
          下载依赖工作区配置的路径与 SSH 可用性；下载成功后板端文件即被删除，
          本机是唯一副本（后续可在「文件清理」里按策略回收）。
        </Paragraph>
      </Section>

        <Section id="trouble" title="7. 常见问题排查">
        <Table<TroubleRow>
          size="small"
          pagination={false}
          rowKey="key"
          columns={TROUBLE_COLUMNS}
          dataSource={TROUBLE_ROWS}
        />
      </Section>

        <Section id="code-map" title="8. 对应代码位置" extra="维护者参考">
        <Paragraph style={{ marginBottom: 4 }}>
          · 转换、格式判断、分辨率推断：<Text code>backend/app/core/yuv2img.py</Text>
        </Paragraph>
        <Paragraph style={{ marginBottom: 4 }}>
          · 执行后下载 + 自动转 PNG + 标注解析：<Text code>backend/app/core/executor_adapter.py</Text>
          （<Text code>_download_and_cleanup_files</Text> / <Text code>_convert_yuv_to_png</Text>，
          标注正则与别名表在其文件头部）
        </Paragraph>
        <Paragraph style={{ marginBottom: 0 }}>
          · 前端图片列表接口：<Text code>GET /api/cases/images</Text>（同名 .yuv 作为 PNG 的来源标注）。
        </Paragraph>
        </Section>
      </div>
    </div>
  )
}
