import i18n from './i18n';

function locale(): string {
  return i18n.resolvedLanguage === 'en' ? 'en-US' : 'ru-RU';
}

export function formatBytes(value: number): string {
  const units = [
    i18n.t('units.bytes'),
    i18n.t('units.kilobytes'),
    i18n.t('units.megabytes'),
    i18n.t('units.gigabytes'),
    i18n.t('units.terabytes'),
  ];
  if (!value) return `0 ${units[0]}`;
  const index = Math.min(Math.floor(Math.log(value) / Math.log(1024)), units.length - 1);
  const amount = value / 1024 ** index;
  return `${amount.toLocaleString(locale(), { maximumFractionDigits: index ? 1 : 0 })} ${units[index]}`;
}

export function formatDate(value: string | null): string {
  if (!value) return i18n.t('common.notSet');
  const normalized = /(?:Z|[+-]\d\d:\d\d)$/.test(value) ? value : `${value}Z`;
  return new Date(normalized).toLocaleString(locale(), {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function retentionLabel(days: number | null, fallback: number): string {
  const value = days ?? fallback;
  if (value === 0) return i18n.t('common.indefinite');
  const suffix = days === null ? i18n.t('common.defaultSuffix') : '';
  return `${i18n.t('common.daysShort', { count: value })}${suffix}`;
}
