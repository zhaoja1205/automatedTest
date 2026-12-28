/**
 * 说明书条目：工作区配置
 *
 * 说明「软件测试 → 工作区配置」各分组字段的作用、默认值与生效时机，
 * 以及单元测试报告复用的工作区字段。
 * 字段与行为以 WorkspaceConfigPage / WorkspaceConfig 为准，配置项调整时同步维护。
 */
import { Card, Table, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'

const { Paragraph, Text } = Typography

/* ---------------- 样式小工具 ---------------- */

const CARD_STYLE = { marginBottom: 12, border: '1px solid #dfe1e6' } as const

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

/* ---------------- 字段表 ---------------- */

interface FieldRow {
  key: string
  name: string
  desc: React.ReactNode
}

function fieldColumns(nameWidth = 190): ColumnsType<FieldRow> {
  return [
    {
      title: '配置项',
      dataIndex: 'name',
      width: nameWidth,
      render: (v: string) => <Tag color="blue">{v}</Tag>,
    },
    { title: '说明', dataIndex: 'desc' },
  ]
}

interface ParamRow {
  key: string
  name: string
  defaultValue: string
  desc: React.ReactNode
}

const PARAM_COLUMNS: ColumnsType<ParamRow> = [
  { title: '设置项', dataIndex: 'name', width: 200 },
  {
    title: '默认值',
    dataIndex: 'defaultValue',
    width: 110,
    render: (v: string) => <Text code>{v}</Text>,
  },
  { title: '说明', dataIndex: 'desc' },
]

const BASIC_ROWS: FieldRow[] = [
  {
    key: 'tester',
    name: '测试人员',
    desc: (
      <>
        写入结果 Excel 的「测试人员 / 实施者」列与 BugList 的 Tester 列，也用于执行历史与测试报告。
        下载结果时，已执行用例的测试人员以该值为准；未填写时回退到会话记录或用例自带的值。
      </>
    ),
  },
  {
    key: 'version',
    name: '测试版本',
    desc: (
      <>
        用例自身未填写「测试版本」时，执行时自动填入该值；同时用于 BugList 的 Version 列、
        测试报告标题与执行历史。用例已填写时保留用例原值。
      </>
    ),
  },
  {
    key: 'remote-path',
    name: '远程工作路径',
    desc: (
      <>
        板端执行测试命令的工作目录：各终端建立后先切换到该目录。
        步骤中的「进入测试目录 / 进入调试目录 / 进入目录 / 进入工作目录」也优先切到此路径，
        未配置时才取步骤文本里的绝对路径。命令预览与步骤规则中提到的「默认远端路径」即此项。
      </>
    ),
  },
]

const OVERRIDE_ROWS: FieldRow[] = [
  {
    key: 'nito',
    name: '启用 Nito 路径覆盖',
    desc: (
      <>
        开启并填写「板端 nito 路径」后，命令中 <Text code>--nito</Text> 后的路径统一替换为配置路径
        （<Text code>./</Text>、相对路径、旧绝对路径都会替换），并自动在末尾补 <Text code>/</Text>。
        用于统一指定板端 nito 库位置。
      </>
    ),
  },
  {
    key: 'image-storage',
    name: '启用 Image 存储路径',
    desc: (
      <>
        开启并填写「板端图像存储目录」后，拍照命令中 <Text code>-f</Text> 后的路径替换为该目录
        （自动补 <Text code>/</Text>），拍照文件名前缀仍会自动补充 <Text code>default</Text> /{' '}
        <Text code>rotate</Text>。每次执行首次用例前会在板端 <Text code>mkdir -p</Text> 该目录
        （失败时尝试 sudo）；执行前清空历史产物与执行后查找生成文件都优先使用该目录。
      </>
    ),
  },
]

const LOG_ROWS: FieldRow[] = [
  {
    key: 'case-log-max-kb',
    name: '执行日志上限 (KB)',
    desc: (
      <>
        默认 <Text code>2048</Text>，最小 <Text code>0</Text>（表示不限制）。
        作用于每条用例执行结果保存到 <Text code>logs/</Text> 下的日志文件：超过上限时从后往前截取，
        只保留末尾（最近输出），并在开头写入「前部已截断」标记；多终端日志按终端均分预算，
        尽量保留每个终端的标题与末尾输出。追加写入时按合并后的总长度计算，文件不会超过上限。
      </>
    ),
  },
  {
    key: 'log-archive-enabled',
    name: '启用日志归档',
    desc: (
      <>
        默认关闭。开启后，每次执行时把每条用例的<Text strong>完整日志</Text>
        （不受「执行日志上限」截断）另存一份到归档目录，实时日志中会提示「完整日志已归档到 …」；
        本次执行的过程日志（「执行日志」页的内容）也会写入归档目录的{' '}
        <Text code>执行日志/</Text> 子目录，与板端原始日志放在同一归档根下。
      </>
    ),
  },
  {
    key: 'log-archive-path',
    name: '归档目录',
    desc: (
      <>
        PC 本地目录，支持 <Text code>~</Text> 与相对路径，目录不存在会自动创建。归档结构为{' '}
        <Text code>&lt;归档目录&gt;/&lt;Sheet&gt;/&lt;用例编号&gt;/&lt;执行时间 YYYYMMDD_HHMMSS&gt;/</Text>：
        每次执行在单条用例文件夹内部再建一个时间子文件夹，里面写出{' '}
        <Text code>&lt;时间戳&gt;.log</Text>，并复制多终端日志（
        <Text code>&lt;时间戳&gt;.&lt;终端&gt;.term.log</Text>）与终端清单（
        <Text code>&lt;时间戳&gt;.terminals.json</Text>）；本次执行的过程日志写入{' '}
        <Text code>&lt;归档目录&gt;/执行日志/&lt;时间戳&gt;_&lt;run_id&gt;.log</Text>（同名{' '}
        <Text code>.json</Text> 元数据），与板端原始日志在同一归档根下；同秒重名自动追加序号，重复执行不会覆盖历史日志。
        Sheet 为空时不加 Sheet 层；目录名中的非法字符会替换为 <Text code>_</Text>，超长截断为 60 字符，
        用例编号为空时回退为「未命名用例」。点击「检查目录」会尝试创建目录并写入探针文件验证可写，
        提示 <Text code>~</Text> 展开后的实际绝对路径。归档失败只打印预警信息，不影响执行与判定。
      </>
    ),
  },
  {
    key: 'log-remark-max-lines',
    name: '备注最大日志行数',
    desc: (
      <>
        默认 <Text code>0</Text>（不限制），可设 <Text code>0~1000000</Text>。
        只保留「备注」列日志末尾的这么多行（从后往前截取，开头标注省略行数）；多终端按终端均分。
        作用于「备注」列的日志图片与日志文本框，不影响执行日志文件本身。
      </>
    ),
  },
]

const IMAGE_ROWS: ParamRow[] = [
  {
    key: 'render-width',
    name: '渲染分辨率宽度 (px)',
    defaultValue: '400',
    desc: <>日志图片先按该宽度渲染，可设 <Text code>200~1200</Text>。</>,
  },
  {
    key: 'display-width',
    name: 'Excel 显示宽度 (px)',
    defaultValue: '320',
    desc: <>渲染后的图片缩放到该宽度显示在 Excel 中，可设 <Text code>100~800</Text>。</>,
  },
  {
    key: 'max-height',
    name: '图片最大高度 (px)',
    defaultValue: '520',
    desc: (
      <>
        可设 <Text code>120~1200</Text>。未开启完整日志时生效：超过最大高度的部分只保留命令、
        AI 证据和末尾结论；多终端时按终端数量均分高度（每个终端至少 120 px）。
      </>
    ),
  },
  {
    key: 'padding',
    name: '备注图片留白 (px)',
    defaultValue: '12',
    desc: <>备注单元格内图片距上 / 左 / 右 / 下各留出该像素，可设 <Text code>0~60</Text>。</>,
  },
  {
    key: 'gap',
    name: '备注多图间距 (px)',
    defaultValue: '16',
    desc: (
      <>
        同一「备注」单元格内日志图与用例截图等多张图片之间的间距，可设 <Text code>0~100</Text>。
      </>
    ),
  },
  {
    key: 'full-text',
    name: '渲染完整日志文本',
    defaultValue: '关闭',
    desc: (
      <>
        勾选后不省略任何日志行，图片高度随日志行数增长；此时「图片最大高度」只用于估算字号，
        不再截断内容。
      </>
    ),
  },
  {
    key: 'full-text-scale',
    name: '完整日志缩放 (%)',
    defaultValue: '100',
    desc: (
      <>
        仅在勾选「渲染完整日志文本」时显示，可设 <Text code>10~100</Text>：
        100 表示填满单元格行高上限；调小则图片更矮、字号更小，避免备注列过高。
      </>
    ),
  },
]

export default function WorkspaceConfigManual() {
  return (
    <div>
      <Section id="overview" title="入口与生效方式" extra="软件测试 → 工作区配置">
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>入口：</Text>「配置 → 工作区配置」。页面包含基础信息、路径覆盖配置、
          拍图下载配置、执行复位配置、日志备注配置、报告生成配置、文件清理与推送默认配置、单元测试配置、
          AI 判定配置九个部分。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>保存：</Text>修改后点击右上角「保存配置」。配置会写入浏览器本地存储并同步到后端会话，
          刷新页面、新开标签页或重启浏览器后会自动恢复，并在打开页面时以浏览器本地保存的值优先、
          自动同步回后端，保证页面显示与执行使用同一份配置。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>生效时机：</Text>执行测试使用<Text strong>开始执行时</Text>的配置快照，
          执行过程中再修改保存的配置对正在运行的任务不生效，下次执行生效；下载结果时读取当时已保存的最新配置
          （备注列日志格式与图片参数、BugList、测试人员等）。命令预览会按当前配置展示改写后的命令。
        </Paragraph>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          未点击「保存配置」的修改不会参与执行、预览与下载。
        </Paragraph>
      </Section>

      <Section id="basic" title="基础信息" extra="测试人员 / 测试版本 / 远程工作路径">
        <Table<FieldRow>
          size="small"
          pagination={false}
          rowKey="key"
          columns={fieldColumns()}
          dataSource={BASIC_ROWS}
        />
      </Section>

      <Section id="paths" title="路径覆盖配置" extra="统一替换用例中的路径">
        <Paragraph style={{ marginBottom: 8 }}>
          当用例中的路径需要统一替换时，展开「路径覆盖配置」并启用对应开关。开关开启但路径留空时不生效。
          覆盖后的命令可在用例的「命令预览」中查看（预览不显示 sudo 密码）。
        </Paragraph>
        <Table<FieldRow>
          size="small"
          pagination={false}
          rowKey="key"
          columns={fieldColumns()}
          dataSource={OVERRIDE_ROWS}
        />
      </Section>

      <Section id="download" title="拍图下载配置" extra="执行后下载图片到后端服务器并清理板端">
        <Paragraph style={{ marginBottom: 8 }}>
          展开「拍图下载配置」，勾选 <Text code>执行后下载图片到后端服务器（并清理板端）</Text>。
          前端无需填写保存路径：后端会根据「前端 IP + 测试用例文件名 + Sheet + case_id」自动创建目录并保存。
          启用后，当预期结果涉及文件检查（如 <Text code>.yuv</Text> /{' '}
          <Text code>.raw</Text> / <Text code>.png</Text> 等）且板端检测到本次生成的产物时：
        </Paragraph>
        <ol style={{ margin: '0 0 8px', paddingLeft: 22, lineHeight: 1.9 }}>
          <li>
            通过 SFTP（必要时回退 scp）把产物下载到后端服务器的图片目录
            （默认位于 <Text code>backend/runtime/case_images/&lt;前端IP&gt;/&lt;测试用例名&gt;/&lt;Sheet&gt;/&lt;case_id&gt;/</Text>，
            Sheet 为空时回退为 <Text code>&lt;前端IP&gt;/&lt;测试用例名&gt;/&lt;case_id&gt;/</Text>）。
          </li>
          <li>
            <Text code>.yuv</Text> 会按预期结果里的标注自动转出同名 <Text code>.png</Text> 首帧，
            详细写法见「YUV 抓图」条目。
          </li>
          <li>
            下载成功后删除板端本次产物，避免影响后续用例的判定；下载失败时保留板端文件并提示。
          </li>
        </ol>
        <Paragraph style={{ marginBottom: 0 }}>
          前端可通过图片弹窗查看、单张下载或打包下载该用例的图片；
          导出结果 Excel 时，后端对应用例目录里的 PNG 也会内嵌到该行的「实际结果」格。
          不开启该开关时不会下载，也不会转 PNG。
        </Paragraph>
      </Section>

      <Section id="log" title="日志备注配置 · 日志上限与归档" extra="执行日志文件与完整日志归档">
        <Table<FieldRow>
          size="small"
          pagination={false}
          rowKey="key"
          columns={fieldColumns()}
          dataSource={LOG_ROWS}
        />
        <Paragraph type="secondary" style={{ marginTop: 8, marginBottom: 0, fontSize: 12 }}>
          「执行日志上限」与「日志归档」互不影响：归档文件始终保存完整日志，上限只作用于{' '}
          <Text code>logs/</Text> 下的内部日志文件。
        </Paragraph>
      </Section>

      <Section id="remark" title="日志备注配置 · 备注列日志格式" extra="仅影响下载结果的「备注」列">
        <Paragraph style={{ marginBottom: 8 }}>
          「备注列日志格式」提供 <Tag color="blue">图片</Tag> 与 <Tag color="green">文字</Tag>{' '}
          两种输出方式，只作用于下载结果 Excel 中每条用例的「备注」列；执行日志文件本身不受影响。
          修改后在下一次「下载结果」时生效。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>图片模式（默认）</Text>
        </Paragraph>
        <Table<ParamRow>
          size="small"
          pagination={false}
          rowKey="key"
          columns={PARAM_COLUMNS}
          dataSource={IMAGE_ROWS}
        />
        <Paragraph style={{ margin: '8px 0 0', fontSize: 12 }} type="secondary">
          图片按终端分别渲染并纵向堆叠在同一「备注」单元格内（图片顶部标注终端名），
          多终端时按终端数量均分高度与行数；图片嵌入成功后单元格里的日志文字会被清空，
          渲染失败时保留文字兜底。
        </Paragraph>

        <Paragraph style={{ margin: '14px 0 6px' }}>
          <Text strong>文字模式</Text>
        </Paragraph>
        <Table<FieldRow>
          size="small"
          pagination={false}
          rowKey="key"
          columns={fieldColumns(160)}
          dataSource={[
            {
              key: 'text-box-width',
              name: '文本框宽度 (px)',
              desc: (
                <>
                  默认 <Text code>360</Text>，可设 <Text code>160~800</Text>。
                  在「备注」单元格里创建文本框写入日志全文（多终端按 <Text code>===== 终端 =====</Text>{' '}
                  分段），不占用单元格文本，也不生成图片；字号在 6~12 pt 之间按宽度与日志行数自适应缩小，
                  文本框高度不超过 Excel 行高上限，超出部分隐藏，拖动放大文本框即可查看后面的日志。
                </>
              ),
            },
          ]}
        />
        <Paragraph type="secondary" style={{ marginTop: 8, marginBottom: 0, fontSize: 12 }}>
          「备注最大日志行数」对图片与文字两种模式都生效；各数值超出允许范围时会被限制到区间内。
        </Paragraph>
      </Section>

      <Section id="report" title="报告生成配置" extra="下载结果时登记 BugList">
        <Table<FieldRow>
          size="small"
          pagination={false}
          rowKey="key"
          columns={fieldColumns()}
          dataSource={[
            {
              key: 'generate-bug-list',
              name: '下载结果时生成 BugList',
              desc: (
                <>
                  默认开启。开启后，执行结束时由 AI 为失败用例生成 Bug 描述与 Severity；
                  下载结果报告时把失败用例登记到「BugList统计」页：Bug ID 固定为{' '}
                  <Text code>BUG-&lt;用例编号&gt;</Text>，同一用例重复失败时更新原条目并保留人工维护的
                  No. / Status / Effective，Tester 取工作区配置的测试人员，Version 优先取用例的测试版本
                  （未填写时为工作区配置的测试版本）。关闭后下载副本保留工作簿原有的
                  BugList 内容，也不再调用 AI 生成 Bug 描述。
                </>
              ),
            },
          ]}
        />
        <Paragraph type="secondary" style={{ marginTop: 8, marginBottom: 0, fontSize: 12 }}>
          BugList 只在下载时写入下载副本，不修改原结果文件；只覆盖选中用例下载时不登记，
          其它工作表、BugList 与「数据统计」页保持原样。
        </Paragraph>
      </Section>

      <Section id="judge" title="AI 判定配置" extra="控制交给 AI 的日志长度">
        <Table<FieldRow>
          size="small"
          pagination={false}
          rowKey="key"
          columns={fieldColumns()}
          dataSource={[
            {
              key: 'judge-log-max-kb',
              name: '判定日志上限 (KB)',
              desc: (
                <>
                  默认 <Text code>0</Text>（不限制）。日志超过上限时从末尾截取，只保留最近的输出再交给 AI；
                  执行过程中的 AI 判定与用例的「AI 重新判定」都生效。执行判定截断时实时日志会提示
                  「判定仅使用末尾 N KB」。
                </>
              ),
            },
          ]}
        />
      </Section>

      <Section id="reset" title="执行复位配置" extra="每条用例执行结束后执行一次复位">
        <Paragraph style={{ marginBottom: 8 }}>
          展开「执行复位配置」，勾选 <Text code>执行完每条用例后复位</Text> 后在「复位步骤」中
          填写复位命令（写法和解析规则与用例的「测试步骤」完全相同，按序号分行，支持多终端、
          等待、交互输入、路径覆盖等，同样经过 sudo 注入与路径替换）。
        </Paragraph>
        <Table<FieldRow>
          size="small"
          pagination={false}
          rowKey="key"
          columns={fieldColumns()}
          dataSource={[
            {
              key: 'reset-enabled',
              name: '执行完每条用例后复位',
              desc: (
                <>
                  默认关闭。开启后，每执行完一条用例（包括 NA 用例）都会按复位步骤执行一次复位，
                  再继续执行下一条；复位在一个新建立的终端会话中执行，结束后自动关闭，
                  不复用也不影响用例自己的终端会话。关闭则完全不执行复位。开启但复位步骤留空时
                  只在执行日志中提示一次并跳过。
                </>
              ),
            },
            {
              key: 'reset-steps',
              name: '复位步骤',
              desc: (
                <>
                  复位命令文本，仅在勾选「执行完每条用例后复位」时显示。写法和用例「测试步骤」一致，
                  例如：
                  <Text code>1、终端A：./reset.sh</Text>、
                  <Text code>2、等待2秒</Text>、
                  <Text code>3、输入 gc 0</Text>。
                  点击「查看将执行的复位命令」可按当前填写的文本预览实际下发到板端的命令（不执行、不连接 SSH）。
                </>
              ),
            },
          ]}
        />
        <Paragraph style={{ marginTop: 8, marginBottom: 0, fontSize: 12 }} type="secondary">
          复位不参与 AI 判定，也不写入用例日志 / 归档与备注：实时日志前缀为「[原用例] 执行后复位」，
          进度条阶段文案带「执行后复位 · 」前缀。复位步骤失败、执行异常或用户停止时只记录日志，
          不改变本条用例的判定结果，也不中断后续用例；用户已点停止后不再执行复位。
        </Paragraph>
      </Section>

      <Section id="notes" title="注意事项" extra="配置与生效边界">
        <Paragraph style={{ marginBottom: 6 }}>
          1. 修改配置后需点击「保存配置」；未保存的修改不会参与执行、命令预览与下载结果。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          2. 执行中修改并保存的配置，对正在运行的任务不生效（执行使用开始时的配置快照），下次执行生效。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          3. 数值项超出允许范围会被限制到区间内，<Text strong>0 是有效值</Text>：
          上限 / 行数填 0 表示不限制，留白 / 间距填 0 表示不留白、不分隔。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          4. 各开关（路径覆盖、日志归档、执行复位）开启但对应路径 / 步骤留空时不生效，请同时填写；
          拍图下载只需勾选开关，图片目录由后端自动创建。
        </Paragraph>
        <Paragraph style={{ marginBottom: 0 }}>
          5. 配置同时保存在浏览器本地与后端会话中，以浏览器本地保存的值为准并自动同步到后端；
          清理浏览器数据或更换机器 / 浏览器后需要重新配置一次。
        </Paragraph>
      </Section>
    </div>
  )
}
