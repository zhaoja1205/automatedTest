/**
 * 步骤文本命令预览按钮。
 *
 * 用于说明书与规则弹窗中的示例：点击后把示例步骤发到后端解析，
 * 在弹窗中展示实际会下发到板端的命令（不执行、不连接 SSH）。
 */
import { useState } from 'react'
import { Alert, Button, Modal, Spin } from 'antd'
import { EyeOutlined } from '@ant-design/icons'
import { previewStepCommands } from '../api/axios'
import type { CommandPreviewCase } from '../types'
import { CaseCommands } from './CommandPreviewModal'

interface Props {
  /** 示例步骤原文 */
  steps: string
}

export default function StepCommandPreview({ steps }: Props) {
  const [open, setOpen] = useState(false)
  const [loading, setLoading] = useState(false)
  const [data, setData] = useState<CommandPreviewCase | null>(null)
  const [error, setError] = useState('')

  const show = () => {
    setOpen(true)
    setLoading(true)
    setError('')
    setData(null)
    previewStepCommands(steps)
      .then((res) => setData(res.data))
      .catch((err: unknown) => {
        const detail =
          (err as { response?: { data?: { detail?: string } }; message?: string })
            ?.response?.data?.detail
          || (err as Error)?.message
          || '命令预览失败'
        setError(detail)
      })
      .finally(() => setLoading(false))
  }

  return (
    <>
      <Button
        size="small"
        icon={<EyeOutlined />}
        onClick={show}
        style={{ marginBottom: 8 }}
      >
        查看将执行的命令
      </Button>
      <Modal
        open={open}
        onCancel={() => setOpen(false)}
        footer={null}
        width={1000}
        title="即将执行的命令"
        styles={{ body: { paddingTop: 12, maxHeight: '75vh', overflow: 'auto' } }}
      >
        {loading ? (
          <div style={{ textAlign: 'center', padding: '40px 0' }}>
            <Spin tip="解析命令..." />
          </div>
        ) : error ? (
          <Alert type="error" showIcon message={error} />
        ) : data ? (
          <CaseCommands data={data} />
        ) : null}
      </Modal>
    </>
  )
}
