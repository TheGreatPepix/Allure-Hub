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
        message.success('Настройки проекта сохранены');
      } else {
        const result = await api<ProjectWithToken>('/projects', {
          method: 'POST',
          body: JSON.stringify(values),
        });
        setIssuedToken({ token: result.token, name: result.project.name });
        message.success('Проект создан');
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
      message.success('Проект и его отчёты удалены');
      await load();
      onChanged();
    } catch (error) {
      message.error((error as Error).message);
    }
  };

  const columns: ColumnsType<Project> = [
    {
      title: 'Проект',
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
      title: 'Отчёты',
      dataIndex: 'report_count',
      width: 110,
      render: (count: number, project) => (
        <Button
          type="link"
          size="small"
          icon={<HistoryOutlined />}
          onClick={() => onOpenReports(project.slug)}
          className="report-count-link"
          aria-label={`Открыть отчёты проекта ${project.name}`}
        >
          {count}
        </Button>
      ),
    },
    {
      title: 'Объём',
      dataIndex: 'size_bytes',
      width: 120,
      render: formatBytes,
    },
    {
      title: 'Последний запуск',
      dataIndex: 'latest_report_at',
      width: 170,
      render: formatDate,
    },
    {
      title: 'Хранение',
      dataIndex: 'retention_days',
      width: 140,
      render: (days: number | null) => days === null ? 'По умолчанию' : days === 0 ? 'Бессрочно' : `${days} дн.`,
    },
    {
      title: '',
      key: 'actions',
      width: 265,
      render: (_, project) => (
        <Space size={4} wrap>
          <Tooltip title="Показать GitLab CI джобу">
            <Button size="small" icon={<CodeOutlined />} onClick={() => setCiProject(project)}>CI</Button>
          </Tooltip>
          {isAdmin && (
            <>
              <Tooltip title="Изменить настройки">
                <Button size="small" icon={<EditOutlined />} onClick={() => openEdit(project)} />
              </Tooltip>
              <Popconfirm
                title="Перевыпустить токен?"
                description="Старый токен сразу перестанет работать."
                okText="Перевыпустить"
                cancelText="Отмена"
                onConfirm={() => rotateToken(project)}
              >
                <Tooltip title="Перевыпустить токен">
                  <Button size="small" danger icon={<StopOutlined />} aria-label="Перевыпустить токен" />
                </Tooltip>
              </Popconfirm>
              <Popconfirm
                title="Удалить проект?"
                description="Все сохранённые отчёты будут удалены безвозвратно."
                okText="Удалить"
                okButtonProps={{ danger: true }}
                cancelText="Отмена"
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
          <Typography.Title level={2}>Проекты</Typography.Title>
          <Typography.Text type="secondary">Проекты, токены загрузки и правила хранения</Typography.Text>
        </div>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={() => void load()} aria-label="Обновить проекты" />
          {isAdmin && <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>Новый проект</Button>}
        </Space>
      </div>
      <Table
        rowKey="id"
        loading={loading}
        columns={columns}
        dataSource={projects}
        pagination={false}
        scroll={{ x: 950 }}
        locale={{ emptyText: 'Создайте первый проект, чтобы подключить автотесты' }}
        className="panel-table"
        size="middle"
      />

      <Modal
        open={formOpen}
        title={editing ? 'Настройки проекта' : 'Новый проект'}
        okText={editing ? 'Сохранить' : 'Создать'}
        cancelText="Отмена"
        confirmLoading={saving}
        onOk={() => void submit()}
        onCancel={() => setFormOpen(false)}
      >
        <Form form={form} layout="vertical" requiredMark={false}>
          <Form.Item name="name" label="Название" rules={[{ required: true, message: 'Введите название' }]}>
            <Input placeholder="Autotests" maxLength={200} />
          </Form.Item>
          <Form.Item
            name="slug"
            label="Slug для API"
            extra="Строчные латинские буквы, цифры и дефис. После создания не меняется."
            rules={[
              { required: true, message: 'Введите slug' },
              { pattern: /^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$/, message: 'Недопустимый slug' },
            ]}
          >
            <Input placeholder="autotests" disabled={Boolean(editing)} maxLength={64} />
          </Form.Item>
          <Form.Item
            name="retention_days"
            label="Срок хранения, дней"
            extra="Пусто: глобальное значение. 0: хранить бессрочно."
          >
            <InputNumber min={0} max={3650} precision={0} className="full-width" placeholder="По умолчанию" />
          </Form.Item>
          <Form.Item
            name="max_reports"
            label="Максимум отчётов"
            extra="Пусто: глобальное значение. 0: без ограничения. Старые удаляются автоматически."
          >
            <InputNumber min={0} max={100000} precision={0} className="full-width" placeholder="По умолчанию" />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        open={Boolean(issuedToken)}
        title="Токен проекта"
        footer={<Button type="primary" onClick={() => setIssuedToken(null)}>Готово</Button>}
        onCancel={() => setIssuedToken(null)}
      >
        <Alert
          type="warning"
          showIcon
          message={`Сохраните токен для ${issuedToken?.name ?? 'проекта'} сейчас`}
          description="Он показывается только один раз. В базе хранится только его хеш."
        />
        <Typography.Paragraph copyable={{ text: issuedToken?.token }} className="token-value">
          {issuedToken?.token}
        </Typography.Paragraph>
      </Modal>
      <CiModal project={ciProject} onClose={() => setCiProject(null)} />
    </div>
  );
}
