export type Kind = 'manual' | 'schedule' | 'webhook' | 'agent' | 'tool' | 'branch' | 'transform' | 'approval' | 'output';
export type Step = { id: string; kind: Kind; label: string; config: Record<string, unknown>; x: number; y: number; retries: number; timeout: number };
export type Link = { source: string; target: string; when?: 'true' | 'false' | null };
export type Workflow = { name: string; description: string; demo: boolean; nodes: Step[]; edges: Link[] };
export type Saved = Workflow & { id: string; updated: string };
export type Run = { id: string; workflow_id: string; name: string; demo: boolean; status: string; created: string; finished: string | null; result: unknown };
export type RunEvent = { id: number; time: string; node_id: string | null; status: string;
  detail?: { message?: string; attempt?: number; label?: string; actions?: { label: string; tool: string }[] } };
export type Schedule = { id: string; kind: string; active: boolean; next_at: string; seconds?: number };
export type Tool = { name: string; description: string; input: unknown; output: unknown; approval?: boolean };
export type Server = { name: string; enabled: boolean; local_demo: boolean };
export type Credential = { key: string; configured: boolean; model?: string };

export async function api<T>(path: string, method = 'GET', data?: unknown): Promise<T> {
  const response = await fetch('/api' + path, {
    method,
    headers: data === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  if (response.status === 401 && path !== '/session') window.dispatchEvent(new Event('relay-auth'));
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body?.detail;
    throw new Error(Array.isArray(detail) ? detail.map(item => item.message).join(' · ') : detail || 'Relay could not complete the request.');
  }
  return body as T;
}

export const stamp = (date: string) => new Intl.DateTimeFormat(undefined, {
  month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
}).format(new Date(date));

export const terminal = ['succeeded', 'failed', 'cancelled', 'interrupted'];
export const format = (data: unknown) => JSON.stringify(data, null, 2);
