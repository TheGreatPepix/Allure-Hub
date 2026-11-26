import { useEffect, useState } from 'react';
import {
  FolderOpenOutlined,
  GlobalOutlined,
  HistoryOutlined,
  LockOutlined,
  LogoutOutlined,
  MoonOutlined,
  SettingOutlined,
  SunOutlined,
} from '@ant-design/icons';
import { Button, ConfigProvider, Form, Input, Layout, Menu, Modal, Space, Tooltip, Typography, message, theme } from 'antd';
import enUS from 'antd/locale/en_US';
import ruRU from 'antd/locale/ru_RU';
import { useTranslation } from 'react-i18next';
import { api, setAdminToken } from './api';
import { Projects } from './components/Projects';
import { Reports } from './components/Reports';
import { Settings } from './components/Settings';

const { Header, Sider, Content } = Layout;
const storageKey = 'allure-hub-admin-token';
const themeStorageKey = 'allure-hub-theme';

type Page = 'projects' | 'reports' | 'settings';

const initialProjectFilter = new URLSearchParams(window.location.search).get('project') || undefined;

export default function App() {
  const { t, i18n } = useTranslation();
  const isEnglish = i18n.resolvedLanguage === 'en';
  const pageTitles: Record<Page, string> = {
    reports: t('app.pages.reports'),
    projects: t('app.pages.projects'),
    settings: t('app.pages.settings'),
  };
  const [isAdmin, setIsAdmin] = useState(false);
  const [loginOpen, setLoginOpen] = useState(false);
  const [loggingIn, setLoggingIn] = useState(false);
  const [page, setPage] = useState<Page>('reports');
  const [projectFilter, setProjectFilter] = useState<string | undefined>(initialProjectFilter);
  const [refreshKey, setRefreshKey] = useState(0);
  const [isDark, setIsDark] = useState(() => {
    const saved = localStorage.getItem(themeStorageKey);
    return saved ? saved === 'dark' : window.matchMedia('(prefers-color-scheme: dark)').matches;
  });

  const logout = () => {
    sessionStorage.removeItem(storageKey);
    setAdminToken('');
    setIsAdmin(false);
    setLoginOpen(false);
  };

  useEffect(() => {
    document.documentElement.dataset.theme = isDark ? 'dark' : 'light';
    document.documentElement.style.colorScheme = isDark ? 'dark' : 'light';
    localStorage.setItem(themeStorageKey, isDark ? 'dark' : 'light');
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', isDark ? '#191c20' : '#ffffff');
  }, [isDark]);

  useEffect(() => {
    const saved = sessionStorage.getItem(storageKey);
    if (!saved) return;
    setAdminToken(saved);
    api('/session').then(() => setIsAdmin(true)).catch(() => logout());
  }, []);

  useEffect(() => {
    const onUnauthorized = () => logout();
    window.addEventListener('allure-hub:unauthorized', onUnauthorized);
    return () => window.removeEventListener('allure-hub:unauthorized', onUnauthorized);
  }, []);

  useEffect(() => {
    let socket: WebSocket | null = null;
    let reconnect: ReturnType<typeof setTimeout> | undefined;
    let disposed = false;

    const connect = () => {
      const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws';
      socket = new WebSocket(`${protocol}://${window.location.host}/ws`);
      socket.onmessage = (event) => {
        const data = JSON.parse(event.data as string);
        if (data.type !== 'report-status') return;
        const key = `report-${data.report_id}`;
        if (data.status === 'restoring') {
          message.loading({ key, content: t('notifications.restoring'), duration: 0 });
        } else if (data.status === 'ready' && data.error) {
          message.error({ key, content: t('notifications.archiveError', { error: data.error }) });
        } else if (data.status === 'ready') {
          message.success({
            key,
            content: <span>{t('notifications.reportReady')} <a href={data.url}>{t('notifications.open')}</a></span>,
            duration: 6,
          });
        } else if (data.status === 'archived' && data.error) {
          message.error({ key, content: t('notifications.restoreError', { error: data.error }) });
        } else if (data.status === 'archived') {
          message.success({ key, content: t('notifications.archived') });
        }
        setRefreshKey((value) => value + 1);
      };
      socket.onclose = () => {
        if (!disposed) reconnect = setTimeout(connect, 3000);
      };
    };

    connect();
    return () => {
      disposed = true;
      if (reconnect) clearTimeout(reconnect);
      socket?.close();
    };
  }, [t]);

  const login = async ({ token }: { token: string }) => {
    setLoggingIn(true);
    setAdminToken(token.trim());
    try {
      await api('/session');
      sessionStorage.setItem(storageKey, token.trim());
      setIsAdmin(true);
      setLoginOpen(false);
      setRefreshKey((value) => value + 1);
    } catch (error) {
      setAdminToken('');
      message.error((error as Error).message);
    } finally {
      setLoggingIn(false);
    }
  };

  const refresh = () => setRefreshKey((value) => value + 1);
  const openProjectReports = (slug: string) => {
    setProjectFilter(slug);
    setPage('reports');
  };

  return (
    <ConfigProvider
      locale={isEnglish ? enUS : ruRU}
      theme={{
        algorithm: isDark ? theme.darkAlgorithm : theme.defaultAlgorithm,
        token: {
          colorPrimary: '#2563eb',
          borderRadius: 6,
          colorBgLayout: isDark ? '#111315' : '#f4f5f7',
          fontFamily: 'Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif',
        },
        components: {
          Menu: {
            itemSelectedBg: isDark ? '#202b3d' : '#eaf0fd',
            itemSelectedColor: isDark ? '#9bbcf8' : '#1d4ed8',
          },
          Table: {
            headerBg: isDark ? '#20242a' : '#f8f9fb',
          },
        },
      }}
    >
      <Layout className="app-layout">
        <Sider breakpoint="lg" collapsedWidth={0} width={220} className="app-sider">
          <div className="sidebar-brand">
            <svg className="brand-logo" width="32" height="32" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
              <path fillRule="evenodd" clipRule="evenodd" d="M16 3.5 28.5 27h-6.1l-1.8-3.9h-9.2L9.6 27H3.5L16 3.5Zm0 8.6-2.4 5h4.8l-2.4-5Z" fill="currentColor" />
              <path d="m23.7 4.6 4.1 4.1-3.1 3.1-4.1-4.1 3.1-3.1Z" fill="currentColor" opacity="0.55" />
            </svg>
            <div><span>Allure Hub</span><small>{t('app.subtitle')}</small></div>
          </div>
          <Menu
            mode="inline"
            selectedKeys={[page]}
            onClick={({ key }) => {
              if (key === 'reports' || key === 'projects' || key === 'settings') setPage(key);
            }}
            items={[
              { key: 'reports', icon: <HistoryOutlined />, label: t('app.nav.reports') },
              { key: 'projects', icon: <FolderOpenOutlined />, label: t('app.nav.projects') },
              { key: 'settings', icon: <SettingOutlined />, label: t('app.nav.settings') },
            ]}
          />

        </Sider>
        <Layout>
          <Header className="app-header">
            <Typography.Text strong className="header-title">{pageTitles[page]}</Typography.Text>
            <Space size={8} className="header-actions">
              <Tooltip title={t('language.switchAria')}>
                <Button
                  icon={<GlobalOutlined />}
                  onClick={() => void i18n.changeLanguage(isEnglish ? 'ru' : 'en')}
                  aria-label={t('language.switchAria')}
                >
                  <span className="header-action-label">{isEnglish ? 'RU' : 'EN'}</span>
                </Button>
              </Tooltip>
              <Tooltip title={isDark ? t('app.lightTheme') : t('app.darkTheme')}>
                <Button
                  icon={isDark ? <SunOutlined /> : <MoonOutlined />}
                  onClick={() => setIsDark((value) => !value)}
                  aria-label={isDark ? t('app.enableLight') : t('app.enableDark')}
                />
              </Tooltip>
              {isAdmin ? (
                <Button icon={<LogoutOutlined />} onClick={logout}>
                  <span className="header-action-label">{t('app.finishAdmin')}</span>
                </Button>
              ) : (
                <Button icon={<LockOutlined />} onClick={() => setLoginOpen(true)}>
                  <span className="header-action-label">{t('app.admin')}</span>
                </Button>
              )}
            </Space>
          </Header>
          <Content className="app-content">
            {page === 'projects' && (
              <Projects
                refreshKey={refreshKey}
                onChanged={refresh}
                isAdmin={isAdmin}
                onOpenReports={openProjectReports}
              />
            )}
            {page === 'reports' && (
              <Reports
                refreshKey={refreshKey}
                onChanged={refresh}
                isAdmin={isAdmin}
                project={projectFilter}
                onProjectChange={setProjectFilter}
              />
            )}
            {page === 'settings' && <Settings refreshKey={refreshKey} isAdmin={isAdmin} />}
          </Content>
        </Layout>
        <Modal
          open={loginOpen}
          title={t('app.adminTitle')}
          footer={null}
          onCancel={() => setLoginOpen(false)}
        >
          <Typography.Paragraph type="secondary">
            {t('app.adminDescription')}
          </Typography.Paragraph>
          <Form onFinish={(values) => void login(values)} layout="vertical">
            <Form.Item name="token" label={t('app.adminToken')} rules={[{ required: true, message: t('app.enterToken') }]}>
              <Input.Password prefix={<LockOutlined />} placeholder="ALLURE_HUB_ADMIN_TOKEN" autoFocus />
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={loggingIn} block>{t('app.login')}</Button>
          </Form>
        </Modal>
      </Layout>
    </ConfigProvider>
  );
}
