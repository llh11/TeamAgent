import { useEffect, useState } from 'react';

interface CipherRevealProps {
  text: string;
  className?: string;
  durationMs?: number;
}

const CHARSET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/:-_#';

/**
 * CipherReveal 密码解码原语（借鉴 React Bits Pro Cipher Reveal，纯 DOM + RAF）
 * 首屏直接清晰呈现目标字符，鼠标悬停或点击时触发一次平滑解码特效，并遵守 prefers-reduced-motion。
 */
export function CipherReveal({
  text,
  className = '',
  durationMs = 520,
}: CipherRevealProps) {
  const [rendered, setRendered] = useState(text);
  const [runId, setRunId] = useState(0);

  useEffect(() => {
    setRendered(text);
  }, [text]);

  useEffect(() => {
    if (runId === 0) return;

    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    if (prefersReduced) {
      setRendered(text);
      return;
    }

    let rafId = 0;
    const start = performance.now();

    const step = (now: number) => {
      const progress = Math.min(1, (now - start) / durationMs);
      const lockedCount = Math.floor(progress * text.length);

      let out = '';
      for (let i = 0; i < text.length; i++) {
        const ch = text[i];
        if (i < lockedCount || ch === ' ' || ch === '/' || ch === '-') {
          out += ch;
        } else {
          const randIdx = (i * 7 + Math.floor(now / 36)) % CHARSET.length;
          out += CHARSET[randIdx];
        }
      }

      setRendered(out);
      if (progress < 1) {
        rafId = window.requestAnimationFrame(step);
      } else {
        setRendered(text);
      }
    };

    rafId = window.requestAnimationFrame(step);
    return () => window.cancelAnimationFrame(rafId);
  }, [text, durationMs, runId]);

  return (
    <span
      className={className}
      onMouseEnter={() => setRunId((n) => n + 1)}
      onClick={() => setRunId((n) => n + 1)}
      title="悬停或点击可重播 Cipher 解码动效"
      style={{ cursor: 'default' }}
      aria-label={text}
    >
      {rendered}
    </span>
  );
}
