export function formatBytes(value: number): string {
  if (!value) return '0 Б';
  const units = ['Б', 'КБ', 'МБ', 'ГБ', 'ТБ'];
  const index = Math.min(Math.floor(Math.log(value) / Math.log(1024)), units.length - 1);
  const amount = value / 1024 ** index;
  return `${amount.toLocaleString('ru-RU', { maximumFractionDigits: index ? 1 : 0 })} ${units[index]}`;
}

export function formatDate(value: string | null): string {
  if (!value) return 'Не задано';
  const normalized = /(?:Z|[+-]\d\d:\d\d)$/.test(value) ? value : `${value}Z`;
  return new Date(normalized).toLocaleString('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function retentionLabel(days: number | null, fallback: number): string {
  const value = days ?? fallback;
  return value === 0 ? 'Бессрочно' : `${value} дн.${days === null ? ' (по умолчанию)' : ''}`;
}
