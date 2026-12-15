import { useEffect, useRef } from 'react';
import type { Mood } from '../../lib/sam-api';

const MOOD_COLORS: Record<Mood, [number, number, number]> = {
  calm: [56, 230, 255],
  attentive: [255, 196, 64],
  alert: [255, 72, 96],
};

/**
 * The visual "presence" of Sam: a living particle sphere with orbiting
 * rings. Speed and colour follow her mood; `speaking` makes it pulse.
 */
export function NeuralCore({ mood, speaking, level = 0, listening = false, size = 320 }: { mood: Mood; speaking: boolean; level?: number; listening?: boolean; size?: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const state = useRef({ mood, speaking, level, listening });
  state.current = { mood, speaking, level, listening };

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = size * dpr;
    canvas.height = size * dpr;
    ctx.scale(dpr, dpr);

    const N = 420;
    const pts = Array.from({ length: N }, (_, i) => {
      const phi = Math.acos(1 - (2 * (i + 0.5)) / N);
      const theta = Math.PI * (1 + Math.sqrt(5)) * i;
      return { phi, theta, jitter: Math.random() * Math.PI * 2 };
    });
    let raf = 0;
    let t = 0;
    let color = [...MOOD_COLORS[state.current.mood]];
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    const draw = () => {
      const { mood: m, speaking: s, level: lv, listening: li } = state.current;
      const target = MOOD_COLORS[m];
      color = color.map((c, i) => c + (target[i] - c) * 0.05);
      const [r, g, b] = color.map(Math.round);
      const speed = m === 'alert' ? 2.2 : m === 'attentive' ? 1.4 : 1;
      t += (reduce ? 0.002 : 0.006) * speed;

      const cx = size / 2;
      const cy = size / 2;
      const pulse = s ? 1 + lv * 0.16 + Math.sin(t * 9) * 0.015 : 1 + Math.sin(t * (li ? 4 : 2)) * (li ? 0.03 : 0.015);
      const R = size * 0.3 * pulse;
      ctx.clearRect(0, 0, size, size);

      // glow
      const grad = ctx.createRadialGradient(cx, cy, 0, cx, cy, R * 1.6);
      grad.addColorStop(0, `rgba(${r},${g},${b},0.35)`);
      grad.addColorStop(0.5, `rgba(${r},${g},${b},0.08)`);
      grad.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, size, size);

      // orbit rings
      for (let k = 0; k < 3; k++) {
        ctx.beginPath();
        ctx.strokeStyle = `rgba(${r},${g},${b},${0.18 - k * 0.04})`;
        ctx.lineWidth = 1;
        ctx.ellipse(cx, cy, R * (1.25 + k * 0.18), R * (0.32 + k * 0.08), t * (k % 2 ? -0.6 : 0.4) + k, 0, Math.PI * 2);
        ctx.stroke();
      }

      // particle sphere
      const rotY = t * 0.8;
      const rotX = Math.sin(t * 0.3) * 0.4;
      for (const p of pts) {
        const wobble = 1 + Math.sin(t * 3 + p.jitter) * (s ? 0.08 : 0.025);
        let x = Math.sin(p.phi) * Math.cos(p.theta + rotY) * wobble;
        let y = Math.cos(p.phi) * wobble;
        let z = Math.sin(p.phi) * Math.sin(p.theta + rotY) * wobble;
        const y2 = y * Math.cos(rotX) - z * Math.sin(rotX);
        z = y * Math.sin(rotX) + z * Math.cos(rotX);
        y = y2;
        const depth = (z + 1.4) / 2.4;
        x = cx + x * R;
        const py = cy + y * R;
        ctx.fillStyle = `rgba(${r},${g},${b},${0.15 + depth * 0.75})`;
        ctx.beginPath();
        ctx.arc(x, py, 0.6 + depth * 1.5, 0, Math.PI * 2);
        ctx.fill();
      }

      // core
      ctx.beginPath();
      ctx.fillStyle = `rgba(${r},${g},${b},0.9)`;
      ctx.shadowColor = `rgb(${r},${g},${b})`;
      ctx.shadowBlur = 24;
      ctx.arc(cx, cy, 5 * pulse, 0, Math.PI * 2);
      ctx.fill();
      ctx.shadowBlur = 0;

      raf = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(raf);
  }, [size]);

  return <canvas ref={ref} style={{ width: size, height: size }} aria-label={`Sam core, mood ${mood}`} role="img" />;
}
