import { useEffect, useRef, useState } from 'react';

interface ScrollScrubStatementProps {
  segments: string[];
  eyebrow?: string;
}

/**
 * 滚动驱动逐词擦亮宣言（借鉴 Agency / Humantouch 的 Scroll-Scrub 过渡叙事）
 */
export function ScrollScrubStatement({ segments, eyebrow }: ScrollScrubStatementProps) {
  const containerRef = useRef<HTMLElement | null>(null);
  const [progress, setProgress] = useState(0.25);

  useEffect(() => {
    const prefersReduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (prefersReduced) {
      setProgress(1);
      return;
    }

    let rafId = 0;

    const updateProgress = () => {
      const el = containerRef.current;
      if (!el) return;
      const rect = el.getBoundingClientRect();
      const vh = window.innerHeight || 900;
      // 当区块顶部进入视口下方 82% 到顶部到达视口 25% 之间完成 0 -> 1 擦亮
      const start = vh * 0.85;
      const end = vh * 0.22;
      const raw = (start - rect.top) / Math.max(1, start - end);
      setProgress(Math.max(0.15, Math.min(1, raw)));
    };

    const onScroll = () => {
      window.cancelAnimationFrame(rafId);
      rafId = window.requestAnimationFrame(updateProgress);
    };

    updateProgress();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => {
      window.cancelAnimationFrame(rafId);
      window.removeEventListener('scroll', onScroll);
    };
  }, []);

  const litCount = Math.max(1, Math.round(progress * segments.length));

  return (
    <section ref={containerRef} className="scrub-section">
      <div className="container">
        {eyebrow ? (
          <div style={{ marginBottom: 20 }}>
            <span className="eyebrow-tag">
              <span className="eyebrow-dot" />
              {eyebrow}
            </span>
          </div>
        ) : null}
        <p className="scrub-text">
          {segments.map((segment, index) => (
            <span
              key={`${index}-${segment}`}
              className={`scrub-token ${index < litCount ? 'is-lit' : ''}`}
            >
              {segment}
            </span>
          ))}
        </p>
      </div>
    </section>
  );
}
