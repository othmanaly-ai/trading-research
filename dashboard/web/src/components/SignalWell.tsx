import { useEffect, useRef } from "react";

// Signal Well: a particle funnel driven by the local UT Bot readings. Display only.
//   depth / density = pressure: how close the last closed candle is to the trailing stop (1.00 = touching: the next
//   candle can flip the signal); spin = market speed (ATR as % of price); hole glow = which side of the stop.
//   Tag lines: close -> the amber price dot (its depth is the pressure), stop -> the hole (the stop is the centre),
//   ATR -> the rim (the width the price can swing in one candle).
export interface Well { candle: string; close: number; stop: number; side: "ABOVE STOP" | "BELOW STOP"; pressure: number;
  atr: number; atr_pct: number; signals_6h: number; per_hour: number;
  last_signal: { t: string; signal: "BUY" | "SELL"; close: number; stop: number } | null }

const BUY = [45, 212, 191], SELL = [248, 113, 113], VIOLET = [168, 140, 255], PINK = [255, 96, 180], WHITE = [228, 232, 246], GREY = [125, 138, 165];
const mix = (a: number[], b: number[], k: number) => a.map((v, i) => Math.round(v + (b[i] - v) * k));
const BANDS = 10;
export const spinOf = (w: Well) => 70 + Math.min(1, w.atr_pct / 0.5) * 330;          // degrees per second shown and used

