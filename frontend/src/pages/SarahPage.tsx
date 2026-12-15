import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Brain, ShieldCheck, ShieldAlert, Inbox, Volume2, VolumeX, Search, Plus, Check, X,
  Pencil, Activity, SlidersHorizontal, Radio, Send,
} from 'lucide-react';
import { NeuralCore } from '../components/Sarah/NeuralCore';
import { BrainGraph } from '../components/Sarah/BrainGraph';
import '../components/Sarah/sarah.css';
import {
  sarah, speak,
  type AuditEntry, type BrainNode, type GraphData, type Mood, type QueueItem,
  type SarahStatus, type ThreatReport,
} from '../lib/sarah-api';

const LEVEL_NAMES = ['Beobachten', 'Melden', 'Entwurf', 'Assistenz', 'Autonom'];
const LEVEL_HINTS = [
  'Liest mit, tut nichts.',
  'Meldet Wichtiges an dich.',
  'Bereitet Antworten vor – du gibst frei.',
  'Routine selbst, Rest als Entwurf.',
  'Handelt selbst – außer Geld, Recht, Gesundheit & Bedrohungen.',
];
const CHANNELS = [
  { id: 'whatsapp', label: 'WhatsApp' },
  { id: 'email', label: 'E-Mail' },
  { id: 'sms', label: 'SMS / iMessage' },
  { id: 'telegram', label: 'Telegram' },
];
const KINDS = ['note', 'idea', 'person', 'project', 'task', 'fact', 'place'];
const KIND_DE: Record<string, string> = {
  note: 'Notiz', idea: 'Idee', person: 'Person', project: 'Projekt', task: 'Aufgabe', fact: 'Fakt', place: 'Ort',
};

function useTypewriter(text: string) {
  const [out, setOut] = useState('');
  useEffect(() => {
    setOut('');
    if (!text) return;
    let i = 0;
    const id = setInterval(() => {
      i += 2;
      setOut(text.slice(0, i));
      if (i >= text.length) clearInterval(id);
    }, 18);
    return () => clearInterval(id);
  }, [text]);
  return out;
}

function levelClass(level: string) {
  return level === 'critical' ? 'sx-level-crit' : level === 'danger' ? 'sx-level-danger'
    : level === 'caution' ? 'sx-level-caution' : 'sx-level-safe';
}

function ago(ts: number) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return 'gerade eben';
  if (s < 3600) return `vor ${Math.floor(s / 60)} min`;
  if (s < 86400) return `vor ${Math.floor(s / 3600)} h`;
  return `vor ${Math.floor(s / 86400)} d`;
}

