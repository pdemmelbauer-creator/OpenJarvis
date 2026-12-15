import { useCallback, useEffect, useRef, useState } from 'react';
import { getBase, transcribeAudio } from '../lib/api';

export type VoicePhase = 'offline' | 'needs-activation' | 'listening' | 'hearing' | 'thinking' | 'speaking';

type Recognition = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  start: () => void;
  stop: () => void;
  abort: () => void;
  onresult: ((e: any) => void) | null;
  onend: (() => void) | null;
  onerror: ((e: any) => void) | null;
};

function getRecognitionCtor(): (new () => Recognition) | null {
  const w = window as any;
  return w.SpeechRecognition || w.webkitSpeechRecognition || null;
}

/**
 * Sam's ears and mouth.
 *
 * Ears: browser speech recognition when available, otherwise a voice-activity
 * detector that records each utterance and sends it to the local Whisper
 * backend (/v1/speech/transcribe). Listening pauses while Sam speaks.
 *
 * Mouth: server-side TTS (/api/sam/speak) routed through a WebAudio chain that
 * gives the voice its calm, slightly synthetic character; falls back to the
 * browser voice if no TTS backend is configured.
 */
export function useSamVoice(onUtterance: (text: string) => void) {
  const [phase, setPhase] = useState<VoicePhase>('needs-activation');
  const [interim, setInterim] = useState('');
  const [level, setLevel] = useState(0); // 0..1 output loudness, drives the core
  const ctxRef = useRef<AudioContext | null>(null);
  const recRef = useRef<Recognition | null>(null);
  const speakingRef = useRef(false);
  const activeRef = useRef(false);
  const serverTtsRef = useRef<boolean | null>(null);
  const queueRef = useRef<Promise<void>>(Promise.resolve());
  const stopSpeechRef = useRef<() => void>(() => {});
  const handlerRef = useRef(onUtterance);
  handlerRef.current = onUtterance;

  // ------------------------------------------------------------------ ears
  const startRecognition = useCallback(() => {
    const Ctor = getRecognitionCtor();
    if (!Ctor) return false;
    const rec = new Ctor();
    rec.lang = 'de-DE';
    rec.continuous = true;
    rec.interimResults = true;
    rec.onresult = (e: any) => {
      if (speakingRef.current) return;
      let partial = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) {
          const text = r[0].transcript.trim();
          setInterim('');
          if (text) handlerRef.current(text);
        } else {
          partial += r[0].transcript;
        }
      }
      if (partial) { setInterim(partial); setPhase('hearing'); }
    };
    rec.onerror = () => {};
    rec.onend = () => {
      if (activeRef.current) {
        try { rec.start(); } catch { /* already running */ }
      }
    };
    rec.start();
    recRef.current = rec;
    return true;
  }, []);

  const startVad = useCallback(async () => {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    const ctx = ctxRef.current!;
    const src = ctx.createMediaStreamSource(stream);
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 1024;
    src.connect(analyser);
    const buf = new Float32Array(analyser.fftSize);
    let recorder: MediaRecorder | null = null;
    let chunks: Blob[] = [];
    let lastVoice = 0;
    let started = 0;
    const loop = () => {
      if (!activeRef.current) return;
      analyser.getFloatTimeDomainData(buf);
      let sum = 0;
      for (const v of buf) sum += v * v;
      const rms = Math.sqrt(sum / buf.length);
      const now = performance.now();
      const voice = rms > 0.025 && !speakingRef.current;
      if (voice) lastVoice = now;
      if (voice && !recorder) {
        recorder = new MediaRecorder(stream);
        chunks = [];
        recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);
        recorder.onstop = async () => {
          const blob = new Blob(chunks, { type: recorder?.mimeType || 'audio/webm' });
          recorder = null;
          if (blob.size < 4000) { setPhase('listening'); return; }
          setPhase('thinking');
          try {
            const { text } = await transcribeAudio(blob);
            if (text?.trim()) handlerRef.current(text.trim());
            else setPhase('listening');
          } catch { setPhase('listening'); }
        };
        recorder.start();
        started = now;
        setPhase('hearing');
      }
      if (recorder && (now - lastVoice > 900 || now - started > 15000)) recorder.stop();
      requestAnimationFrame(loop);
    };
    loop();
  }, []);

  // ----------------------------------------------------------------- mouth
  const playServerVoice = useCallback(async (text: string): Promise<boolean> => {
    if (serverTtsRef.current === false) return false;
    try {
      const res = await fetch(`${getBase()}/api/sam/speak`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text }),
      });
      if (!res.ok) { serverTtsRef.current = false; return false; }
      serverTtsRef.current = true;
      const ctx = ctxRef.current!;
      const audio = await ctx.decodeAudioData(await res.arrayBuffer());
      const src = ctx.createBufferSource();
      src.buffer = audio;

      // Character chain: presence lift + light chorus + short "inner space" echo.
      const hp = ctx.createBiquadFilter(); hp.type = 'highpass'; hp.frequency.value = 110;
      const presence = ctx.createBiquadFilter(); presence.type = 'peaking'; presence.frequency.value = 3200; presence.gain.value = 3; presence.Q.value = 0.9;
      const dry = ctx.createGain(); dry.gain.value = 0.85;
      const chorus = ctx.createDelay(); chorus.delayTime.value = 0.014;
      const lfo = ctx.createOscillator(); lfo.frequency.value = 0.6;
      const lfoGain = ctx.createGain(); lfoGain.gain.value = 0.002;
      lfo.connect(lfoGain).connect(chorus.delayTime);
      const chorusGain = ctx.createGain(); chorusGain.gain.value = 0.28;
      const echo = ctx.createDelay(); echo.delayTime.value = 0.085;
      const fb = ctx.createGain(); fb.gain.value = 0.18;
      const echoGain = ctx.createGain(); echoGain.gain.value = 0.12;
      const analyser = ctx.createAnalyser(); analyser.fftSize = 512;

      src.connect(hp).connect(presence);
      presence.connect(dry).connect(analyser);
      presence.connect(chorus).connect(chorusGain).connect(analyser);
      presence.connect(echo); echo.connect(fb).connect(echo); echo.connect(echoGain).connect(analyser);
      analyser.connect(ctx.destination);
      lfo.start();

      const data = new Uint8Array(analyser.frequencyBinCount);
      let raf = 0;
      const meter = () => {
        analyser.getByteTimeDomainData(data);
        let peak = 0;
        for (const v of data) peak = Math.max(peak, Math.abs(v - 128));
        setLevel(peak / 128);
        raf = requestAnimationFrame(meter);
      };
      meter();
      await new Promise<void>((resolve) => {
        src.onended = () => resolve();
        stopSpeechRef.current = () => { try { src.stop(); } catch { /* ended */ } resolve(); };
        src.start();
      });
      cancelAnimationFrame(raf);
      lfo.stop();
      setLevel(0);
      return true;
    } catch {
      return false;
    }
  }, []);

  const playBrowserVoice = useCallback((text: string) => new Promise<void>((resolve) => {
    const synth = window.speechSynthesis;
    if (!synth) { resolve(); return; }
    const u = new SpeechSynthesisUtterance(text);
    const voices = synth.getVoices();
    const v = voices.find((x) => x.lang.startsWith('de') && /neural|natural|online/i.test(x.name))
      || voices.find((x) => x.lang.startsWith('de'));
    if (v) u.voice = v;
    u.lang = v?.lang || 'de-DE';
    u.rate = 0.96;
    u.pitch = 0.95;
    let t = 0;
    const pulse = setInterval(() => { t += 1; setLevel(0.35 + Math.abs(Math.sin(t * 0.9)) * 0.45); }, 60);
    const done = () => { clearInterval(pulse); setLevel(0); resolve(); };
    u.onend = done;
    u.onerror = done;
    stopSpeechRef.current = () => { synth.cancel(); done(); };
    synth.speak(u);
  }), []);

  const say = useCallback((text: string) => {
    if (!text) return queueRef.current;
    queueRef.current = queueRef.current.then(async () => {
      speakingRef.current = true;
      setPhase('speaking');
      const ok = await playServerVoice(text);
      if (!ok) await playBrowserVoice(text);
      // small tail so the mic doesn't catch the end of Sam's own voice
      await new Promise((r) => setTimeout(r, 350));
      speakingRef.current = false;
      setPhase(activeRef.current ? 'listening' : 'needs-activation');
    });
    return queueRef.current;
  }, [playServerVoice, playBrowserVoice]);

  const silence = useCallback(() => {
    queueRef.current = Promise.resolve();
    stopSpeechRef.current();
  }, []);

  const setThinking = useCallback(() => setPhase('thinking'), []);

  // ------------------------------------------------------------ activation
  const activate = useCallback(async () => {
    if (activeRef.current) return true;
    try {
      ctxRef.current = ctxRef.current || new AudioContext();
      await ctxRef.current.resume();
      if (ctxRef.current.state !== 'running') throw new Error('audio blocked');
      activeRef.current = true;
      if (!startRecognition()) await startVad();
      setPhase('listening');
      return true;
    } catch {
      activeRef.current = false;
      setPhase('needs-activation');
      return false;
    }
  }, [startRecognition, startVad]);

  useEffect(() => {
    // Try to start fully automatically (works in the desktop app and when the
    // browser already trusts this site). Otherwise the first touch anywhere does it.
    activate();
    const onGesture = () => { activate(); };
    window.addEventListener('pointerdown', onGesture);
    window.addEventListener('keydown', onGesture);
    return () => {
      window.removeEventListener('pointerdown', onGesture);
      window.removeEventListener('keydown', onGesture);
      activeRef.current = false;
      recRef.current?.abort();
    };
  }, [activate]);

  return { phase, interim, level, say, silence, setThinking, active: phase !== 'needs-activation' };
}
