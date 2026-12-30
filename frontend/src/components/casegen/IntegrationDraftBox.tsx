/**
 * 集成测试用例草稿箱 - 管理手动保存的集成测试流程快照。
 *
 * 与软件测试用例草稿箱相互独立：草稿保存在 sessionStorage 的
 * `casegen.integration.drafts` 中，不会覆盖软件测试用例的草稿。
 */
import { useState } from 'react'
import { Button, Empty, Input, List, Modal, Space, Typography, message } from 'antd'
import { DeleteOutlined, EditOutlined, ReloadOutlined, SaveOutlined } from '@ant-design/icons'
import type { IntegrationAutoSaveData, IntegrationDraftItem } from '../../utils/casegen/integrationStorage'
import {
  INTEGRATION_GEN_STEP_COUNT,
  deleteIntegrationDraft,
  getAllIntegrationDrafts,
  newIntegrationDraftId,
  saveIntegrationDraft,
} from '../../utils/casegen/integrationStorage'
import { formatDate } from '../../utils/casegen/storage'

const { Text, Title } = Typography

interface Props {
  currentData: IntegrationAutoSaveData
  onRestore: (data: IntegrationAutoSaveData) => void
  onSaveCallback?: () => void
}

/** 草稿摘要：步骤 / 文件数量，便于恢复前判断内容 */
function describeDraft(data: IntegrationAutoSaveData): string {
  const step = Math.min(Math.max(data.current ?? 0, 0), INTEGRATION_GEN_STEP_COUNT - 1) + 1
  const scanned = data.scanResult?.file_count ?? 0
  const selected = data.selectedPaths?.length ?? 0
  const directory = data.scanResult?.path || data.path || '未选择目录'
  const scaffold = data.scaffoldResult ? ' · 已生成集成测试目录' : ''
  const copy = data.copyHeaders === false ? ' · 不复制头文件' : ''
  const extraScan = data.copyHeaders !== false && data.headerScanPaths?.length
    ? ` · 额外扫描路径 ${data.headerScanPaths.length} 个`
    : ''
  return `步骤 ${step}/${INTEGRATION_GEN_STEP_COUNT} · 识别 ${scanned} 个文件 · 已选 ${selected} 个${scaffold}${copy}${extraScan}\n${directory}${data.testDirectory ? `\n测试目录：${data.testDirectory}` : ''}`
}

export default function IntegrationDraftBox({ currentData, onRestore, onSaveCallback }: Props) {
  const [drafts, setDrafts] = useState<IntegrationDraftItem[]>(() => getAllIntegrationDrafts())
  const [saving, setSaving] = useState(false)
  const [deleteConfirm, setDeleteConfirm] = useState<string | null>(null)
  const [renameModal, setRenameModal] = useState<{ id: string; name: string } | null>(null)

  const refreshDrafts = () => setDrafts(getAllIntegrationDrafts())

  const handleSaveDraft = async () => {
    setSaving(true)
    try {
      const now = Date.now()
      const draft: IntegrationDraftItem = {
        id: newIntegrationDraftId(),
        name: `集成测试草稿_${drafts.length + 1}`,
        createdAt: now,
        updatedAt: now,
        data: currentData,
      }
      saveIntegrationDraft(draft)
      refreshDrafts()
      message.success('草稿已保存')
      onSaveCallback?.()
    } catch {
      message.error('保存草稿失败')
    } finally {
      setSaving(false)
    }
  }

  const handleDeleteDraft = (id: string) => {
    if (deleteIntegrationDraft(id)) {
      refreshDrafts()
      message.success('已删除草稿')
    } else {
      message.error('删除草稿失败')
    }
    setDeleteConfirm(null)
  }

  const handleRenameDraft = (id: string, rawName: string) => {
    const name = rawName.trim()
    if (!name) return
    const target = drafts.find((draft) => draft.id === id)
    if (target) {
      saveIntegrationDraft({ ...target, name })
      refreshDrafts()
      message.success('已重命名')
    }
    setRenameModal(null)
  }

  return (
    <div>
      <Space direction="vertical" style={{ width: '100%' }} size="large">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <Title level={5} style={{ margin: 0 }}>
            手动保存的草稿
          </Title>
          <Button
            type="primary"
            icon={<SaveOutlined />}
            onClick={handleSaveDraft}
            loading={saving}
          >
            保存当前状态
          </Button>
        </div>

        <Text type="secondary" style={{ fontSize: 12 }}>
          当前编辑内容已自动保存到 sessionStorage，刷新页面不会丢失；草稿箱用于保存可切换的命名快照。
        </Text>

        {drafts.length === 0 ? (
          <Empty description="暂无草稿" />
        ) : (
          <List
            size="small"
            dataSource={drafts}
            locale={{ emptyText: '' }}
            renderItem={(item) => (
              <List.Item
                style={{
                  padding: '8px 12px',
                  background: '#fafafa',
                  borderRadius: 6,
                  border: '1px solid #eee',
                }}
              >
                <List.Item.Meta
                  title={
                    <Space>
                      <Text strong>{item.name}</Text>
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        {formatDate(item.updatedAt)}
                      </Text>
                    </Space>
                  }
                  description={
                    <Text type="secondary" style={{ fontSize: 12, whiteSpace: 'pre-line' }}>
                      {describeDraft(item.data)}
                    </Text>
                  }
                />

                <Space style={{ float: 'right' }}>
                  <Button
                    size="small"
                    type="primary"
                    icon={<ReloadOutlined />}
                    onClick={() => onRestore(item.data)}
                  >
                    恢复
                  </Button>
                  <Button
                    size="small"
                    icon={<EditOutlined />}
                    onClick={() => setRenameModal({ id: item.id, name: item.name })}
                  >
                    重命名
                  </Button>
                  <Button
                    size="small"
                    danger
                    icon={<DeleteOutlined />}
                    onClick={() => setDeleteConfirm(item.id)}
                  >
                    删除
                  </Button>
                </Space>
              </List.Item>
            )}
          />
        )}
      </Space>

      {/* 删除确认弹窗 */}
      <Modal
        title="确认删除"
        open={!!deleteConfirm}
        onOk={() => deleteConfirm && handleDeleteDraft(deleteConfirm)}
        onCancel={() => setDeleteConfirm(null)}
        okText="删除"
        cancelText="取消"
      >
        <p>确定要删除这个草稿吗？此操作不可恢复。</p>
      </Modal>

      {/* 重命名弹窗 */}
      <Modal
        title="重命名草稿"
        open={!!renameModal}
        onOk={() => renameModal && handleRenameDraft(renameModal.id, renameModal.name)}
        onCancel={() => setRenameModal(null)}
        okText="确定"
        cancelText="取消"
      >
        <Input
          value={renameModal?.name ?? ''}
          onChange={(e) =>
            setRenameModal((previous) => (previous ? { ...previous, name: e.target.value } : previous))
          }
          onPressEnter={() => renameModal && handleRenameDraft(renameModal.id, renameModal.name)}
          placeholder="草稿名称"
        />
      </Modal>
    </div>
  )
}
