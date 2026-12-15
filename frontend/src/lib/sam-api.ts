import { getBase } from './api';

export type Mood = 'calm' | 'attentive' | 'alert';

export interface SamPolicy {
  default_level: number;
  channel_levels: Record<string, number>;
  contact_levels: Record<string, number>;
  unknown_contact_cap: number;
  quiet_hours: number[];
  signature: string;
}

export interface SamStatus {
  name: string;
  mood: Mood;
  greeting: string;
  brain: { nodes: number; edges: number; kinds: Record<string, number> };
  queue: Record<string, number>;
  threats_blocked: number;
  policy: SamPolicy;
  levels: Record<string, number>;
  whatsapp: WhatsAppStatus;
}

export interface WhatsAppStatus {
  mode: 'off' | 'linked' | 'cloud';
  connected?: boolean;
  state?: string;
  qr?: string;
  detail?: string;
}

export interface BrainNode {
  id: string;
  title: string;
  body: string;
  kind: string;
  tags: string[];
  importance: number;
  created_at: number;
  updated_at: number;
  snippet?: string;
}

export interface GraphData {
  nodes: { id: string; title: string; kind: string; importance: number; degree: number }[];
  edges: { source: string; target: string; relation: string; weight: number }[];
}

export interface ThreatSignal { id: string; weight: number; detail: string }
export interface ThreatReport {
  score: number;
  level: 'safe' | 'caution' | 'danger' | 'critical';
  signals: ThreatSignal[];
  urls: string[];
  recommendation: string;
  blocks_autonomy: boolean;
  comment?: string;
}

export interface QueueItem {
  id: string;
  channel: string;
  sender: string;
  sender_name: string;
  inbound: string;
  reply: string;
  action: string;
  intent: string;
  reason: string;
  threat: ThreatReport;
  status: string;
  created_at: number;
}

export interface AuditEntry { id: number; ts: number; kind: string; summary: string }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${getBase()}/api/sam${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  });
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
  return res.json();
}

export interface CommandResult {
  speech: string;
  action: string;
  focus_id: string;
  data: Record<string, unknown>;
  expects_reply: boolean;
}

export const sam = {
  command: (text: string, focus_id = '') =>
    req<CommandResult>('/command', { method: 'POST', body: JSON.stringify({ text, focus_id }) }),
  events: (since: number) => req<{ items: QueueItem[]; now: number }>(`/events?since=${since}`),
  status: () => req<SamStatus>('/status'),
  voice: (event: string) => req<{ text: string }>(`/voice/${event}`),
  capture: (body: { title: string; body?: string; kind?: string; tags?: string[] }) =>
    req<{ node: BrainNode; comment: string }>('/brain/capture', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  search: (q: string) =>
    req<{ results: BrainNode[] }>(`/brain/search?q=${encodeURIComponent(q)}`),
  recent: () => req<{ nodes: BrainNode[] }>('/brain/recent?limit=12'),
  graph: () => req<GraphData>('/brain/graph?limit=150'),
  scan: (text: string, sender = '') =>
    req<ThreatReport>('/guardian/scan', {
      method: 'POST',
      body: JSON.stringify({ text, sender }),
    }),
  inbound: (body: { channel: string; sender: string; text: string; sender_name?: string; known_contact?: boolean }) =>
    req<{ action: string; reason: string; reply: string; comment: string }>('/inbound', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  queue: (status?: string) =>
    req<{ items: QueueItem[] }>(`/queue${status ? `?status=${status}` : ''}`),
  resolve: (id: string, approve: boolean, reply?: string) =>
    req<{ item: QueueItem; dispatched: boolean }>(`/queue/${id}/resolve`, {
      method: 'POST',
      body: JSON.stringify({ approve, reply }),
    }),
  setPolicy: (patch: Partial<SamPolicy>) =>
    req<{ policy: SamPolicy; comment: string }>('/policy', {
      method: 'PUT',
      body: JSON.stringify(patch),
    }),
  audit: () => req<{ entries: AuditEntry[] }>('/audit?limit=30'),
};
