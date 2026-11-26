import { useCallback, useEffect, useState } from 'react';
import {
  CodeOutlined,
  DeleteOutlined,
  EditOutlined,
  HistoryOutlined,
  PlusOutlined,
  ReloadOutlined,
  StopOutlined,
} from '@ant-design/icons';
import {
  Alert,
  Button,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Space,
  Table,
  Tooltip,
  Typography,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useTranslation } from 'react-i18next';
import { api } from '../api';
import { formatBytes, formatDate } from '../format';
import type { Project, ProjectWithToken } from '../types';
import { CiModal } from './CiModal';

interface ProjectsProps {
  refreshKey: number;
  onChanged: () => void;
  isAdmin: boolean;
  onOpenReports: (projectSlug: string) => void;
}

interface ProjectFormValues {
  name: string;
  slug: string;
  retention_days: number | null;
  max_reports: number | null;
}

export function Projects({ refreshKey, onChanged, isAdmin, onOpenReports }: ProjectsProps) {
  const { t } = useTranslation();
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<Project | null>(null);
  const [ciProject, setCiProject] = useState<Project | null>(null);
  const [issuedToken, setIssuedToken] = useState<{ token: string; name: string } | null>(null);
  const [form] = Form.useForm<ProjectFormValues>();

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setProjects(await api<Project[]>('/projects'));
    } catch (error) {
      message.error((error as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  const openCreate = () => {
    setEditing(null);
    form.setFieldsValue({ name: '', slug: '', retention_days: null, max_reports: null });
    setFormOpen(true);
  };

  const openEdit = (project: Project) => {
    setEditing(project);
    form.setFieldsValue({
      name: project.name,
      slug: project.slug,
      retention_days: project.retention_days,
      max_reports: project.max_reports,
    });
    setFormOpen(true);
  };

  const submit = async () => {
    const values = await form.validateFields();
    setSaving(true);
    try {
      if (editing) {
        await api<Project>(`/projects/${editing.slug}`, {
          method: 'PATCH',
          body: JSON.stringify({
            name: values.name,
            retention_days: values.retention_days,
            max_reports: values.max_reports,
          }),
        });
        message.success(t('projects.saved'));
      } else {
        const result = await api<ProjectWithToken>('/projects', {
          method: 'POST',
          body: JSON.stringify(values),
        });
        setIssuedToken({ token: result.token, name: result.project.name });
        message.success(t('projects.created'));
      }
      setFormOpen(false);
      await load();
      onChanged();
    } catch (error) {
      message.error((error as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const rotateToken = async (project: Project) => {
    try {
      const result = await api<ProjectWithToken>(`/projects/${project.slug}/token`, { method: 'POST' });
      setIssuedToken({ token: result.token, name: project.name });
    } catch (error) {
      message.error((error as Error).message);
    }
  };

  const remove = async (project: Project) => {
    try {
      await api<void>(`/projects/${project.slug}`, { method: 'DELETE' });
      message.success(t('projects.deleted'));
      await load();
      onChanged();
    } catch (error) {
      message.error((error as Error).message);
    }
  };

  const columns: ColumnsType<Project> = [
    {
      title: t('projects.project'),
      dataIndex: 'name',
      render: (name: string, project) => (
        <div>
          <Typography.Text strong>{name}</Typography.Text>
          <br />
          <Typography.Text type="secondary" copyable={{ text: project.slug }}>
            {project.slug}
          </Typography.Text>
        </div>
      ),
    },
    {
      title: t('projects.reports'),
      dataIndex: 'report_count',
      width: 110,
      render: (count: number, project) => (
        <Button
          type="link"
          size="small"
          icon={<HistoryOutlined />}
          onClick={() => onOpenReports(project.slug)}
          className="report-count-link"
          aria-label={t('projects.openReports', { name: project.name })}
        >
          {count}
        </Button>
      ),
    },
    {
      title: t('projects.size'),
      dataIndex: 'size_bytes',
      width: 120,
      render: formatBytes,
    },
    {
      title: t('projects.latestRun'),
      dataIndex: 'latest_report_at',
      width: 170,
      render: formatDate,
    },
    {
      title: t('projects.retention'),
      dataIndex: 'retention_days',
      width: 140,
      render: (days: number | null) => days === null
        ? t('common.default')
        : days === 0 ? t('common.indefinite') : t('common.daysShort', { count: days }),
    },
    {
      title: '',
      key: 'actions',
      width: 265,
      render: (_, project) => (
        <Space size={4} wrap>
          <Tooltip title={t('projects.showCi')}>
            <Button size="small" icon={<CodeOutlined />} onClick={() => setCiProject(project)}>CI</Button>
          </Tooltip>
          {isAdmin && (
            <>
              <Tooltip title={t('projects.editSettings')}>
                <Button size="small" icon={<EditOutlined />} onClick={() => openEdit(project)} />
              </Tooltip>
              <Popconfirm
                title={t('projects.rotateTitle')}
                description={t('projects.rotateDescription')}
                okText={t('projects.rotate')}
                cancelText={t('common.cancel')}
                onConfirm={() => rotateToken(project)}
              >
                <Tooltip title={t('projects.rotate')}>
                  <Button size="small" danger icon={<StopOutlined />} aria-label={t('projects.rotate')} />
                </Tooltip>
              </Popconfirm>
              <Popconfirm
                title={t('projects.deleteTitle')}
                description={t('projects.deleteDescription')}
                okText={t('common.delete')}
                okButtonProps={{ danger: true }}
                cancelText={t('common.cancel')}
                onConfirm={() => remove(project)}
              >
                <Button size="small" danger icon={<DeleteOutlined />} />
              </Popconfirm>
            </>
          )}
        </Space>
      ),
    },
  ];

  return (
    <div>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>{t('projects.title')}</Typography.Title>
          <Typography.Text type="secondary">{t('projects.subtitle')}</Typography.Text>
        </div>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={() => void load()} aria-label={t('projects.refresh')} />
          {isAdmin && (
            <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
              {t('projects.newProject')}
            </Button>
          )}
        </Space>
      </div>
      <Table
        rowKey="id"
        loading={loading}
        columns={columns}
        dataSource={projects}
        pagination={false}
        scroll={{ x: 950 }}
        locale={{ emptyText: t('projects.empty') }}
        className="panel-table"
        size="middle"
      />

      <Modal
        open={formOpen}
        title={editing ? t('projects.editTitle') : t('projects.newProject')}
        okText={editing ? t('common.save') : t('common.create')}
        cancelText={t('common.cancel')}
        confirmLoading={saving}
        onOk={() => void submit()}
        onCancel={() => setFormOpen(false)}
      >
        <Form form={form} layout="vertical" requiredMark={false}>
          <Form.Item name="name" label={t('projects.name')} rules={[{ required: true, message: t('projects.enterName') }]}>
            <Input placeholder="Autotests" maxLength={200} />
          </Form.Item>
          <Form.Item
            name="slug"
            label={t('projects.slug')}
            extra={t('projects.slugExtra')}
            rules={[
              { required: true, message: t('projects.enterSlug') },
              { pattern: /^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$/, message: t('projects.invalidSlug') },
            ]}
          >
            <Input placeholder="autotests" disabled={Boolean(editing)} maxLength={64} />
          </Form.Item>
          <Form.Item
            name="retention_days"
            label={t('projects.retentionLabel')}
            extra={t('projects.retentionExtra')}
          >
            <InputNumber min={0} max={3650} precision={0} className="full-width" placeholder={t('common.default')} />
          </Form.Item>
          <Form.Item
            name="max_reports"
            label={t('projects.maxReports')}
            extra={t('projects.maxReportsExtra')}
          >
            <InputNumber min={0} max={100000} precision={0} className="full-width" placeholder={t('common.default')} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        open={Boolean(issuedToken)}
        title={t('projects.tokenTitle')}
        footer={<Button type="primary" onClick={() => setIssuedToken(null)}>{t('common.done')}</Button>}
        onCancel={() => setIssuedToken(null)}
      >
        <Alert
          type="warning"
          showIcon
          message={t('projects.saveToken', { name: issuedToken?.name ?? t('projects.fallbackProject') })}
          description={t('projects.tokenDescription')}
        />
        <Typography.Paragraph copyable={{ text: issuedToken?.token }} className="token-value">
          {issuedToken?.token}
        </Typography.Paragraph>
      </Modal>
      <CiModal project={ciProject} onClose={() => setCiProject(null)} />
    </div>
  );
}
