import { useEffect, useRef } from 'react';
import { useFoundation } from '@/context/FoundationContext';
import type { AmbientMode } from '@/types/site';

interface AmbientCanvasProps {
  modeOverride?: AmbientMode;
  className?: string;
}

/**
 * 全幅轻量氛围画布（适配 P3R 深海极蓝 / Dark Hour 影时间 / 学术白底）
 */
export function AmbientCanvas({ modeOverride, className = '' }: AmbientCanvasProps) {
  const { ambientMode, theme } = useFoundation();
  const activeMode = modeOverride ?? ambientMode;
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const pointerRef = useRef({ x: 0.68, y: 0.36, tx: 0.68, ty: 0.36 });

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const prefersReduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let width = 0;
    let height = 0;
    let rafId = 0;
    let inViewport = true;
    let lastDrawMs = 0;

    const resize = () => {
      const parent = canvas.parentElement;
      if (!parent) return;
      width = parent.clientWidth;
      height = parent.clientHeight;
      canvas.width = Math.max(1, Math.floor(width));
      canvas.height = Math.max(1, Math.floor(height));
      ctx.setTransform(1, 0, 0, 1, 0, 0);
    };

    resize();
    const ro = new ResizeObserver(resize);
    if (canvas.parentElement) {
      ro.observe(canvas.parentElement);
    }

    const handlePointerMove = (event: PointerEvent) => {
      const rect = canvas.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      pointerRef.current.tx = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
      pointerRef.current.ty = Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height));
    };

    window.addEventListener('pointermove', handlePointerMove, { passive: true });

    const isLight = theme === 'editorial-light';
    const isDarkHour = theme === 'dark-hour';
    const primaryRgb = isDarkHour ? '0, 255, 157' : isLight ? '2, 132, 199' : '0, 229, 255';
    const secondaryRgb = isDarkHour ? '250, 204, 21' : isLight ? '29, 78, 216' : '29, 107, 255';

    const drawFlowWave = (timeSec: number) => {
      ctx.clearRect(0, 0, width, height);

      const px = pointerRef.current.x * width;
      const py = pointerRef.current.y * height;
      const glow = ctx.createRadialGradient(px, py, 10, px, py, Math.max(width, height) * 0.56);
      glow.addColorStop(0, `rgba(${primaryRgb}, ${isLight ? 0.11 : 0.17})`);
      glow.addColorStop(0.5, `rgba(${secondaryRgb}, ${isLight ? 0.05 : 0.09})`);
      glow.addColorStop(1, 'transparent');
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, width, height);

      const ribbons = 6;
      for (let r = 0; r < ribbons; r++) {
        ctx.beginPath();
        const ratio = r / (ribbons - 1);
        const baseY = height * (0.24 + ratio * 0.48);
        const amp = 24 + r * 11 + (pointerRef.current.y - 0.5) * 36;
        const phase = timeSec * (0.36 + r * 0.05) + r * 0.85;

        for (let x = 0; x <= width; x += 28) {
          const nx = x / Math.max(1, width);
          const distCursor = Math.abs(nx - pointerRef.current.x);
          const cursorLift = Math.exp(-distCursor * 6) * (pointerRef.current.y - 0.5) * -52;
          const y =
            baseY +
            Math.sin(nx * 5.2 + phase) * amp +
            Math.cos(nx * 2.4 - phase * 0.7) * 16 +
            cursorLift;

          if (x === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }

        const alpha = (isLight ? 0.08 : 0.11) + ratio * 0.12;
        ctx.strokeStyle =
          r % 2 === 0
            ? `rgba(${primaryRgb}, ${alpha})`
            : `rgba(${secondaryRgb}, ${alpha * 0.9})`;
        ctx.lineWidth = 1.25;
        ctx.stroke();
      }
    };

    const drawDotMatrix = (timeSec: number) => {
      ctx.clearRect(0, 0, width, height);
      const step = 30;
      const px = pointerRef.current.x * width;
      const py = pointerRef.current.y * height;

      for (let y = step * 0.5; y < height; y += step) {
        for (let x = step * 0.5; x < width; x += step) {
          const dx = x - px;
          const dy = y - py;
          const dist = Math.hypot(dx, dy);
          const influence = Math.max(0, 1 - dist / 240);

          const wave = Math.sin(x * 0.015 + y * 0.015 + timeSec * 1.4) * 0.5 + 0.5;
          const offsetX = dist > 1 ? (dx / dist) * influence * 10 : 0;
          const offsetY = dist > 1 ? (dy / dist) * influence * 10 : 0;
          const size = 1.6 + influence * 2.4 + wave * 0.5;

          const isAccentCell =
            Math.round(x / step + y / step) % 19 === 0 && wave > 0.72;

          if (isAccentCell) {
            ctx.fillStyle = `rgba(${primaryRgb}, 0.8)`;
          } else {
            const alpha = (isLight ? 0.12 : 0.11) + influence * 0.34;
            ctx.fillStyle = isLight
              ? `rgba(15, 23, 42, ${alpha})`
              : `rgba(241, 245, 249, ${alpha})`;
          }

          ctx.fillRect(x + offsetX - size * 0.5, y + offsetY - size * 0.5, size, size);
        }
      }
    };

    const renderFrame = (nowMs: number) => {
      if (!inViewport) {
        rafId = 0;
        return;
      }
      if (nowMs - lastDrawMs >= 32 || lastDrawMs === 0) {
        lastDrawMs = nowMs;
        pointerRef.current.x += (pointerRef.current.tx - pointerRef.current.x) * 0.08;
        pointerRef.current.y += (pointerRef.current.ty - pointerRef.current.y) * 0.08;
        const timeSec = nowMs * 0.001;

        if (activeMode === 'dot-matrix') {
          drawDotMatrix(timeSec);
        } else {
          drawFlowWave(timeSec);
        }
      }

      if (!prefersReduced) {
        rafId = window.requestAnimationFrame(renderFrame);
      }
    };

    const io =
      typeof IntersectionObserver !== 'undefined'
        ? new IntersectionObserver(
            (entries) => {
              const visible = Boolean(entries[0]?.isIntersecting);
              inViewport = visible;
              if (visible && rafId === 0 && !prefersReduced) {
                rafId = window.requestAnimationFrame(renderFrame);
              } else if (!visible && rafId !== 0) {
                window.cancelAnimationFrame(rafId);
                rafId = 0;
              }
            },
            { threshold: 0.02 },
          )
        : null;

    if (io) io.observe(canvas);
    rafId = window.requestAnimationFrame(renderFrame);

    return () => {
      if (rafId !== 0) window.cancelAnimationFrame(rafId);
      io?.disconnect();
      window.removeEventListener('pointermove', handlePointerMove);
      ro.disconnect();
    };
  }, [activeMode, theme]);

  return (
    <div className={`ambient-canvas-wrap ${className}`} aria-hidden="true">
      <canvas ref={canvasRef} className="ambient-canvas" />
    </div>
  );
}