export default function SignalWell({ well, stale, burst }: { well: Well; stale: boolean; burst: string | null }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const live = useRef({ well, stale, burstAt: 0 });
  live.current.well = well; live.current.stale = stale;
  useEffect(() => { if (burst) live.current.burstAt = performance.now(); }, [burst]);

  useEffect(() => {
    const cv = ref.current!, g = cv.getContext("2d")!;
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let W = 0, H = 0, raf = 0, visible = true, last = performance.now(), frames = 0, ready = false;
    let tags: { x: number; y: number }[] = [];
    const readTags = () => {                                                // left-middle of each HTML tag, in canvas space
      const c = cv.getBoundingClientRect();
      tags = [...(cv.parentElement?.querySelectorAll(".td-well-tags li") ?? [])].map((el) => {
        const r = el.getBoundingClientRect(); return { x: r.left - c.left, y: r.top - c.top + r.height / 2 }; });
    };
    const size = () => { const r = cv.getBoundingClientRect(), d = Math.min(devicePixelRatio || 1, 2);
      if (Math.round(r.width) === Math.round(W) && Math.round(r.height) === Math.round(H)) return;   // resizing the canvas clears it
      W = r.width; H = r.height; cv.width = W * d; cv.height = H * d; g.setTransform(d, 0, 0, d, 0, 0);
      readTags(); if (ready) expose(); };
    const MAX = 6500;
    const P = Array.from({ length: MAX }, () => ({ th: Math.random() * Math.PI * 2, h: Math.random() ** 0.8, v: 0.55 + Math.random() * 0.9,
      j: (Math.random() - 0.5) * 0.5 * Math.random() }));   // spread through the volume, not one surface
    size();
    const ro = new ResizeObserver(size); ro.observe(cv);
    const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; }); io.observe(cv);

    const step = (now: number) => {
      const dt = Math.max(0, Math.min(0.05, (now - last) / 1000)); last = now;
      if (++frames % 30 === 0) readTags();
      const { well: w, stale: st, burstAt } = live.current;
      const boost = Math.max(0, 1 - (now - burstAt) / 3000);               // a new signal stirs the well for 3 s
      const p = st ? 0.15 : w.pressure, n = Math.round(Math.min(MAX, 3600 + 2900 * Math.min(1, p + boost * 0.4)));
      const spin = (st ? 25 : spinOf(w)) * (1 + boost * 1.5) * Math.PI / 180;
      const side = st ? GREY : w.side === "ABOVE STOP" ? BUY : SELL;
      const cx = W * 0.5, top = H * 0.24, bot = H * (0.76 + 0.06 * p), rTop = Math.min(W * 0.4, H * 0.9), rBot = Math.max(7, W * 0.022), tilt = 0.26;
      const R = (h: number) => rBot + (rTop - rBot) * (1 - h) ** 2.4;     // a trumpet: wide mouth, steep throat
      const Y = (h: number) => top + (bot - top) * h ** 0.85;
      const at = (h: number, th: number, j = 0) => { const r = R(h) * (1 + j); return [cx + r * Math.cos(th), Y(h) + r * Math.sin(th) * tilt]; };

      g.globalCompositeOperation = "source-over";
      g.fillStyle = "rgba(5,7,14,0.86)"; g.fillRect(0, 0, W, H);           // short persistence: dashes, not long trails

      g.globalCompositeOperation = "lighter";
      const paths = Array.from({ length: BANDS * 2 }, () => new Path2D());   // [band][back, front]
      for (let i = 0; i < n; i++) {
        const q = P[i], r = R(q.h);
        const om = spin * q.v * (0.45 + 1.3 * rTop / (r + rTop * 0.18));   // faster near the throat
        q.th += om * dt;
        q.h += dt * q.v * (0.035 + 0.16 * p + boost * 0.2) * (0.4 + q.h);
        if (q.h > 1) { q.h = Math.random() * 0.08; q.th = Math.random() * Math.PI * 2; }
        const [x, y] = at(q.h, q.th, q.j), [x0, y0] = at(q.h, q.th - Math.min(0.35, om * 0.04), q.j);
        const b = Math.max(0, Math.min(BANDS - 1, Math.floor(q.h * BANDS)));
        const path = paths[b * 2 + (Math.sin(q.th) > 0 ? 1 : 0)];
        path.moveTo(x0, y0); path.lineTo(x, y);
      }
      g.lineWidth = 1; g.lineCap = "round";
      for (let b = 0; b < BANDS; b++) {
        const k = b / (BANDS - 1);
        const c = st ? mix(WHITE, GREY, 0.6) : k < 0.35 ? mix(WHITE, VIOLET, k / 0.35 * 0.35) : k < 0.7 ? mix(mix(WHITE, VIOLET, 0.35), VIOLET, (k - 0.35) / 0.35)
          : mix(VIOLET, PINK, (k - 0.7) / 0.3);
        const a = (0.2 + 0.18 * p + 0.15 * boost) * (0.75 + 0.5 * k);   // throat a little brighter than the mouth
        g.strokeStyle = `rgba(${c},${a * 0.45})`; g.stroke(paths[b * 2]);
        g.strokeStyle = `rgba(${c},${a})`; g.stroke(paths[b * 2 + 1]);
      }

      g.globalCompositeOperation = "source-over";                           // the hole: haze, black mouth, rim in the side's colour
      const haze = mix(PINK, side, 0.3);
      g.save(); g.translate(cx, bot); g.scale(1, 0.45);
      const glow = g.createRadialGradient(0, 0, rBot * 1.5, 0, 0, rBot * 6);
      glow.addColorStop(0, `rgba(${haze},${0.55 + 0.3 * p})`); glow.addColorStop(1, `rgba(${haze},0)`);
      g.fillStyle = glow; g.beginPath(); g.arc(0, 0, rBot * 6, 0, Math.PI * 2); g.fill(); g.restore();
      g.fillStyle = "#020306"; g.beginPath(); g.ellipse(cx, bot, rBot * 2.4, rBot * 0.85, 0, 0, Math.PI * 2); g.fill();
      g.strokeStyle = `rgba(${side},${0.75 + 0.25 * p})`; g.lineWidth = 1.6; g.beginPath(); g.ellipse(cx, bot, rBot * 2.4, rBot * 0.85, 0, 0, Math.PI * 2); g.stroke();

      if (st || tags.length < 3) return;                                    // tag lines: what each reading points at in the well
      const tdot = now / 2600, dot = at(0.12 + 0.78 * p, Math.PI / 2 + 0.9 * Math.sin(tdot)), rim = at(0.02, Math.PI * 0.15 + 0.25 * Math.sin(tdot * 0.7));
      g.strokeStyle = "rgba(232,236,244,0.38)"; g.lineWidth = 1;
      for (const [tag, pt] of [[tags[0], dot], [tags[1], [cx, bot]], [tags[2], rim]] as [{ x: number; y: number }, number[]][]) {
        g.beginPath(); g.moveTo(tag.x - 4, tag.y); g.lineTo(pt[0], pt[1]); g.stroke();
        g.fillStyle = "rgba(232,236,244,0.7)"; g.beginPath(); g.arc(pt[0], pt[1], 1.8, 0, Math.PI * 2); g.fill();
      }
      g.fillStyle = "rgba(255,196,77,0.25)"; g.beginPath(); g.arc(dot[0], dot[1], 8, 0, Math.PI * 2); g.fill();
      g.fillStyle = "#ffc44d"; g.beginPath(); g.arc(dot[0], dot[1], 3.6, 0, Math.PI * 2); g.fill();
    };
    const frame = (now: number) => {
      raf = requestAnimationFrame(frame);
      if (!visible || !W) return;
      step(now);
      if (reduce && frames > 90) cancelAnimationFrame(raf);                 // reduced motion: settle into a still picture
    };
    const expose = () => {                                                  // pre-expose so the well is never seen empty
      const t0 = performance.now() - 1600;
      last = t0;
      if (W) for (let k = 1; k <= 100; k++) step(t0 + k * 16);
      last = performance.now();
    };
    ready = true; expose();
    raf = requestAnimationFrame(frame);
    return () => { cancelAnimationFrame(raf); ro.disconnect(); io.disconnect(); };
  }, []);

  return <canvas ref={ref} className="td-well-canvas" role="img"
    aria-label={`Signal well: pressure ${well.pressure.toFixed(2)}, price ${well.side.toLowerCase()}, ATR ${well.atr_pct}% of price`} />;
}
