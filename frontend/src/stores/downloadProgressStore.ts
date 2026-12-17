import { create } from 'zustand'
import type { DownloadProgress } from '../types'

/**
 * 下载结果的导出进度单独存放。
 *
 * Dashboard / Layout 订阅的是整个主 store（useStore() 无 selector），
 * 导出时逐用例的进度消息若写入主 store，每条消息都会触发整页重渲染
 * （antd 表格 + 全部筛选统计），几百条进度会把浏览器主线程占满几十秒。
 * 拆到独立 store 后只有下载弹窗里的进度条组件订阅它。
 */
interface DownloadProgressState {
  progress: DownloadProgress | null
  setProgress: (p: DownloadProgress | null) => void
}

export const useDownloadProgressStore = create<DownloadProgressState>((set) => ({
  progress: null,
  setProgress: (p) => set({ progress: p }),
}))
