/**
 * 工作区配置独立页面
 */
import { useState, useEffect, useRef } from 'react'
import { isAxiosError } from 'axios'
import {
  Card, Form, Input, Row, Col, Checkbox, Collapse, Button, message,
  InputNumber, Radio, Modal, Spin, Alert, Typography,
} from 'antd'
import {
  SaveOutlined, FolderOpenOutlined, CheckCircleOutlined, EyeOutlined,
} from '@ant-design/icons'
import { useStore } from '../stores/useStore'
import {
  getWorkspace, setWorkspace as apiSetWorkspace, checkLogArchivePath,
  previewStepCommands,
} from '../api/axios'
import {
  isWorkspaceConfigChanged,
  loadStoredWorkspace,
  mergeWorkspaceConfig,
  saveStoredWorkspace,
} from '../utils/workspaceStorage'
import { CaseCommands } from '../components/CommandPreviewModal'
import type { CommandPreviewCase, WorkspaceConfig } from '../types'

export default function WorkspaceConfigPage() {
  const setWorkspace = useStore(s => s.setWorkspace)
  const [form] = Form.useForm<WorkspaceConfig>()
  const [saving, setSaving] = useState(false)
  // 日志归档目录检查中
  const [checkingArchive, setCheckingArchive] = useState(false)
  // 复位步骤命令预览
  const [resetPreviewOpen, setResetPreviewOpen] = useState(false)
  const [resetPreviewLoading, setResetPreviewLoading] = useState(false)
  const [resetPreview, setResetPreview] = useState<CommandPreviewCase | null>(null)
  const [resetPreviewError, setResetPreviewError] = useState('')
  // 最近一次从后端/本地加载的完整配置，保存时作为兜底基线
  const loadedConfigRef = useRef<WorkspaceConfig | null>(null)

  useEffect(() => {
    let cancelled = false
    ;(async () => {
      try {
        const res = await getWorkspace()
        if (cancelled) return
        // 浏览器本地保存的配置优先（新标签页/浏览器重启后恢复）
        const stored = loadStoredWorkspace()
        const merged = mergeWorkspaceConfig(res.data, stored)
        loadedConfigRef.current = merged
        setWorkspace(merged)
        form.setFieldsValue(merged)
        // 把合并后的完整配置写回 localStorage，补齐旧版本缺失的字段
        saveStoredWorkspace(merged)
        // 同步到后端，确保执行时使用同一份配置
        if (stored && isWorkspaceConfigChanged(merged, res.data)) {
          try {
            await apiSetWorkspace(merged)
          } catch (syncErr) {
            if (!cancelled) {
              const msg = isAxiosError(syncErr)
                ? syncErr.response?.data?.detail || syncErr.message
                : '同步配置到后端失败'
              message.warning(`本地配置已恢复，但${msg}`)
            }
          }
        }
      } catch (err) {
        if (!cancelled) {
          const msg = isAxiosError(err) ? err.response?.data?.detail || err.message : '加载配置失败'
          message.warning(msg)
        }
      }
    })()
    return () => { cancelled = true }
  }, [form, setWorkspace])

  /** 检查日志归档目录：不存在时后端会尝试创建，成功即视为可用 */
  const handleCheckArchive = async () => {
    const path = String(form.getFieldValue('log_archive_path') || '').trim()
    if (!path) {
      message.warning('请先填写日志归档目录')
      return
    }
    setCheckingArchive(true)
    try {
      const res = await checkLogArchivePath(path)
      if (res.data.ok) {
        message.success(res.data.message || `目录可用：${res.data.path}`)
      } else {
        message.error(res.data.message || '目录不可用')
      }
    } catch (err) {
      const msg = isAxiosError(err) ? err.response?.data?.detail || err.message : '检查失败'
      message.error(msg)
    } finally {
      setCheckingArchive(false)
    }
  }

  /** 预览复位步骤实际会下发到板端的命令（不执行、不连接 SSH） */
  const handlePreviewReset = async () => {
    const steps = String(form.getFieldValue('reset_steps') || '').trim()
    if (!steps) {
      message.warning('请先填写复位步骤')
      return
    }
    setResetPreviewOpen(true)
    setResetPreviewLoading(true)
    setResetPreviewError('')
    setResetPreview(null)
    try {
      const res = await previewStepCommands(steps)
      setResetPreview(res.data)
    } catch (err) {
      const msg = isAxiosError(err) ? err.response?.data?.detail || err.message : '命令预览失败'
      setResetPreviewError(msg)
    } finally {
      setResetPreviewLoading(false)
    }
  }

  const handleSave = async () => {
    setSaving(true)
    try {
      await form.validateFields()
      // 折叠面板懒加载，未展开分组的字段不会出现在 validateFields() 结果中；
      // getFieldsValue(true) 取整个表单 store，保证所有工作区配置字段
      // （含未展开分组、条件隐藏字段）都写入后端并持久化到 localStorage。
      const baseline = loadedConfigRef.current || useStore.getState().workspace
      const fullConfig = {
        ...(baseline || {}),
        ...form.getFieldsValue(true),
      } as WorkspaceConfig
      await apiSetWorkspace(fullConfig)
      saveStoredWorkspace(fullConfig)
      setWorkspace(fullConfig)
      loadedConfigRef.current = fullConfig
      message.success('工作区配置已保存')
    } catch (err) {
      const msg = isAxiosError(err) ? err.response?.data?.detail || err.message : '保存失败'
      message.error(msg)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Card
      title={<><FolderOpenOutlined style={{ marginRight: 8 }} />工作区配置</>}
      extra={<Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={handleSave}>保存配置</Button>}
      style={{ maxWidth: 640 }}
    >
      <Form form={form} layout="vertical" size="small">
        <Row gutter={16}>
          <Col span={12}><Form.Item name="tester_name" label="测试人员"><Input /></Form.Item></Col>
          <Col span={12}><Form.Item name="test_version" label="测试版本"><Input /></Form.Item></Col>
        </Row>
        <Form.Item name="default_remote_path" label="远程工作路径" style={{ marginBottom: 12 }}>
          <Input placeholder="板端测试命令的工作目录" />
        </Form.Item>

        <Collapse size="small" style={{ marginTop: 8 }} items={[
          {
            key: 'paths',
            label: '路径覆盖配置',
            forceRender: true,
            children: (
              <>
                <Form.Item name="nito_override_enabled" valuePropName="checked" style={{ marginBottom: 4 }}>
                  <Checkbox>启用 Nito 路径覆盖</Checkbox>
                </Form.Item>
                <Form.Item noStyle shouldUpdate={(prev, cur) => prev.nito_override_enabled !== cur.nito_override_enabled}>
                  {({ getFieldValue }) => getFieldValue('nito_override_enabled') ? (
                    <Form.Item name="nito_override_path" style={{ marginBottom: 8 }}>
                      <Input placeholder="板端 nito 路径，如 /app/basetech/nito" />
                    </Form.Item>
                  ) : null}
                </Form.Item>
                <Form.Item name="image_storage_enabled" valuePropName="checked" style={{ marginBottom: 4 }}>
                  <Checkbox>启用 Image 存储路径（-f 参数替换）</Checkbox>
                </Form.Item>
                <Form.Item noStyle shouldUpdate={(prev, cur) => prev.image_storage_enabled !== cur.image_storage_enabled}>
                  {({ getFieldValue }) => getFieldValue('image_storage_enabled') ? (
                    <Form.Item name="image_storage_path" style={{ marginBottom: 8 }}>
                      <Input placeholder="板端图像存储目录，如 /storage/zja/picture/" />
                    </Form.Item>
                  ) : null}
                </Form.Item>
              </>
            ),
          },
          {
            key: 'download',
            label: '拍图下载配置',
            forceRender: true,
            children: (
              <>
                <Form.Item name="image_download_enabled" valuePropName="checked" style={{ marginBottom: 4 }}>
                  <Checkbox>执行后下载图片到 PC（并清理板端）</Checkbox>
                </Form.Item>
                <Form.Item noStyle shouldUpdate={(prev, cur) => prev.image_download_enabled !== cur.image_download_enabled}>
                  {({ getFieldValue }) => getFieldValue('image_download_enabled') ? (
                    <Form.Item name="image_download_path" style={{ marginBottom: 8 }}>
                      <Input placeholder="PC 本地保存路径" />
                    </Form.Item>
                  ) : null}
                </Form.Item>
              </>
            ),
          },
          {
            key: 'log',
            label: '日志备注配置',
            forceRender: true,
            children: (
              <>
                <Form.Item name="case_log_max_kb" initialValue={2048} label="执行日志上限 (KB)" style={{ marginBottom: 8 }}>
                  <InputNumber min={0} step={256} precision={0} style={{ width: '100%' }} />
                </Form.Item>
                <div style={{ color: '#888', fontSize: 12, marginBottom: 12 }}>
                  0 表示不限制；超过上限时从后往前截取，只保留日志末尾（最近输出），前部截断。
                  作用于每条用例执行结果保存的日志文件（开启下方「日志归档」时，归档文件不受该上限影响）。
                </div>
                <Form.Item
                  name="log_archive_enabled"
                  valuePropName="checked"
                  initialValue={false}
                  style={{ marginBottom: 4 }}
                >
                  <Checkbox>启用日志归档（另存一份完整日志）</Checkbox>
                </Form.Item>
                <Form.Item
                  noStyle
                  shouldUpdate={(prev, cur) => prev.log_archive_enabled !== cur.log_archive_enabled}
                >
                  {({ getFieldValue }) => getFieldValue('log_archive_enabled') ? (
                    <>
                      <Form.Item name="log_archive_path" style={{ marginBottom: 8 }}>
                        <Input
                          placeholder="PC 本地归档目录，如 /home/user/logs 或 ~/logs"
                          addonAfter={
                            <Button
                              type="link"
                              size="small"
                              icon={<CheckCircleOutlined />}
                              loading={checkingArchive}
                              onClick={handleCheckArchive}
                              style={{ padding: 0, height: 'auto' }}
                            >
                              检查目录
                            </Button>
                          }
                        />
                      </Form.Item>
                      <div style={{ color: '#888', fontSize: 12, marginBottom: 12 }}>
                        执行测试时，把每条用例的完整日志（不受「执行日志上限」截断）另外保存到
                        {' '}<code>{'<归档目录>/<Sheet>/<用例编号>/'}</code>{' '}
                        下，多终端日志一并保存；目录不存在会自动创建，重名自动追加序号，不会覆盖历史日志。
                      </div>
                    </>
                  ) : null}
                </Form.Item>
                <Form.Item name="log_remark_mode" initialValue="image" label="备注列日志格式" style={{ marginBottom: 12 }}>
                  <Radio.Group optionType="button" buttonStyle="solid">
                    <Radio.Button value="image">图片</Radio.Button>
                    <Radio.Button value="text">文字</Radio.Button>
                  </Radio.Group>
                </Form.Item>
                <Form.Item
                  name="log_remark_max_lines"
                  initialValue={0}
                  label="备注最大日志行数"
                  style={{ marginBottom: 8 }}
                  extra={
                    '超过该行数时从后往前截取，只保留日志末尾（最近输出），前部省略并在开头标注省略行数；'
                    + '多终端日志按终端平均分配行数，保证每个终端都还在。0 表示不限制。'
                  }
                >
                  <InputNumber min={0} max={1000000} step={50} precision={0} style={{ width: '100%' }} />
                </Form.Item>
                <div style={{ color: '#888', fontSize: 12, marginBottom: 12 }}>
                  作用于「备注」列的日志图片与日志文本框（不含执行日志文件本身，文件上限见上方「执行日志上限」）。
                </div>
                <Form.Item noStyle shouldUpdate={(prev, cur) => prev.log_remark_mode !== cur.log_remark_mode}>
                  {({ getFieldValue }) => getFieldValue('log_remark_mode') === 'image' ? (
                    <>
                      <Row gutter={12}>
                        <Col span={8}>
                          <Form.Item name="log_image_render_width" initialValue={400} label="渲染分辨率宽度 (px)" style={{ marginBottom: 8 }}>
                            <InputNumber min={200} max={1200} step={20} style={{ width: '100%' }} />
                          </Form.Item>
                        </Col>
                        <Col span={8}>
                          <Form.Item name="log_image_display_width" initialValue={320} label="Excel 显示宽度 (px)" style={{ marginBottom: 8 }}>
                            <InputNumber min={100} max={800} step={20} style={{ width: '100%' }} />
                          </Form.Item>
                        </Col>
                        <Col span={8}>
                          <Form.Item name="log_image_max_height" initialValue={520} label="图片最大高度 (px)" style={{ marginBottom: 8 }}>
                            <InputNumber min={120} max={1200} step={20} style={{ width: '100%' }} />
                          </Form.Item>
                        </Col>
                      </Row>
                      <Row gutter={12}>
                        <Col span={8}>
                          <Form.Item name="remark_image_padding" initialValue={12} label="备注图片留白 (px)" style={{ marginBottom: 8 }}>
                            <InputNumber min={0} max={60} step={2} style={{ width: '100%' }} />
                          </Form.Item>
                        </Col>
                        <Col span={8}>
                          <Form.Item name="remark_image_gap" initialValue={16} label="备注多图间距 (px)" style={{ marginBottom: 8 }}>
                            <InputNumber min={0} max={100} step={2} style={{ width: '100%' }} />
                          </Form.Item>
                        </Col>
                      </Row>
                      <Form.Item
                        name="log_image_full_text"
                        valuePropName="checked"
                        initialValue={false}
                        style={{ marginBottom: 4 }}
                      >
                        <Checkbox>渲染完整日志文本（不省略任何行）</Checkbox>
                      </Form.Item>
                      <Form.Item
                        noStyle
                        shouldUpdate={(prev, cur) =>
                          prev.log_image_full_text !== cur.log_image_full_text}
                      >
                        {({ getFieldValue }) => getFieldValue('log_image_full_text') ? (
                          <Form.Item
                            name="log_image_full_text_scale"
                            initialValue={100}
                            label="完整日志在 Excel 中的缩放 (%)"
                            style={{ marginBottom: 8 }}
                            extra={
                              '图片先按完整日志行数渲染（此时「图片最大高度」只用于估算字号，不再截断），'
                              + '再缩放到该比例：100 表示填满单元格行高上限，数值调小图片更矮、文字更小，避免备注列过高。'
                            }
                          >
                            <InputNumber min={10} max={100} step={5} style={{ width: '100%' }} />
                          </Form.Item>
                        ) : null}
                      </Form.Item>
                      <div style={{ color: '#888', fontSize: 12, marginBottom: 8 }}>
                        先按「渲染分辨率宽度」生成图片，再缩放到「Excel 显示宽度」；未开启完整日志时，超过最大高度的部分只保留命令、AI 证据和末尾结论。
                        备注列图片距单元格上/左/右/下各留「备注图片留白」，同一格内日志图与截图之间再留「备注多图间距」。
                      </div>
                    </>
                  ) : (
                    <>
                      <Form.Item
                        name="log_text_box_width"
                        initialValue={360}
                        label="文本框宽度 (px)"
                        style={{ marginBottom: 8 }}
                        extra={
                          '日志全文写入「备注」单元格里的文本框（不再占用单元格文本），字号按宽度与日志行数自适应；'
                          + '超出文本框范围的部分会被隐藏，拖动放大文本框即可查看后面的日志。'
                        }
                      >
                        <InputNumber min={160} max={800} step={20} style={{ width: '100%' }} />
                      </Form.Item>
                      <div style={{ color: '#888', fontSize: 12, marginBottom: 8 }}>
                        备注列将创建一个文本框，把执行日志全文放进去，超出框体的部分隐藏，不生成图片。
                      </div>
                    </>
                  )}
                </Form.Item>
              </>
            ),
          },
          {
            key: 'report',
            label: '报告生成配置',
            forceRender: true,
            children: (
              <>
                <Form.Item
                  name="generate_bug_list"
                  valuePropName="checked"
                  initialValue={true}
                  style={{ marginBottom: 4 }}
                >
                  <Checkbox>下载结果时生成 BugList</Checkbox>
                </Form.Item>
                <div style={{ color: '#888', fontSize: 12, marginBottom: 8 }}>
                  开启后，执行结束时由 AI 为失败用例生成 Bug 描述与 Severity，
                  下载结果报告时自动登记到「BugList统计」页；
                  关闭后下载副本保留工作簿原有的 BugList 内容，也不再调用 AI 生成 Bug 描述。
                </div>
              </>
            ),
          },
          {
            key: 'judge',
            label: 'AI 判定配置',
            forceRender: true,
            children: (
              <>
                <Form.Item
                  name="judge_log_max_kb"
                  initialValue={0}
                  label="判定日志上限 (KB)"
                  style={{ marginBottom: 8 }}
                >
                  <InputNumber min={0} step={1} precision={0} style={{ width: '100%' }} />
                </Form.Item>
                <div style={{ color: '#888', fontSize: 12, marginBottom: 8 }}>
                  0 表示不限制；超过上限时从日志末尾截取（保留最近的输出）。
                </div>
              </>
            ),
          },
          {
            key: 'reset',
            label: '执行复位配置',
            forceRender: true,
            children: (
              <>
                <Form.Item
                  name="reset_enabled"
                  valuePropName="checked"
                  initialValue={false}
                  style={{ marginBottom: 4 }}
                >
                  <Checkbox>执行完每条用例后复位</Checkbox>
                </Form.Item>
                <div style={{ color: '#888', fontSize: 12, marginBottom: 12 }}>
                  开启后，每执行完一条用例都会按下方「复位步骤」执行一次复位，再继续执行下一条用例；
                  复位失败只记录日志，不影响本条用例的判定结果，也不中断后续用例。
                </div>
                <Form.Item noStyle shouldUpdate={(prev, cur) => prev.reset_enabled !== cur.reset_enabled}>
                  {({ getFieldValue }) => getFieldValue('reset_enabled') ? (
                    <>
                      <Form.Item name="reset_steps" style={{ marginBottom: 8 }}>
                        <Input.TextArea
                          autoSize={{ minRows: 6, maxRows: 18 }}
                          style={{ fontFamily: 'monospace', fontSize: 13 }}
                          placeholder={'例如：\n1、终端A：./reset.sh\n2、等待2秒\n3、输入 gc 0'}
                        />
                      </Form.Item>
                      <div style={{ color: '#888', fontSize: 12, marginBottom: 8 }}>
                        复位步骤的写法和解析规则与用例的「测试步骤」完全相同：按序号分行，支持多终端（终端A / 终端B）、
                        等待、交互输入、路径覆盖等，执行时同样会经过 sudo 注入与路径替换。
                      </div>
                      <Button
                        size="small"
                        icon={<EyeOutlined />}
                        onClick={handlePreviewReset}
                        style={{ marginBottom: 8 }}
                      >
                        查看将执行的复位命令
                      </Button>
                    </>
                  ) : null}
                </Form.Item>
              </>
            ),
          },
        ]} />
      </Form>
      <Modal
        open={resetPreviewOpen}
        onCancel={() => setResetPreviewOpen(false)}
        footer={null}
        width={1000}
        title="复位步骤将执行的命令"
        styles={{ body: { paddingTop: 12, maxHeight: '75vh', overflow: 'auto' } }}
      >
        {resetPreviewLoading ? (
          <div style={{ textAlign: 'center', padding: '40px 0' }}>
            <Spin tip="解析命令..." />
          </div>
        ) : resetPreviewError ? (
          <Alert type="error" showIcon message={resetPreviewError} />
        ) : resetPreview ? (
          <>
            <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginBottom: 8 }}>
              以下为复位步骤实际下发到板端的命令（当前填写的步骤，无需先保存配置）；
              sudo 密码不会显示，执行时自动注入。
            </Typography.Paragraph>
            <CaseCommands data={resetPreview} />
          </>
        ) : null}
      </Modal>
    </Card>
  )
}