export function SarahPage() {
  const [status, setStatus] = useState<SarahStatus | null>(null);
  const [offline, setOffline] = useState(false);
  const [utterance, setUtterance] = useState('');
  const [speaking, setSpeaking] = useState(false);
  const [voiceOn, setVoiceOn] = useState(() => localStorage.getItem('sarah-voice') === '1');
  const [graph, setGraph] = useState<GraphData | null>(null);
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [results, setResults] = useState<BrainNode[] | null>(null);
  const [query, setQuery] = useState('');
  const [cap, setCap] = useState({ title: '', body: '', kind: 'note' });
  const [scanText, setScanText] = useState('');
  const [scan, setScan] = useState<ThreatReport | null>(null);
  const [editing, setEditing] = useState<Record<string, string>>({});
  const [clock, setClock] = useState(new Date());
  const typed = useTypewriter(utterance);
  const voiceRef = useRef(voiceOn);
  voiceRef.current = voiceOn;

  const say = useCallback((text: string) => {
    if (!text) return;
    setUtterance(text);
    setSpeaking(true);
    speak(text, voiceRef.current);
    window.setTimeout(() => setSpeaking(false), Math.min(9000, 900 + text.length * 55));
  }, []);

  const refresh = useCallback(async () => {
    try {
      const [st, g, q, a] = await Promise.all([
        sarah.status(), sarah.graph(), sarah.queue('pending'), sarah.audit(),
      ]);
      setStatus(st); setGraph(g); setQueue(q.items); setAudit(a.entries); setOffline(false);
      return st;
    } catch {
      setOffline(true);
      return null;
    }
  }, []);

  useEffect(() => {
    refresh().then((st) => st && say(st.greeting));
    const poll = setInterval(refresh, 10000);
    const tick = setInterval(() => setClock(new Date()), 1000);
    return () => { clearInterval(poll); clearInterval(tick); };
  }, [refresh, say]);

  useEffect(() => { localStorage.setItem('sarah-voice', voiceOn ? '1' : '0'); }, [voiceOn]);

  const mood: Mood = offline ? 'alert' : status?.mood ?? 'calm';
  const pending = status?.queue.pending ?? 0;

  // ------------------------------------------------------------ actions
  const doCapture = async () => {
    if (!cap.title.trim()) return;
    const r = await sarah.capture({ title: cap.title, body: cap.body, kind: cap.kind });
    setCap({ title: '', body: '', kind: cap.kind });
    say(r.comment);
    refresh();
  };
  const doSearch = async () => {
    if (!query.trim()) { setResults(null); return; }
    setResults((await sarah.search(query)).results);
  };
  const doScan = async () => {
    if (!scanText.trim()) return;
    const r = await sarah.scan(scanText);
    setScan(r);
    say(r.comment || (r.level === 'safe'
      ? 'Keine Bedrohungsmerkmale. Diese Nachricht ist unauffällig.'
      : `Bedrohungsstufe ${r.level}. ${r.recommendation}`));
  };
  const doSimulate = async () => {
    if (!scanText.trim()) return;
    const r = await sarah.inbound({ channel: 'whatsapp', sender: '+43 660 0000000', sender_name: 'Testkontakt', text: scanText, known_contact: true });
    say(r.comment);
    refresh();
  };
  const resolve = async (item: QueueItem, approve: boolean) => {
    const edited = editing[item.id];
    const r = await sarah.resolve(item.id, approve, edited);
    setEditing((e) => { const n = { ...e }; delete n[item.id]; return n; });
    say(approve
      ? (r.dispatched ? 'Gesendet.' : 'Freigegeben. Der Kanal ist noch nicht verbunden – ich habe die Antwort bereitgelegt.')
      : 'Verworfen. Ich merke mir, dass dir das nicht gefallen hat.');
    refresh();
  };
  const setLevel = async (channel: string | null, level: number) => {
    if (!status) return;
    const patch = channel
      ? { channel_levels: { ...status.policy.channel_levels, [channel]: level } }
      : { default_level: level };
    const r = await sarah.setPolicy(patch);
    say(r.comment);
    refresh();
  };

  // ------------------------------------------------------------- render
  return (
    <div className="sx-root h-full overflow-y-auto sx-scroll">
      <div className="relative z-10 max-w-[1500px] mx-auto px-5 py-5 flex flex-col gap-4">
        {/* Header */}
        <header className="flex items-center gap-3 flex-wrap">
          <div>
            <div className="sx-mono text-[11px] tracking-[0.35em] sx-dim">SYMBIOTIC ADAPTIVE RESPONSE &amp; HEURISTICS</div>
            <h1 className="text-2xl font-semibold tracking-wide">
              S.A.R.A.H. <span className="sx-dim font-normal">// Nexus</span>
            </h1>
          </div>
          <div className="ml-auto flex items-center gap-2 flex-wrap">
            <span className="sx-chip" style={{ color: offline ? 'var(--sx-red)' : undefined }}>
              <Radio size={10} className="inline mr-1" />
              {offline ? 'Verbindung getrennt' : `Link aktiv · ${mood}`}
            </span>
            <span className="sx-chip sx-mono">{clock.toLocaleTimeString('de-AT')}</span>
            <button className="sx-btn" onClick={() => setVoiceOn((v) => !v)} aria-pressed={voiceOn}>
              {voiceOn ? <Volume2 size={14} /> : <VolumeX size={14} />} Stimme {voiceOn ? 'an' : 'aus'}
            </button>
          </div>
        </header>

        {offline && (
          <div className="sx-panel sx-in text-sm">
            <span className="sx-level-crit font-semibold">Keine Verbindung zum Kern.</span>{' '}
            Starte den Server mit <code className="sx-mono">jarvis serve</code> – ich warte. Geduldig. Meistens.
          </div>
        )}

        <div className="grid gap-4 xl:grid-cols-[360px_minmax(0,1fr)_400px] lg:grid-cols-2">
          {/* LEFT — presence */}
          <section className="flex flex-col gap-4">
            <div className="sx-panel flex flex-col items-center">
              <NeuralCore mood={mood} speaking={speaking} size={300} />
              <p className="text-sm leading-relaxed min-h-[66px] w-full mt-1" aria-live="polite">
                <span className="sx-mono sx-dim text-[10px] block mb-1">SARAH &gt;</span>
                <span className={typed.length < utterance.length ? 'sx-caret' : ''}>{typed}</span>
              </p>
              <div className="flex gap-2 mt-3 flex-wrap justify-center">
                <button className="sx-btn" onClick={async () => say((await sarah.voice('idle')).text)}>
                  <Activity size={13} /> Lagebericht
                </button>
                <button className="sx-btn" onClick={() => status && say(
                  `${status.brain.nodes} Gedächtnisknoten, ${status.brain.edges} Verbindungen. ` +
                  `${pending} offene Freigaben, ${status.threats_blocked} Bedrohungen abgewehrt.`)}>
                  <Brain size={13} /> Zusammenfassung
                </button>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              {[
                { label: 'Gedächtnis', value: status?.brain.nodes ?? '–', color: 'var(--sx-cyan)' },
                { label: 'Synapsen', value: status?.brain.edges ?? '–', color: '#a78bfa' },
                { label: 'Freigaben', value: pending, color: pending ? 'var(--sx-amber)' : 'var(--sx-text)' },
                { label: 'Abgewehrt', value: status?.threats_blocked ?? '–', color: 'var(--sx-red)' },
              ].map((m) => (
                <div key={m.label} className="sx-metric">
                  <div className="sx-mono text-[10px] tracking-widest sx-dim uppercase">{m.label}</div>
                  <div className="sx-metric-value" style={{ color: m.color }}>{m.value}</div>
                </div>
              ))}
            </div>

            <div className="sx-panel">
              <div className="sx-title"><SlidersHorizontal size={12} /> Autonomie</div>
              <p className="text-xs sx-dim mb-3">
                Vertrauen wird verdient. Geld, Recht, Gesundheit und alles Verdächtige geht <em>immer</em> über dich.
              </p>
              {status && (
                <div className="flex flex-col gap-3">
                  {[{ id: null as string | null, label: 'Standard' }, ...CHANNELS].map((c) => {
                    const val = c.id === null ? status.policy.default_level
                      : status.policy.channel_levels[c.id] ?? status.policy.default_level;
                    return (
                      <div key={c.label}>
                        <div className="flex justify-between text-xs mb-1">
                          <span>{c.label}</span>
                          <span className="sx-dim">{LEVEL_NAMES[val]}</span>
                        </div>
                        <div className="sx-seg" role="group" aria-label={`Autonomie ${c.label}`}>
                          {LEVEL_NAMES.map((n, i) => (
                            <button key={n} aria-pressed={val === i} title={`${n}: ${LEVEL_HINTS[i]}`}
                              onClick={() => setLevel(c.id, i)}>{i}</button>
                          ))}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </section>

          {/* CENTER — second brain */}
          <section className="flex flex-col gap-4 min-w-0">
            <div className="sx-panel">
              <div className="sx-title"><Brain size={12} /> Zweites Gehirn</div>
              <BrainGraph data={graph} height={330} onSelect={async (id) => {
                const n = graph?.nodes.find((x) => x.id === id);
                if (n) { setQuery(n.title); setResults((await sarah.search(n.title)).results); }
              }} />
            </div>

            <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-1 2xl:grid-cols-2">
              <div className="sx-panel">
                <div className="sx-title"><Plus size={12} /> Erfassen</div>
                <div className="flex flex-col gap-2">
                  <div className="flex gap-2">
                    <input className="sx-input" placeholder="Titel – z.B. Projekt Nexus" value={cap.title}
                      onChange={(e) => setCap({ ...cap, title: e.target.value })}
                      onKeyDown={(e) => e.key === 'Enter' && doCapture()} />
                    <select className="sx-select" style={{ width: 120 }} value={cap.kind}
                      onChange={(e) => setCap({ ...cap, kind: e.target.value })}>
                      {KINDS.map((k) => <option key={k} value={k}>{KIND_DE[k]}</option>)}
                    </select>
                  </div>
                  <textarea className="sx-textarea" rows={4}
                    placeholder="Gedanke… Verknüpfe mit [[Name]] und #tags – den Rest erledige ich."
                    value={cap.body} onChange={(e) => setCap({ ...cap, body: e.target.value })} />
                  <button className="sx-btn self-end" onClick={doCapture} disabled={!cap.title.trim()}>
                    <Plus size={13} /> Speichern &amp; vernetzen
                  </button>
                </div>
              </div>

              <div className="sx-panel flex flex-col">
                <div className="sx-title"><Search size={12} /> Erinnern</div>
                <div className="flex gap-2 mb-2">
                  <input className="sx-input" placeholder="Was weißt du über…" value={query}
                    onChange={(e) => setQuery(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && doSearch()} />
                  <button className="sx-btn" onClick={doSearch} aria-label="Suchen"><Search size={13} /></button>
                </div>
                <div className="sx-scroll flex flex-col gap-2" style={{ maxHeight: 190 }}>
                  {results === null && <p className="text-xs sx-dim">Volltextsuche über alle Knoten, offline.</p>}
                  {results?.length === 0 && <p className="text-xs sx-dim">Nichts gefunden. Ungewöhnlich – oder noch nicht erzählt.</p>}
                  {results?.map((r) => (
                    <div key={r.id} className="sx-metric sx-in">
                      <div className="flex justify-between gap-2">
                        <span className="text-sm font-medium truncate">{r.title}</span>
                        <span className="sx-chip">{KIND_DE[r.kind] ?? r.kind}</span>
                      </div>
                      <p className="text-xs sx-dim mt-1 line-clamp-2">{r.snippet || r.body}</p>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            <div className="sx-panel">
              <div className="sx-title"><Activity size={12} /> Protokoll</div>
              <div className="sx-scroll sx-mono text-[11px] flex flex-col gap-1" style={{ maxHeight: 170 }}>
                {audit.length === 0 && <span className="sx-dim">Noch keine Aktivität.</span>}
                {audit.map((a) => (
                  <div key={a.id} className="flex gap-3">
                    <span className="sx-dim shrink-0">{new Date(a.ts * 1000).toLocaleTimeString('de-AT')}</span>
                    <span className="shrink-0" style={{ color: a.kind === 'quarantine' ? 'var(--sx-red)' : a.kind === 'auto_reply' ? 'var(--sx-green)' : 'var(--sx-cyan)' }}>
                      {a.kind.toUpperCase().padEnd(10, ' ')}
                    </span>
                    <span className="truncate">{a.summary}</span>
                  </div>
                ))}
              </div>
            </div>
          </section>

          {/* RIGHT — action queue + guardian */}
          <section className="flex flex-col gap-4 lg:col-span-2 xl:col-span-1">
            <div className="sx-panel">
              <div className="sx-title"><Inbox size={12} /> Freigaben {pending > 0 && <span className="sx-chip" style={{ color: 'var(--sx-amber)' }}>{pending}</span>}</div>
              <div className="sx-scroll flex flex-col gap-3" style={{ maxHeight: 420 }}>
                {queue.length === 0 && (
                  <p className="text-xs sx-dim">Keine offenen Freigaben. Ein seltener Zustand – genieß ihn.</p>
                )}
                {queue.map((q) => (
                  <div key={q.id} className="sx-metric sx-in">
                    <div className="flex items-center gap-2 text-xs mb-1">
                      <span className="sx-chip">{q.channel}</span>
                      <span className="font-medium truncate">{q.sender_name || q.sender}</span>
                      <span className="sx-dim ml-auto shrink-0">{ago(q.created_at)}</span>
                    </div>
                    <p className="text-sm mb-2">„{q.inbound}"</p>
                    <div className="text-[11px] sx-dim mb-1">{q.reason}</div>
                    {editing[q.id] !== undefined ? (
                      <textarea className="sx-textarea mb-2" rows={3} value={editing[q.id]}
                        onChange={(e) => setEditing({ ...editing, [q.id]: e.target.value })} />
                    ) : (
                      <p className="text-sm mb-2 pl-3" style={{ borderLeft: '2px solid var(--sx-cyan)' }}>{q.reply}</p>
                    )}
                    <div className="flex gap-2 justify-end">
                      <button className="sx-btn" onClick={() => setEditing({ ...editing, [q.id]: editing[q.id] ?? q.reply })}>
                        <Pencil size={12} /> Bearbeiten
                      </button>
                      <button className="sx-btn sx-btn-no" onClick={() => resolve(q, false)}><X size={12} /> Verwerfen</button>
                      <button className="sx-btn sx-btn-ok" onClick={() => resolve(q, true)}><Check size={12} /> Senden</button>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="sx-panel">
              <div className="sx-title">
                {scan && scan.level !== 'safe' ? <ShieldAlert size={12} /> : <ShieldCheck size={12} />} Guardian
              </div>
              <textarea className="sx-textarea" rows={4}
                placeholder="Verdächtige Nachricht, Mail oder Link hier einfügen…"
                value={scanText} onChange={(e) => setScanText(e.target.value)} />
              <div className="flex gap-2 justify-end mt-2">
                <button className="sx-btn" onClick={doSimulate} disabled={!scanText.trim()} title="Als eingehende WhatsApp-Nachricht durch den kompletten Ablauf schicken">
                  <Send size={12} /> Als Eingang testen
                </button>
                <button className="sx-btn" onClick={doScan} disabled={!scanText.trim()}>
                  <ShieldCheck size={12} /> Prüfen
                </button>
              </div>
              {scan && (
                <div className="mt-3 sx-in">
                  <div className="flex items-center gap-3 mb-2">
                    <span className={`sx-metric-value ${levelClass(scan.level)}`}>{scan.score}</span>
                    <div className="flex-1">
                      <div className={`sx-mono text-xs uppercase tracking-widest ${levelClass(scan.level)}`}>{scan.level}</div>
                      <div className="h-1.5 rounded-full mt-1" style={{ background: 'rgba(255,255,255,0.06)' }}>
                        <div className="h-full rounded-full transition-all" style={{
                          width: `${scan.score}%`,
                          background: 'linear-gradient(90deg, var(--sx-green), var(--sx-amber), var(--sx-red))',
                        }} />
                      </div>
                    </div>
                  </div>
                  <p className="text-sm mb-2">{scan.recommendation}</p>
                  <ul className="flex flex-col gap-1">
                    {scan.signals.map((s, i) => (
                      <li key={i} className="text-xs flex gap-2">
                        <span className="sx-mono sx-dim shrink-0">+{s.weight}</span><span>{s.detail}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
