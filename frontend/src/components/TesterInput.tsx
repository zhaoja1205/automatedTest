/**
 * 测试人员输入框（从工作区配置迁至软件测试执行页）。
 *
 * 默认值取工作区配置中的 tester_name / localStorage；修改后写回工作区配置，
 * 执行时后端仍从 workspace.tester_name 读取并填入用例的测试人员字段。
 */
import { useEffect, useState } from 'react'
import { Input, Tooltip } from 'antd'
import { useStore } from '../stores/useStore'
import { getWorkspace, setWorkspace as apiSetWorkspace } from '../api/axios'
import { loadStoredWorkspace, saveStoredWorkspace } from '../utils/workspaceStorage'

export default function TesterInput({ width = 120 }: { width?: number }) {
  const workspace = useStore((s) => s.workspace)
  const [value, setValue] = useState('')

  useEffect(() => {
    if (workspace?.tester_name) {
      setValue(workspace.tester_name)
    } else {
      const stored = loadStoredWorkspace()?.tester_name
      if (stored) setValue(stored)
    }
  }, [workspace?.tester_name])

  const persist = async () => {
    const current = useStore.getState().workspace
    if (current && (current.tester_name || '') === value) return
    try {
      const base = current || (await getWorkspace()).data
      const next = { ...base, tester_name: value }
      await apiSetWorkspace(next)
      saveStoredWorkspace(next)
      useStore.getState().setWorkspace(next)
    } catch {
      // 保存失败不阻塞执行，执行页加载时会再尝试同步
      const local = loadStoredWorkspace() || {}
      saveStoredWorkspace({ ...(current || {}), ...local, tester_name: value } as never)
    }
  }

  return (
    <Tooltip title="测试人员：写入执行记录的测试人员字段，并作为下次执行的默认值">
      <Input
        size="small"
        style={{ width }}
        placeholder="测试人员"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onBlur={() => void persist()}
        onPressEnter={() => void persist()}
        allowClear
      />
    </Tooltip>
  )
}
