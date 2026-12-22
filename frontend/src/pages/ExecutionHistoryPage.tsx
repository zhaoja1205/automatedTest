import { useCallback, useEffect, useState } from 'react';
import {
  Button,
  Card,
  Checkbox,
  Dropdown,
  Empty,
  Input,
  message,
  Popconfirm,
  Progress,
  Space,
  Table,
  Tag,
  Typography,
} from 'antd';
import {
  BarChartOutlined,
  DeleteOutlined,
  DownOutlined,
  EyeOutlined,
  HistoryOutlined,
  ReloadOutlined,
  CloseOutlined,
} from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { isAxiosError } from 'axios';
import { listRuns, deleteRun, batchDeleteRuns, generateBatchReport } from '../api/historyApi';
import { TestRun } from '../types/history';
import { getLastProject } from './projects/projectHelpers';
import { runStatusColor, runStatusLabel } from '../constants/stageStatus';

const { Title } = Typography;

function formatDuration(seconds: number | null | undefined): string {
  // 旧记录可能缺少耗时数据（0 / 空），显示为占位符而非 “< 1s”
  if (seconds == null || !Number.isFinite(seconds) || seconds <= 0) {
    return '-';
  }
  if (seconds < 1) {
    return '< 1s';
  }
  const hrs = Math.floor(seconds / 3600);
  const mins = Math.floor((seconds % 3600) / 60);
  const secs = Math.floor(seconds % 60);
  if (hrs > 0) {
    return `${hrs}h ${mins}m`;
  }
  if (mins > 0) {
    return `${mins}m ${secs}s`;
  }
  return `${secs}s`;
}

function formatDateTime(iso: string): string {
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(
    d.getHours()
  )}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

const PAGE_SIZE = 20;

