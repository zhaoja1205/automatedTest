/**
 * SSH 配置独立页面（保留作为 /config/ssh 的兜底页面；
 * 主入口已迁移到执行工作台的 SSH 配置抽屉）。
 */
import { Card } from 'antd'
import { ApiOutlined } from '@ant-design/icons'
import SSHConfigPanel from '../components/SSHConfigPanel'

export default function SSHConfigPage() {
  return (
    <Card
      title={<><ApiOutlined style={{ marginRight: 8 }} />SSH 连接配置</>}
      style={{ maxWidth: 720 }}
    >
      <SSHConfigPanel />
    </Card>
  )
}
