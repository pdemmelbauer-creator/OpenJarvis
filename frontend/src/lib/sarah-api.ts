import { getBase } from './api';

export type Mood = 'calm' | 'attentive' | 'alert';

export interface SarahPolicy {
  default_level: number;
  channel_levels: Record<string, number>;
  contact_levels: Record<string, number>;
  unknown_contact_cap: number;
  quiet_hours: number[];
  signature: string;
}

export interface SarahStatus {
  name: string;
  mood: Mood;
  greeting: string;
  brain: { nodes: number; edges: number; kinds: Record<string, number> };
  queue: Record<string, number>;
  threats_blocked: number;
  policy: SarahPolicy;
  levels: Record<string, number>;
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
  const res = await fetch(`${getBase()}/api/sarah${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  });
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
  return res.json();
}

export const sarah = {
  status: () => req<SarahStatus>('/status'),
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
  setPolicy: (patch: Partial<SarahPolicy>) =>
    req<{ policy: SarahPolicy; comment: string }>('/policy', {
      method: 'PUT',
      body: JSON.stringify(patch),
    }),
  audit: () => req<{ entries: AuditEntry[] }>('/audit?limit=30'),
};

/** Speak a line with the browser voice (fallback until backend TTS is wired). */
export function speak(text: string, enabled: boolean) {
  if (!enabled || !text || typeof window === 'undefined' || !window.speechSynthesis) return;
  const synth = window.speechSynthesis;
  synth.cancel();
  const u = new SpeechSynthesisUtterance(text);
  const voices = synth.getVoices();
  const preferred =
    voices.find((v) => v.lang.startsWith('de') && /female|anna|petra|helena|katja|vicki/i.test(v.name)) ||
    voices.find((v) => v.lang.startsWith('de')) ||
    voices[0];
  if (preferred) u.voice = preferred;
  u.lang = preferred?.lang || 'de-DE';
  u.rate = 0.98;
  u.pitch = 0.92;
  synth.speak(u);
}
