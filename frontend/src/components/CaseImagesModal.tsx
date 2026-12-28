/**
 * 用例图片弹窗：展示从板端下载到后端服务器的 YUV 出图 PNG，支持下载到本机。
 *
 * 图片通过 axios（带 X-Session-ID）以 blob 方式读取，
 * 避免 <img src> 无法携带自定义请求头导致 session 校验失败。
 */
import { useEffect, useState } from 'react'
import { Button, Empty, Image, Modal, Space, Spin, Typography, message } from 'antd'
import { DownloadOutlined } from '@ant-design/icons'
import { isAxiosError } from 'axios'
import { downloadCaseImagesZip, getCaseImageBlob, getCaseImages } from '../api/axios'

const { Text } = Typography

interface Props {
  caseId: string | null
  /** 用例所在 Sheet：同一 case_id 可能同时出现在功能/故障测试表，图片按 Sheet 分开存放 */
  sourceSheet?: string
  /** 测试用例文件名：后端按「前端 IP + 测试用例名」定位图片目录；空则取当前会话上传文件 */
  workbook?: string
  /** 项目 ID：后端按项目目录定位图片；空则取当前会话绑定项目 */
  projectId?: string
  open: boolean
  onClose: () => void
}

interface LoadedImage {
  name: string
  /** 生成该 PNG 的源 YUV 文件名（不存在时为空串） */
  sourceName: string
  url: string
}

export default function CaseImagesModal({
  caseId,
  sourceSheet = '',
  workbook = '',
  projectId = '',
  open,
  onClose,
}: Props) {
  const [loading, setLoading] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const [images, setImages] = useState<LoadedImage[]>([])
  const [note, setNote] = useState('')

  useEffect(() => {
    if (!open || !caseId) return
    let cancelled = false
    const objectUrls: string[] = []

    setLoading(true)
    setImages([])
    setNote('')

    void (async () => {
      try {
        const res = await getCaseImages(caseId, sourceSheet, workbook, projectId)
        const list = res.data.images || []
        if (list.length === 0) {
          if (!cancelled) setNote(res.data.message || '未找到生成的 PNG 图片')
          return
        }
        const loaded = await Promise.all(
          list.map(async (item) => {
            const blobRes = await getCaseImageBlob(
              caseId, item.name, sourceSheet, workbook, projectId,
            )
            const url = URL.createObjectURL(blobRes.data)
            objectUrls.push(url)
            return { name: item.name, sourceName: item.source_name || '', url }
          }),
        )
        if (!cancelled) setImages(loaded)
      } catch (error) {
        if (cancelled) return
        const detail = isAxiosError<{ detail?: string }>(error)
          ? error.response?.data?.detail || error.message
          : (error as Error)?.message
        setNote(detail || '读取图片失败')
        message.error(detail || '读取图片失败')
      } finally {
        if (!cancelled) setLoading(false)
      }
    })()

    return () => {
      cancelled = true
      objectUrls.forEach((url) => URL.revokeObjectURL(url))
    }
  }, [open, caseId, sourceSheet, workbook, projectId])

  const handleDownloadAll = async () => {
    if (!caseId || downloading) return
    setDownloading(true)
    try {
      const res = await downloadCaseImagesZip(caseId, sourceSheet, workbook, projectId)
      const url = URL.createObjectURL(res.data)
      const link = document.createElement('a')
      link.href = url
      link.download = `${caseId}_images.zip`
      document.body.appendChild(link)
      link.click()
      link.remove()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (error) {
      const detail = isAxiosError<{ detail?: string }>(error)
        ? error.response?.data?.detail || error.message
        : (error as Error)?.message
      message.error(detail || '下载图片失败')
    } finally {
      setDownloading(false)
    }
  }

  return (
    <Modal
      open={open}
      width={920}
      footer={null}
      destroyOnClose
      onCancel={onClose}
      title={caseId ? `YUV 出图 - ${caseId}` : 'YUV 出图'}
    >
      {loading ? (
        <div style={{ textAlign: 'center', padding: '48px 0' }}>
          <Spin />
          <div style={{ marginTop: 12, color: '#666' }}>正在加载图片…</div>
        </div>
      ) : images.length === 0 ? (
        <Empty description={note || '未找到生成的 PNG 图片'} style={{ padding: '32px 0' }} />
      ) : (
        <>
          <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 12 }}>
            <Button
              size="small"
              icon={<DownloadOutlined />}
              loading={downloading}
              onClick={handleDownloadAll}
            >
              下载全部图片
            </Button>
          </div>
          <Image.PreviewGroup
          preview={{
            // 大图预览时在底部标注当前图片的文件名，便于对照源文件
            countRender: (current, total) => {
              const name = images[current - 1]?.name
              return (
                <Space size={12}>
                  {name && (
                    <span
                      title={name}
                      style={{
                        color: 'rgba(255, 255, 255, 0.85)',
                        fontSize: 13,
                        maxWidth: 480,
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      文件名：{name}
                    </span>
                  )}
                  <span>{current} / {total}</span>
                </Space>
              )
            },
          }}
        >
          <Space wrap size={16} align="start">
            {images.map((item) => (
              <div key={item.name} style={{ textAlign: 'center' }}>
                <Image
                  src={item.url}
                  width={260}
                  style={{ border: '1px solid #eee', borderRadius: 6 }}
                  alt={item.name}
                />
                <div>
                  <Text type="secondary" style={{ fontSize: 12 }} copyable>
                    {item.name}
                  </Text>{' '}
                  <a href={item.url} download={item.name} style={{ fontSize: 12 }}>
                    下载
                  </a>
                </div>
                {item.sourceName && (
                  <div>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      源 YUV：
                    </Text>
                    <Text type="secondary" style={{ fontSize: 12 }} copyable>
                      {item.sourceName}
                    </Text>
                  </div>
                )}
              </div>
            ))}
          </Space>
          </Image.PreviewGroup>
        </>
      )}
    </Modal>
  )
}
