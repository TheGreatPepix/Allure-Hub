import { useCallback, useEffect, useState } from 'react';
import {
  CloudDownloadOutlined,
  DeleteOutlined,
  DownloadOutlined,
  ExportOutlined,
  FileZipOutlined,
  LoadingOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import { Button, Input, Popconfirm, Select, Space, Table, Tag, Tooltip, Typography, message } from 'antd';
import type { ColumnsType, TablePaginationConfig, TableProps } from 'antd/es/table';
import { api } from '../api';
import { formatBytes, formatDate } from '../format';
import type { Project, Report, ReportList, ReportSortField, ReportSortOrder } from '../types';

interface ReportsProps {
  refreshKey: number;
  onChanged: () => void;
  isAdmin: boolean;
  project?: string;
  onProjectChange: (project?: string) => void;
}

export function Reports({ refreshKey, onChanged, isAdmin, project, onProjectChange }: ReportsProps) {
  const [reports, setReports] = useState<ReportList>({ items: [], total: 0, page: 1, page_size: 20 });
  const [projects, setProjects] = useState<Project[]>([]);
  const [branch, setBranch] = useState<string>();
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [sortBy, setSortBy] = useState<ReportSortField>('created_at');
  const [sortOrder, setSortOrder] = useState<ReportSortOrder>('desc');
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
      sort_by: sortBy,
      sort_order: sortOrder,
    });
    if (project) params.set('project', project);
    if (branch) params.set('branch', branch);
    try {
      setReports(await api<ReportList>(`/reports?${params}`));
    } catch (error) {
      message.error((error as Error).message);
    } finally {
      setLoading(false);
    }
  }, [branch, page, pageSize, project, sortBy, sortOrder]);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  useEffect(() => {
    api<Project[]>('/projects').then(setProjects).catch(() => undefined);
  }, [refreshKey]);

  const restore = async (report: Report) => {
    const key = `report-${report.id}`;
    message.loading({ key, content: 'Отчёт поставлен в очередь на распаковку…', duration: 0 });
    try {
      await api(`/reports/${report.id}/restore`, { method: 'POST' });
      await load();
    } catch (error) {
      message.error({ key, content: (error as Error).message });
    }
  };

  const archive = async (report: Report) => {
    const key = `report-${report.id}`;
    message.loading({ key, content: 'Отчёт архивируется…', duration: 0 });
    try {
      await api(`/reports/${report.id}/archive`, { method: 'POST' });
      await load();
    } catch (error) {
      message.error({ key, content: (error as Error).message });
    }
  };

  const remove = async (report: Report) => {
    try {
      await api<void>(`/reports/${report.id}`, { method: 'DELETE' });
      message.success('Отчёт удалён');
      if (reports.items.length === 1 && page > 1) {
        setPage((value) => value - 1);
      } else {
        await load();
      }
      onChanged();
    } catch (error) {
      message.error((error as Error).message);
    }
  };

  const columnSortOrder = (field: ReportSortField) => (
    sortBy === field ? (sortOrder === 'asc' ? 'ascend' : 'descend') : null
  );

  const columns: ColumnsType<Report> = [
    {
      title: 'Запуск',
      dataIndex: 'title',
      key: 'title',
      width: 260,
      sorter: true,
      sortOrder: columnSortOrder('title'),
      render: (_, report) => (
        <div>
          {report.status === 'ready' ? (
            <Typography.Link href={report.url} target="_blank" rel="noopener noreferrer" strong>
              {report.title || (report.pipeline_id ? `Pipeline #${report.pipeline_id}` : `Отчёт ${report.id.slice(0, 8)}`)}
              {' '}<ExportOutlined />
            </Typography.Link>
          ) : (
            <Typography.Text strong>
              {report.title || (report.pipeline_id ? `Pipeline #${report.pipeline_id}` : `Отчёт ${report.id.slice(0, 8)}`)}
            </Typography.Text>
          )}
          <br />
          <Typography.Text type="secondary" className="mono">{report.id.slice(0, 8)}</Typography.Text>
        </div>
      ),
    },
    {
      title: 'Статус',
      dataIndex: 'status',
      key: 'status',
      width: 150,
      sorter: true,
      sortOrder: columnSortOrder('status'),
      render: (_, report) => {
        if (report.status === 'ready') return <Tag color="green">Готов</Tag>;
        if (report.status === 'archiving') return <Tag color="gold">Архивирование</Tag>;
        if (report.status === 'restoring') return <Tag icon={<LoadingOutlined />} color="blue">Распаковка</Tag>;
        return (
          <Tooltip title={report.restore_error || 'Отчёт хранится в сжатом архиве'}>
            <Button size="small" icon={<CloudDownloadOutlined />} onClick={() => void restore(report)}>
              Восстановить
            </Button>
          </Tooltip>
        );
      },
    },
    {
      title: 'Проект',
      dataIndex: 'project_slug',
      width: 160,
      sorter: true,
      sortOrder: columnSortOrder('project_slug'),
      render: (slug: string) => projects.find((item) => item.slug === slug)?.name ?? slug,
    },
    {
      title: 'Ветка / commit',
      dataIndex: 'branch',
      key: 'branch',
      width: 190,
      sorter: true,
      sortOrder: columnSortOrder('branch'),
      render: (_, report) => (
        <div>
          {report.branch ? <Tag color="blue">{report.branch}</Tag> : <Typography.Text type="secondary">Без ветки</Typography.Text>}
          {report.commit_sha && <Typography.Text type="secondary" className="mono">{report.commit_sha.slice(0, 8)}</Typography.Text>}
        </div>
      ),
    },
    {
      title: 'Создан',
      dataIndex: 'created_at',
      width: 165,
      sorter: true,
      sortOrder: columnSortOrder('created_at'),
      render: formatDate,
    },
    {
      title: 'Истекает',
      dataIndex: 'expires_at',
      width: 165,
      sorter: true,
      sortOrder: columnSortOrder('expires_at'),
      render: (value: string | null) => value ? formatDate(value) : <Tag color="green">Бессрочно</Tag>,
    },
    {
      title: 'На диске',
      dataIndex: 'size_bytes',
      width: 120,
      sorter: true,
      sortOrder: columnSortOrder('size_bytes'),
      render: (size: number, report) => (
        <Tooltip title={`Архив загрузки: ${formatBytes(report.archive_size_bytes)} · файлов: ${report.file_count}`}>
          <span>{formatBytes(size)}</span>
        </Tooltip>
      ),
    },
    {
      title: '',
      key: 'actions',
      width: 140,
      render: (_, report) => (
        <Space size={4}>
          {report.pipeline_url && (
            <Tooltip title="Открыть pipeline">
              <Button
                size="small"
                href={report.pipeline_url}
                target="_blank"
                rel="noopener noreferrer"
                icon={<ExportOutlined />}
                aria-label="Открыть pipeline"
              />
            </Tooltip>
          )}
          <Tooltip title={report.status === 'archived' ? 'Скачать отчёт (.tar.gz)' : 'Скачивание доступно после архивирования'}>
            <Button
              size="small"
              icon={<DownloadOutlined />}
              href={report.status === 'archived' ? `/api/v1/reports/${report.id}/download` : undefined}
              disabled={report.status !== 'archived'}
              aria-label="Скачать отчёт"
            />
          </Tooltip>
          <Tooltip title={report.status === 'ready' ? 'Архивировать отчёт' : report.status === 'archived' ? 'Отчёт уже архивирован' : 'Дождитесь завершения операции'}>
            <Button
              size="small"
              icon={<FileZipOutlined />}
              onClick={() => void archive(report)}
              disabled={report.status !== 'ready'}
              aria-label="Архивировать отчёт"
            />
          </Tooltip>
          {isAdmin && (
            <Popconfirm
              title="Удалить отчёт?"
              okText="Удалить"
              okButtonProps={{ danger: true }}
              cancelText="Отмена"
              onConfirm={() => remove(report)}
            >
              <Button size="small" danger icon={<DeleteOutlined />} aria-label="Удалить отчёт" />
            </Popconfirm>
          )}
        </Space>
      ),
    },
  ];

  const pagination: TablePaginationConfig = {
    current: page,
    pageSize,
    total: reports.total,
    showSizeChanger: true,
    showTotal: (total) => `Всего: ${total}`,
  };

  const handleTableChange: TableProps<Report>['onChange'] = (nextPagination, _filters, sorter) => {
    const activeSorter = Array.isArray(sorter) ? sorter[0] : sorter;
    const nextSortBy = activeSorter?.order
      ? activeSorter.field as ReportSortField
      : 'created_at';
    const nextSortOrder: ReportSortOrder = activeSorter?.order === 'ascend' ? 'asc' : 'desc';
    const sortingChanged = nextSortBy !== sortBy || nextSortOrder !== sortOrder;
    const nextPageSize = nextPagination.pageSize ?? pageSize;

    setSortBy(nextSortBy);
    setSortOrder(nextSortOrder);
    setPageSize(nextPageSize);
    setPage(sortingChanged || nextPageSize !== pageSize ? 1 : nextPagination.current ?? 1);
  };

  const selectedProject = projects.find((item) => item.slug === project);

  return (
    <div>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>{selectedProject ? `Отчёты: ${selectedProject.name}` : 'Отчёты'}</Typography.Title>
          <Typography.Text type="secondary">История запусков и постоянные ссылки на результаты</Typography.Text>
        </div>
        <Button icon={<ReloadOutlined />} onClick={() => void load()} aria-label="Обновить отчёты" />
      </div>
      <Space wrap className="filters">
        <Select
          allowClear
          showSearch
          placeholder="Все проекты"
          value={project}
          onChange={(value) => {
            onProjectChange(value);
            setPage(1);
          }}
          options={projects.map((item) => ({ value: item.slug, label: item.name }))}
          className="project-filter"
        />
        <Input.Search
          allowClear
          placeholder="Точное название ветки"
          onSearch={(value) => {
            setBranch(value || undefined);
            setPage(1);
          }}
          className="branch-filter"
        />
      </Space>
      <Table
        rowKey="id"
        loading={loading}
        columns={columns}
        dataSource={reports.items}
        pagination={pagination}
        onChange={handleTableChange}
        scroll={{ x: 1190 }}
        className="panel-table"
        size="middle"
      />
    </div>
  );
}