const ExecutionHistoryPage: React.FC = () => {
  const navigate = useNavigate();

  const [runs, setRuns] = useState<TestRun[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [page, setPage] = useState(1);
  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);
  const [selectingAll, setSelectingAll] = useState(false);
  const [generatingReport, setGeneratingReport] = useState(false);
  // 按所用用例版本过滤（项目版本目录名，如 v1）；空 = 不过滤
  const [caseVersion, setCaseVersion] = useState('');
  // 默认过滤当前项目（?projectId= 或最近项目），可切换为「全部项目」
  const [projectId] = useState(
    () =>
      new URLSearchParams(window.location.search).get('projectId') ||
      getLastProject() ||
      ''
  );
  const [allProjects, setAllProjects] = useState(false);
  const effectiveProjectId = allProjects ? '' : projectId;

  const loadRuns = useCallback(
    async (p: number, version: string, pid: string) => {
      setLoading(true);
      try {
        const res = await listRuns(
          PAGE_SIZE,
          (p - 1) * PAGE_SIZE,
          pid,
          version.trim()
        );
        setRuns(res.data.runs ?? []);
        setTotal(res.data.total ?? 0);
      } catch (error: unknown) {
        if (isAxiosError(error)) {
          void message.error(
            error.response?.data?.detail || '获取执行记录失败，请稍后重试'
          );
        } else {
          void message.error('获取执行记录失败，请稍后重试');
        }
      } finally {
        setLoading(false);
      }
    },
    []
  );

  useEffect(() => {
    void loadRuns(page, caseVersion, effectiveProjectId);
  }, [page, caseVersion, effectiveProjectId, loadRuns]);

  const handleRefresh = async () => {
    setSelectedKeys([]);
    await loadRuns(page, caseVersion, effectiveProjectId);
  };

  const handleVersionFilter = (value: string) => {
    setCaseVersion(value);
    setSelectedKeys([]);
    setPage(1);
  };

  // ---- 全选：支持本页与全部记录 ----
  const pageRunIds = runs.map((run) => run.run_id);
  const pageAllSelected =
    runs.length > 0 && runs.every((run) => selectedKeys.includes(run.run_id));
  const pageSomeSelected =
    runs.some((run) => selectedKeys.includes(run.run_id)) && !pageAllSelected;

  const toggleSelectPage = (checked: boolean) => {
    setSelectedKeys((prev) => {
      if (checked) {
        return Array.from(new Set([...prev, ...pageRunIds]));
      }
      return prev.filter((id) => !pageRunIds.includes(id));
    });
  };

  const handleSelectAll = async () => {
    setSelectingAll(true);
    try {
      const chunk = 200; // 后端单次查询上限
      const pages = Math.max(1, Math.ceil(total / chunk));
      const ids: string[] = [];
      for (let i = 0; i < pages; i += 1) {
        const res = await listRuns(
          chunk,
          i * chunk,
          effectiveProjectId,
          caseVersion.trim()
        );
        for (const run of res.data.runs ?? []) {
          ids.push(run.run_id);
        }
      }
      setSelectedKeys(ids);
      void message.success(`已全选全部 ${ids.length} 条记录`);
    } catch (error: unknown) {
      if (isAxiosError(error)) {
        void message.error(
          error.response?.data?.detail || '全选全部失败，请稍后重试'
        );
      } else {
        void message.error('全选全部失败，请稍后重试');
      }
    } finally {
      setSelectingAll(false);
    }
  };

  const handleDelete = async (runId: string) => {
    try {
      await deleteRun(runId);
      void message.success('删除成功');
      setSelectedKeys((prev) => prev.filter((id) => id !== runId));
      // If current page becomes empty and it's not the first page, go back one page
      if (runs.length === 1 && page > 1) {
        setPage(page - 1);
      } else {
        await loadRuns(page, caseVersion, effectiveProjectId);
      }
    } catch (error: unknown) {
      if (isAxiosError(error)) {
        void message.error(
          error.response?.data?.detail || '删除失败，请稍后重试'
        );
      } else {
        void message.error('删除失败，请稍后重试');
      }
    }
  };

  const handleBatchDelete = async () => {
    try {
      const res = await batchDeleteRuns(selectedKeys);
      void message.success(res.data.message);
      setSelectedKeys([]);
      await loadRuns(page, caseVersion, effectiveProjectId);
    } catch (error: unknown) {
      if (isAxiosError(error)) {
        void message.error(
          error.response?.data?.detail || '批量删除失败，请稍后重试'
        );
      } else {
        void message.error('批量删除失败，请稍后重试');
      }
    }
  };

  const handleGenerateReport = async () => {
    if (selectedKeys.length === 0) return;
    setGeneratingReport(true);
    try {
      const res = await generateBatchReport(selectedKeys);
      void message.success('报告生成成功');
      navigate(`/records/reports/${res.data.report_id}`);
    } catch (error: unknown) {
      if (isAxiosError(error)) {
        void message.error(
          error.response?.data?.detail || '生成报告失败，请稍后重试'
        );
      } else {
        void message.error('生成报告失败，请稍后重试');
      }
    } finally {
      setGeneratingReport(false);
    }
  };

  const columns = [
    {
      title: '执行时间',
      dataIndex: 'started_at',
      key: 'started_at',
      width: 170,
      render: (_: unknown, record: TestRun) => formatDateTime(record.started_at),
    },
    {
      title: '耗时',
      dataIndex: 'duration_seconds',
      key: 'duration_seconds',
      width: 90,
      render: (seconds: number | null | undefined) => formatDuration(seconds),
    },
    {
      title: '测试人',
      dataIndex: 'tester_name',
      key: 'tester_name',
      width: 90,
    },
    {
      title: '用例版本',
      dataIndex: 'case_version',
      key: 'case_version',
      width: 100,
      render: (v: string, r: { test_version?: string }) => v || r.test_version || '-',
    },
    {
      title: '用例版本',
      dataIndex: 'case_version',
      key: 'case_version',
      width: 110,
      render: (v: string) => (v ? <Tag color="blue">{v}</Tag> : <span style={{ color: '#999' }}>-</span>),
    },
    {
      title: '测试文件',
      dataIndex: 'excel_filename',
      key: 'excel_filename',
      width: 140,
      ellipsis: true,
    },
    {
      title: '通过/失败/总计',
      key: 'counts',
      width: 130,
      render: (_: unknown, record: TestRun) => (
        <span>
          <span style={{ color: '#36b37e' }}>{record.pass_count}</span>
          {' / '}
          <span style={{ color: '#de350b' }}>{record.fail_count}</span>
          {' / '}
          <span style={{ color: '#999' }}>{record.total_count}</span>
        </span>
      ),
    },
    {
      title: '通过率',
      dataIndex: 'pass_rate',
      key: 'pass_rate',
      width: 80,
      render: (rate: number) => (
        <Progress
          type="circle"
          percent={Math.round(rate)}
          width={36}
          strokeColor={rate >= 80 ? '#36b37e' : rate >= 50 ? '#faad14' : '#de350b'}
          showInfo={false}
        />
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      width: 80,
      render: (status: string) => (
        <Tag color={runStatusColor(status)}>{runStatusLabel(status)}</Tag>
      ),
    },
    {
      title: '操作',
      key: 'action',
      fixed: 'right' as const,
      width: 160,
      render: (_: unknown, record: TestRun) => (
        <Space size="small">
          <Button
            type="text"
            size="small"
            icon={<EyeOutlined />}
            onClick={() => navigate(`/records/runs/${record.run_id}`)}
          >
            查看
          </Button>
          <Popconfirm
            title="确定要删除这条记录吗？"
            okText="删除"
            cancelText="取消"
            onConfirm={() => void handleDelete(record.run_id)}
          >
            <Button type="text" size="small" danger icon={<DeleteOutlined />}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <div style={{ padding: 24, background: '#f5f7fa', minHeight: '100vh' }}>
      <Card
        bordered={false}
        style={{ borderRadius: 8 }}
        bodyStyle={{ padding: 16 }}
      >
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            marginBottom: 16,
          }}
        >
          <Space>
            <HistoryOutlined style={{ color: '#2f54eb', fontSize: 20 }} />
            <Title level={4} style={{ margin: 0 }}>
              执行记录
            </Title>
          </Space>
          <Space>
            {projectId && !allProjects && (
              <Tag color="blue">当前项目</Tag>
            )}
            {projectId && (
              <Checkbox
                checked={allProjects}
                onChange={(e) => {
                  setAllProjects(e.target.checked);
                  setSelectedKeys([]);
                  setPage(1);
                }}
              >
                全部项目
              </Checkbox>
            )}
            <Input.Search
              allowClear
              placeholder="按用例版本过滤，如 v1"
              style={{ width: 200 }}
              defaultValue={caseVersion}
              onSearch={handleVersionFilter}
            />
            <Button icon={<ReloadOutlined />} onClick={() => void handleRefresh()}>
              刷新
            </Button>
          </Space>
        </div>

        {selectedKeys.length > 0 && (
          <div style={{ marginBottom: 12 }}>
            <Space>
              <Button
                type="primary"
                icon={<BarChartOutlined />}
                loading={generatingReport}
                onClick={() => void handleGenerateReport()}
              >
                生成报告 ({selectedKeys.length})
              </Button>
              <Popconfirm
                title={`确定删除选中的 ${selectedKeys.length} 条记录？`}
                description="删除后不可恢复"
                okText="删除"
                cancelText="取消"
                onConfirm={() => void handleBatchDelete()}
              >
                <Button danger icon={<DeleteOutlined />}>
                  批量删除 ({selectedKeys.length})
                </Button>
              </Popconfirm>
              <Button
                icon={<CloseOutlined />}
                onClick={() => setSelectedKeys([])}
              >
                取消选择
              </Button>
            </Space>
          </div>
        )}

        <Table
          rowKey="run_id"
          size="small"
          scroll={{ x: 1100 }}
          loading={loading}
          dataSource={runs}
          columns={columns}
          locale={{
            emptyText: (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="暂无执行记录，执行测试后将自动保存"
              />
            ),
          }}
          pagination={{
            current: page,
            pageSize: PAGE_SIZE,
            total,
            showTotal: (t: number) => `共 ${t} 条`,
            onChange: (p: number) => setPage(p),
          }}
          rowSelection={{
            type: 'checkbox',
            selectedRowKeys: selectedKeys,
            preserveSelectedRowKeys: true,
            columnWidth: 48,
            columnTitle: (
              <Space size={0} align="center">
                <Checkbox
                  checked={pageAllSelected}
                  indeterminate={pageSomeSelected}
                  onChange={(e) => toggleSelectPage(e.target.checked)}
                />
                <Dropdown
                  trigger={['click']}
                  disabled={selectingAll}
                  menu={{
                    items: [
                      { key: 'page', label: '全选本页' },
                      { key: 'all', label: '全选全部' },
                    ],
                    onClick: ({ key }) => {
                      if (key === 'page') toggleSelectPage(true);
                      else if (key === 'all') void handleSelectAll();
                    },
                  }}
                >
                  <DownOutlined
                    style={{
                      fontSize: 10,
                      cursor: 'pointer',
                      marginLeft: 2,
                      color: '#999',
                    }}
                  />
                </Dropdown>
              </Space>
            ),
            onChange: (keys: React.Key[]) => {
              setSelectedKeys(keys as string[]);
            },
          }}
        />
      </Card>
    </div>
  );
};

export default ExecutionHistoryPage;
