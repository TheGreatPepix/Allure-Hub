import { useEffect, useState } from 'react';
import { SaveOutlined } from '@ant-design/icons';
import { Alert, Button, Descriptions, Form, InputNumber, Typography, message } from 'antd';
import { api } from '../api';
import { formatBytes } from '../format';
import type { Meta, Stats } from '../types';

interface SettingsProps {
  refreshKey: number;
  isAdmin: boolean;
}

interface SettingsFormValues {
  default_retention_days: number;
  archive_after_days: number;
  max_reports_per_project: number;
  max_upload_mb: number;
  max_extracted_mb: number;
  max_files_per_report: number;
  cleanup_interval_seconds: number;
}

const mib = 1024 ** 2;

export function Settings({ refreshKey, isAdmin }: SettingsProps) {
  const [form] = Form.useForm<SettingsFormValues>();
  const [stats, setStats] = useState<Stats>({ projects: 0, reports: 0, size_bytes: 0 });
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    Promise.all([api<Meta>('/meta'), api<Stats>('/stats')]).then(([settings, systemStats]) => {
      setStats(systemStats);
      form.setFieldsValue({
        default_retention_days: settings.default_retention_days,
        archive_after_days: settings.archive_after_days,
        max_reports_per_project: settings.max_reports_per_project,
        max_upload_mb: Math.round(settings.max_upload_size / mib),
        max_extracted_mb: Math.round(settings.max_extracted_size / mib),
        max_files_per_report: settings.max_files_per_report,
        cleanup_interval_seconds: settings.cleanup_interval_seconds,
      });
    }).catch((error) => message.error((error as Error).message));
  }, [form, refreshKey]);

  const save = async (values: SettingsFormValues) => {
    setSaving(true);
    try {
      await api<Meta>('/meta', {
        method: 'PATCH',
        body: JSON.stringify({
          default_retention_days: values.default_retention_days,
          archive_after_days: values.archive_after_days,
          max_reports_per_project: values.max_reports_per_project,
          max_upload_size: values.max_upload_mb * mib,
          max_extracted_size: values.max_extracted_mb * mib,
          max_files_per_report: values.max_files_per_report,
          cleanup_interval_seconds: values.cleanup_interval_seconds,
        }),
      });
      message.success('Настройки сохранены и применены');
    } catch (error) {
      message.error((error as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>Хранение</Typography.Title>
          <Typography.Text type="secondary">Глобальные ограничения сервиса</Typography.Text>
        </div>
        {isAdmin && (
          <Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={() => form.submit()}>
            Сохранить
          </Button>
        )}
      </div>
      <Alert
        type="info"
        showIcon
        message="Изменения применяются сразу. Редактирование доступно только администратору."
      />
      <Descriptions bordered column={{ xs: 1, sm: 2 }} className="settings-list" title="Система">

        <Descriptions.Item label="Проекты">{stats.projects}</Descriptions.Item>
        <Descriptions.Item label="Сохранённые отчёты">{stats.reports}</Descriptions.Item>
        <Descriptions.Item label="Занято на диске">{formatBytes(stats.size_bytes)}</Descriptions.Item>
      </Descriptions>
      <Form
        form={form}
        layout="vertical"
        disabled={!isAdmin}
        onFinish={(values) => void save(values)}
        className="settings-form"
        requiredMark={false}
      >
        <Form.Item
          name="default_retention_days"
          label="Срок хранения по умолчанию, дней"
          extra="Действует на новые отчёты. 0: бессрочно."
          rules={[{ required: true }]}
        >
          <InputNumber min={0} max={3650} precision={0} />
        </Form.Item>
        <Form.Item
          name="archive_after_days"
          label="Архивировать после, дней"
          extra="Отсчитывается от создания или последнего просмотра. 0: не архивировать."
          rules={[{ required: true }]}
        >
          <InputNumber min={0} max={3650} precision={0} />
        </Form.Item>
        <Form.Item
          name="max_reports_per_project"
          label="Максимум отчётов на проект"
          extra="0: без ограничения. Применяется при загрузке и очистке."
          rules={[{ required: true }]}
        >
          <InputNumber min={0} max={100000} precision={0} />
        </Form.Item>
        <Form.Item
          name="cleanup_interval_seconds"
          label="Интервал фоновой очистки, секунд"
          extra="Новое значение используется после текущего цикла."
          rules={[{ required: true }]}
        >
          <InputNumber min={60} step={60} precision={0} />
        </Form.Item>
        <Form.Item name="max_upload_mb" label="Максимальный архив загрузки, МиБ" rules={[{ required: true }]}>
          <InputNumber min={1} precision={0} />
        </Form.Item>
        <Form.Item name="max_extracted_mb" label="Максимум после распаковки, МиБ" rules={[{ required: true }]}>
          <InputNumber min={1} precision={0} />
        </Form.Item>
        <Form.Item name="max_files_per_report" label="Максимум файлов в отчёте" rules={[{ required: true }]}>
          <InputNumber min={1} precision={0} />
        </Form.Item>
      </Form>
    </div>
  );
}
