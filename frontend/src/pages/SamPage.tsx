import { useCallback, useEffect, useRef, useState } from 'react';
import { Brain, Inbox, ShieldAlert, Activity, SlidersHorizontal, Mic, Volume2, Loader2, MessageCircle } from 'lucide-react';
import { NeuralCore } from '../components/Sam/NeuralCore';
import { BrainGraph } from '../components/Sam/BrainGraph';
import { PairingCode } from '../components/Sam/PairingCode';
import '../components/Sam/sam.css';
import { useSamVoice, type VoicePhase } from '../hooks/useSamVoice';
import {
  sam, type AuditEntry, type GraphData, type Mood, type QueueItem, type SamStatus,
} from '../lib/sam-api';

const LEVEL_NAMES = ['Beobachten', 'Melden', 'Entwurf', 'Assistenz', 'Autonom'];
const CHANNELS: [string, string][] = [['whatsapp', 'WhatsApp'], ['email', 'E-Mail'], ['sms', 'SMS'], ['telegram', 'Telegram']];
const CHANNEL_DE: Record<string, string> = { whatsapp: 'WhatsApp', email: 'E-Mail', sms: 'SMS', telegram: 'Telegram' };
const WAKE = /^\s*(hey |hallo |ok(ay)? )?(sam|samm|sem|säm|sämm)\b/i;
const CONVERSATION_WINDOW_MS = 9000;
const HINTS = [
  '„Sam, Lagebericht.“',
  '„Sam, lies vor.“  →  „Senden“ · „Verwerfen“ · „Antworte stattdessen: …“',
  '„Sam, merk dir, dass …“',
  '„Sam, was weißt du über …?“',
  '„Sam, Autonomie für WhatsApp auf drei.“',
  '„Sam, prüfe: …“',
  '„Sam, speichere den Kontakt als …“',
  '„Sam, stopp.“',
];
const PHASE_DE: Record<VoicePhase, string> = {
  offline: 'Offline',
  'needs-activation': 'Verbindung herstellen',
  listening: 'Hört zu',
  hearing: 'Hört dich',
  thinking: 'Denkt',
  speaking: 'Spricht',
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
    }, 22);
    return () => clearInterval(id);
  }, [text]);
  return out;
}

function levelClass(level?: string) {
  return level === 'critical' ? 'sx-level-crit' : level === 'danger' ? 'sx-level-danger'
    : level === 'caution' ? 'sx-level-caution' : 'sx-level-safe';
}

function who(i: QueueItem) { return i.sender_name || i.sender; }

