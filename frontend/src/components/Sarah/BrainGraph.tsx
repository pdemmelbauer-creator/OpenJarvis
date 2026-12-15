import { useEffect, useRef, useState } from 'react';
import type { GraphData } from '../../lib/sarah-api';

const KIND_COLORS: Record<string, string> = {
  note: '#38e6ff',
  person: '#ffc440',
  project: '#a78bfa',
  idea: '#34d399',
  fact: '#94a3b8',
  task: '#fb7185',
  place: '#60a5fa',
};

interface SimNode { id: string; title: string; kind: string; r: number; x: number; y: number; vx: number; vy: number }

/** Lightweight force-directed view of the second brain (no extra deps). */
export function BrainGraph({ data, height = 300, onSelect }: { data: GraphData | null; height?: number; onSelect?: (id: string) => void }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const nodesRef = useRef<SimNode[]>([]);
  const [hover, setHover] = useState<SimNode | null>(null);

  useEffect(() => {
    const canvas = ref.current;
    const box = wrap.current;
    if (!canvas || !box || !data) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const W = box.clientWidth;
    const H = height;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = W * dpr;
    canvas.height = H * dpr;
    canvas.style.width = `${W}px`;
    canvas.style.height = `${H}px`;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const prev = new Map(nodesRef.current.map((n) => [n.id, n]));
    const nodes: SimNode[] = data.nodes.map((n) => {
      const p = prev.get(n.id);
      return {
        id: n.id,
        title: n.title,
        kind: n.kind,
        r: 3 + Math.min(9, n.degree * 1.2 + n.importance * 4),
        x: p?.x ?? W / 2 + (Math.random() - 0.5) * W * 0.6,
        y: p?.y ?? H / 2 + (Math.random() - 0.5) * H * 0.6,
        vx: 0,
        vy: 0,
      };
    });
    nodesRef.current = nodes;
    const idx = new Map(nodes.map((n, i) => [n.id, i]));
    const edges = data.edges
      .map((e) => [idx.get(e.source), idx.get(e.target), e.relation] as const)
      .filter(([a, b]) => a !== undefined && b !== undefined) as [number, number, string][];

    let raf = 0;
    let alpha = 1;
    const tick = () => {
      if (alpha > 0.02) {
        for (let i = 0; i < nodes.length; i++) {
          for (let j = i + 1; j < nodes.length; j++) {
            const a = nodes[i], b = nodes[j];
            const dx = b.x - a.x, dy = b.y - a.y;
            const d2 = Math.max(dx * dx + dy * dy, 30);
            const f = (900 / d2) * alpha;
            a.vx -= dx * f * 0.01; a.vy -= dy * f * 0.01;
            b.vx += dx * f * 0.01; b.vy += dy * f * 0.01;
          }
        }
        for (const [ai, bi] of edges) {
          const a = nodes[ai], b = nodes[bi];
          const dx = b.x - a.x, dy = b.y - a.y;
          const d = Math.sqrt(dx * dx + dy * dy) || 1;
          const f = ((d - 70) / d) * 0.02 * alpha;
          a.vx += dx * f; a.vy += dy * f; b.vx -= dx * f; b.vy -= dy * f;
        }
        for (const n of nodes) {
          n.vx += (W / 2 - n.x) * 0.002 * alpha;
          n.vy += (H / 2 - n.y) * 0.002 * alpha;
          n.vx *= 0.82; n.vy *= 0.82;
          n.x = Math.max(n.r, Math.min(W - n.r, n.x + n.vx));
          n.y = Math.max(n.r, Math.min(H - n.r, n.y + n.vy));
        }
        alpha *= 0.985;
      }
      ctx.clearRect(0, 0, W, H);
      for (const [ai, bi, rel] of edges) {
        const a = nodes[ai], b = nodes[bi];
        ctx.strokeStyle = rel === 'mentions' ? 'rgba(56,230,255,0.35)' : 'rgba(148,163,184,0.15)';
        ctx.lineWidth = rel === 'mentions' ? 1.1 : 0.7;
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
      }
      for (const n of nodes) {
        const c = KIND_COLORS[n.kind] || '#38e6ff';
        ctx.fillStyle = c;
        ctx.shadowColor = c; ctx.shadowBlur = 10;
        ctx.beginPath(); ctx.arc(n.x, n.y, n.r, 0, Math.PI * 2); ctx.fill();
        ctx.shadowBlur = 0;
        if (n.r > 6 || nodes.length < 25) {
          ctx.fillStyle = 'rgba(226,232,240,0.75)';
          ctx.font = '10px ui-monospace, monospace';
          ctx.fillText(n.title.slice(0, 22), n.x + n.r + 3, n.y + 3);
        }
      }
      raf = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(raf);
  }, [data, height]);

  const pick = (e: React.MouseEvent) => {
    const rect = ref.current!.getBoundingClientRect();
    const x = e.clientX - rect.left, y = e.clientY - rect.top;
    return nodesRef.current.find((n) => (n.x - x) ** 2 + (n.y - y) ** 2 < (n.r + 4) ** 2) || null;
  };

  return (
    <div ref={wrap} className="relative w-full" style={{ height }}>
      <canvas
        ref={ref}
        onMouseMove={(e) => setHover(pick(e))}
        onClick={(e) => { const n = pick(e); if (n && onSelect) onSelect(n.id); }}
        style={{ cursor: hover ? 'pointer' : 'default' }}
      />
      {hover && (
        <div className="sx-chip absolute pointer-events-none" style={{ left: hover.x + 12, top: hover.y - 10 }}>
          {hover.kind} · {hover.title}
        </div>
      )}
      {data && data.nodes.length === 0 && (
        <div className="absolute inset-0 flex items-center justify-center sx-dim text-sm">
          Noch leer. Erfasse den ersten Gedanken – ich vernetze ihn.
        </div>
      )}
      <div className="absolute bottom-1 right-2 flex gap-2 flex-wrap justify-end">
        {Object.entries(KIND_COLORS).map(([k, c]) => (
          <span key={k} className="text-[10px] sx-dim flex items-center gap-1">
            <span style={{ width: 6, height: 6, borderRadius: 9, background: c, display: 'inline-block' }} />
            {k}
          </span>
        ))}
      </div>
    </div>
  );
}
