const configuredApiBase = (import.meta.env.VITE_API_BASE_URL || '').trim().replace(/\/$/, '');

/** Build an API URL for local same-origin development or a separately hosted API. */
export function apiUrl(path: string): string {
  const normalized = path.startsWith('/') ? path : `/${path}`;
  return `${configuredApiBase}${normalized}`;
}