/** Sam's presence. No buttons, no inputs: everything happens by voice and on its own. */
export function SamPage() {
  const [status, setStatus] = useState<SamStatus | null>(null);
  const [offline, setOffline] = useState(false);
  const [graph, setGraph] = useState<GraphData | null>(null);
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [threats, setThreats] = useState<QueueItem[]>([]);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [utterance, setUtterance] = useState('');
  const [heard, setHeard] = useState<{ text: string; ignored: boolean } | null>(null);
  const [focusId, setFocusId] = useState('');
  const [hint, setHint] = useState(0);
  const [clock, setClock] = useState(new Date());
  const typed = useTypewriter(utterance);
  const focusRef = useRef('');
  focusRef.current = focusId;
  const windowUntil = useRef(0);
  const sinceRef = useRef<number | null>(null);
  const greeted = useRef(false);

  const refresh = useCallback(async () => {
    try {
      const [st, g, q, all, a] = await Promise.all([
        sam.status(), sam.graph(), sam.queue('pending'), sam.queue('quarantined'), sam.audit(),
      ]);
      setStatus(st); setGraph(g); setQueue(q.items); setThreats(all.items.slice(0, 4)); setAudit(a.entries);
      setOffline(false);
      return st;
    } catch {
      setOffline(true);
      return null;
    }
  }, []);

  // ------------------------------------------------------------- voice loop
  const sayRef = useRef<(t: string) => Promise<void>>(async () => {});
  const speakOut = useCallback(async (text: string, expectsReply = false) => {
    if (!text) return;
    setUtterance(text);
    await sayRef.current(text);
    windowUntil.current = Date.now() + (expectsReply ? CONVERSATION_WINDOW_MS * 1.5 : CONVERSATION_WINDOW_MS);
  }, []);

  const onUtterance = useCallback(async (raw: string) => {
    const addressed = WAKE.test(raw) || Date.now() < windowUntil.current;
    setHeard({ text: raw, ignored: !addressed });
    if (!addressed) return;
    voice.setThinking();
    try {
      const res = await sam.command(raw, focusRef.current);
      if (res.action === 'stop') { voice.silence(); setUtterance(''); windowUntil.current = 0; return; }
      setFocusId(res.focus_id || '');
      await speakOut(res.speech, res.expects_reply);
      refresh();
    } catch {
      await speakOut('Ich erreiche meinen Kern gerade nicht.');
    }
  }, [refresh, speakOut]); // eslint-disable-line react-hooks/exhaustive-deps

  const voice = useSamVoice(onUtterance);
  sayRef.current = voice.say;

  // Dev/test hook: lets automated tests "speak" to Sam without a microphone.
  useEffect(() => {
    if (!import.meta.env.DEV) return;
    (window as unknown as { __samHear?: (t: string) => void }).__samHear = onUtterance;
  }, [onUtterance]);

  // Greeting once the audio link is up.
  useEffect(() => {
    if (!voice.active || greeted.current || !status) return;
    greeted.current = true;
    const pending = status.queue.pending ?? 0;
    speakOut(
      status.greeting + (pending ? ` Du hast ${pending} offene ${pending === 1 ? 'Freigabe' : 'Freigaben'}. Soll ich vorlesen?` : ''),
      pending > 0,
    );
  }, [voice.active, status, speakOut]);

  // WhatsApp pairing: Sam says once what to do, the QR code appears on screen.
  const pairingAnnounced = useRef(false);
  const wa = status?.whatsapp;
  useEffect(() => {
    if (!voice.active || !wa?.qr || pairingAnnounced.current) return;
    pairingAnnounced.current = true;
    speakOut('WhatsApp ist noch nicht gekoppelt. Öffne WhatsApp am Handy, Einstellungen, Verknüpfte Geräte, Gerät hinzufügen, und scanne den Code auf dem Bildschirm.');
  }, [voice.active, wa?.qr, speakOut]);
  const waWasConnected = useRef<boolean | null>(null);
  useEffect(() => {
    if (!wa || wa.mode === 'off') return;
    const now = !!wa.connected;
    if (waWasConnected.current !== null && now !== waWasConnected.current && voice.active) {
      speakOut(now ? 'WhatsApp ist verbunden. Ich höre jetzt mit.' : 'Achtung, die Verbindung zu WhatsApp ist abgerissen. Ich versuche es weiter.');
    }
    waWasConnected.current = now;
  }, [wa?.connected, wa?.mode, voice.active, speakOut]); // eslint-disable-line react-hooks/exhaustive-deps

  // Autonomous announcements: Sam speaks up on its own when something happens.
  useEffect(() => {
    let stop = false;
    const tick = async () => {
      try {
        if (sinceRef.current === null) {
          sinceRef.current = (await sam.events(Date.now() / 1000 + 1e9)).now;
          return;
        }
        const ev = await sam.events(sinceRef.current);
        sinceRef.current = ev.now;
        if (!ev.items.length) return;
        refresh();
        if (!voice.active) return;
        for (const it of ev.items) {
          const ch = CHANNEL_DE[it.channel] ?? it.channel;
          if (it.status === 'quarantined') {
            await speakOut(`Warnung. ${who(it)} hat dir über ${ch} geschrieben, mit klaren Betrugsmerkmalen. Ich habe die Nachricht in Quarantäne gestellt. ${it.threat?.recommendation ?? ''}`);
          } else if (it.status === 'pending') {
            await speakOut(`Neue Nachricht von ${who(it)} über ${ch}. Soll ich vorlesen?`, true);
          } else if (it.status === 'sent') {
            await speakOut(`Ich habe ${who(it)} auf ${ch} geantwortet.`);
          } else if (it.status === 'notified') {
            setFocusId(it.id);
            await speakOut(`${who(it)} schreibt über ${ch}: ${it.inbound.slice(0, 180)}${it.sender_name ? '' : ' Unbekannte Nummer. Wenn du die Person kennst, sag: Speichere den Kontakt als, und den Namen.'}`, true);
          }
        }
      } catch { /* offline handled by refresh */ }
    };
    const id = setInterval(() => { if (!stop) tick(); }, 5000);
    tick();
    return () => { stop = true; clearInterval(id); };
  }, [voice.active, refresh, speakOut]);

  useEffect(() => {
    refresh();
    const poll = setInterval(refresh, 8000);
    const c = setInterval(() => setClock(new Date()), 1000);
    const h = setInterval(() => setHint((x) => (x + 1) % HINTS.length), 6000);
    return () => { clearInterval(poll); clearInterval(c); clearInterval(h); };
  }, [refresh]);

  const mood: Mood = offline ? 'alert' : status?.mood ?? 'calm';
  const pending = status?.queue.pending ?? 0;
  const focused = queue.find((q) => q.id === focusId) ?? null;
  const phase: VoicePhase = offline ? 'offline' : voice.phase;
  const PhaseIcon = phase === 'speaking' ? Volume2 : phase === 'thinking' ? Loader2 : Mic;

  return (
    <div className="sx-root h-full overflow-hidden" style={{ cursor: voice.active ? 'none' : 'default' }}>
      <div className="relative z-10 h-full grid grid-rows-[auto_1fr_auto] gap-4 px-6 py-5 max-w-[1700px] mx-auto">
        {/* Top bar — read-only */}
        <header className="flex items-center gap-3">
          <h1 className="text-2xl font-semibold tracking-[0.3em]">SAM</h1>
          <span className="sx-mono text-[11px] tracking-[0.3em] sx-dim">PERSÖNLICHE SYMBIOTISCHE INTELLIGENZ</span>
          <div className="ml-auto flex items-center gap-2">
            <span className="sx-chip" style={{ color: phase === 'offline' ? 'var(--sx-red)' : phase === 'speaking' ? 'var(--sx-amber)' : undefined }}>
              <PhaseIcon size={10} className={`inline mr-1 ${phase === 'thinking' ? 'animate-spin' : ''}`} />
              {PHASE_DE[phase]}
            </span>
            <span className="sx-chip sx-mono">{clock.toLocaleTimeString('de-AT')}</span>
          </div>
        </header>

        <main className="grid gap-4 min-h-0 xl:grid-cols-[320px_minmax(0,1fr)_380px] lg:grid-cols-[minmax(0,1fr)_340px]">
          {/* LEFT — vitals */}
          <aside className="hidden xl:flex flex-col gap-4 min-h-0">
            <div className="grid grid-cols-2 gap-3">
              {[
                { label: 'Erinnerungen', value: status?.brain.nodes ?? '–', color: 'var(--sx-cyan)' },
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
              {status && [['__default', 'Standard'] as [string, string], ...CHANNELS].map(([id, label]) => {
                const val = id === '__default' ? status.policy.default_level
                  : status.policy.channel_levels[id] ?? status.policy.default_level;
                return (
                  <div key={id} className="mb-2.5">
                    <div className="flex justify-between text-xs mb-1"><span>{label}</span><span className="sx-dim">{LEVEL_NAMES[val]}</span></div>
                    <div className="flex gap-1">
                      {[0, 1, 2, 3, 4].map((i) => (
                        <div key={i} className="h-1.5 flex-1 rounded-full transition-colors"
                          style={{ background: i <= val ? 'var(--sx-cyan)' : 'rgba(56,230,255,0.12)', boxShadow: i === val ? '0 0 8px var(--sx-cyan)' : undefined }} />
                      ))}
                    </div>
                  </div>
                );
              })}
              <p className="text-[11px] sx-dim mt-2">Geld, Recht, Gesundheit und Verdächtiges gehen immer über dich.</p>
            </div>
            <div className="sx-panel flex-1 min-h-0 flex flex-col">
              <div className="sx-title"><ShieldAlert size={12} /> Guardian</div>
              <div className="sx-scroll flex flex-col gap-2 min-h-0">
                {threats.length === 0 && <p className="text-xs sx-dim">Keine Bedrohungen. Ich bleibe wachsam.</p>}
                {threats.map((t) => (
                  <div key={t.id} className="sx-metric sx-in">
                    <div className="flex justify-between text-xs">
                      <span className="truncate">{who(t)} · {CHANNEL_DE[t.channel] ?? t.channel}</span>
                      <span className={`sx-mono ${levelClass(t.threat?.level)}`}>{t.threat?.score}</span>
                    </div>
                    <p className="text-[11px] sx-dim mt-1 line-clamp-2">{t.inbound}</p>
                  </div>
                ))}
              </div>
            </div>
          </aside>

          {/* CENTER — presence */}
          <section className="flex flex-col items-center justify-center min-h-0 relative">
            <NeuralCore mood={mood} speaking={phase === 'speaking'} level={voice.level}
              listening={phase === 'listening' || phase === 'hearing'} size={420} />
            <div className="w-full max-w-[720px] text-center mt-2 min-h-[96px]" aria-live="polite">
              <p className="text-lg leading-relaxed">
                <span className={typed.length < utterance.length ? 'sx-caret' : ''}>{typed}</span>
              </p>
              {(voice.interim || heard) && (
                <p className={`text-sm mt-3 ${heard?.ignored && !voice.interim ? 'sx-dim opacity-50' : ''}`}>
                  <span className="sx-mono sx-dim text-[10px] mr-2">DU</span>
                  {voice.interim || heard?.text}
                </p>
              )}
            </div>
            {!voice.active && !offline && (
              <div className="absolute inset-0 flex items-end justify-center pb-6 pointer-events-none">
                <p className="sx-chip sx-in" style={{ fontSize: 11 }}>
                  Einmal irgendwo antippen – der Browser verlangt das, bevor ich hören und sprechen darf
                </p>
              </div>
            )}
            {offline && (
              <p className="text-sm sx-level-crit mt-2">Kein Kontakt zum Kern. Starte den Server mit <span className="sx-mono">jarvis serve</span>.</p>
            )}
          </section>

          {/* RIGHT — what Sam is working on */}
          <aside className="flex flex-col gap-4 min-h-0 overflow-y-auto sx-scroll pr-1">
            {wa && wa.mode !== 'off' && (
              <div className="sx-panel">
                <div className="sx-title"><MessageCircle size={12} /> WhatsApp</div>
                <div className="flex items-center gap-2 text-xs">
                  <span className="inline-block rounded-full" style={{ width: 8, height: 8, background: wa.connected ? 'var(--sx-green)' : 'var(--sx-amber)', boxShadow: wa.connected ? '0 0 8px var(--sx-green)' : undefined }} />
                  <span>{wa.connected ? 'Verbunden' : wa.qr ? 'Kopplung nötig' : 'Verbinde …'}</span>
                  <span className="sx-dim ml-auto">{wa.mode === 'linked' ? 'eigene Nummer' : 'Business-API'}</span>
                </div>
                {wa.detail && <p className="text-[11px] sx-level-caution mt-2">{wa.detail}</p>}
                {wa.qr && (
                  <div className="flex flex-col items-center mt-3 gap-2">
                    <PairingCode data={wa.qr} size={170} />
                    <p className="text-[11px] sx-dim text-center">WhatsApp → Einstellungen → Verknüpfte Geräte → Gerät hinzufügen</p>
                  </div>
                )}
              </div>
            )}
            <div className="sx-panel">
              <div className="sx-title"><Inbox size={12} /> Im Fokus</div>
              {focused ? (
                <div className="sx-in">
                  <div className="flex items-center gap-2 text-xs mb-2">
                    <span className="sx-chip">{CHANNEL_DE[focused.channel] ?? focused.channel}</span>
                    <span className="font-medium">{who(focused)}</span>
                  </div>
                  <p className="text-sm mb-2">„{focused.inbound}"</p>
                  <p className="text-sm pl-3" style={{ borderLeft: '2px solid var(--sx-cyan)' }}>{focused.reply}</p>
                  <p className="text-[11px] sx-dim mt-2">Sag „Senden“, „Verwerfen“ oder „Antworte stattdessen: …“</p>
                </div>
              ) : (
                <p className="text-xs sx-dim">{pending ? `${pending} offen – sag „Sam, lies vor“.` : 'Nichts offen. Ein seltener Zustand.'}</p>
              )}
            </div>
            <div className="sx-panel flex-1 min-h-[140px] flex flex-col">
              <div className="sx-title"><Inbox size={12} /> Warteschlange</div>
              <div className="sx-scroll flex flex-col gap-2 min-h-0">
                {queue.map((q) => (
                  <div key={q.id} className="sx-metric" style={{ borderColor: q.id === focusId ? 'var(--sx-cyan)' : undefined }}>
                    <div className="flex justify-between text-xs"><span className="font-medium truncate">{who(q)}</span><span className="sx-dim">{CHANNEL_DE[q.channel] ?? q.channel}</span></div>
                    <p className="text-[11px] sx-dim mt-1 line-clamp-1">{q.inbound}</p>
                  </div>
                ))}
                {queue.length === 0 && <p className="text-xs sx-dim">Leer.</p>}
              </div>
            </div>
            <div className="sx-panel shrink-0">
              <div className="sx-title"><Activity size={12} /> Protokoll</div>
              <div className="sx-mono text-[10.5px] flex flex-col gap-1">
                {audit.slice(0, 6).map((a) => (
                  <div key={a.id} className="flex gap-2">
                    <span className="sx-dim shrink-0">{new Date(a.ts * 1000).toLocaleTimeString('de-AT', { hour: '2-digit', minute: '2-digit' })}</span>
                    <span className="truncate" style={{ color: a.kind === 'quarantine' ? 'var(--sx-red)' : a.kind === 'auto_reply' ? 'var(--sx-green)' : undefined }}>{a.summary}</span>
                  </div>
                ))}
              </div>
            </div>
          </aside>
        </main>

        {/* Bottom — second brain + voice hints */}
        <footer className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_auto] items-end">
          <div className="sx-panel py-3">
            <div className="sx-title mb-1"><Brain size={12} /> Zweites Gehirn</div>
            <BrainGraph data={graph} height={150} />
          </div>
          <div className="sx-mono text-[11px] sx-dim text-right pb-2 w-[340px]">
            <div className="tracking-widest text-[10px] mb-1" style={{ color: 'var(--sx-cyan)' }}>SPRICH MIT MIR</div>
            <div key={hint} className="sx-in">{HINTS[hint]}</div>
          </div>
        </footer>
      </div>
    </div>
  );
}
