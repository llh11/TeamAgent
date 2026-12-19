import { useEffect } from 'react';
import { useLocation } from 'react-router-dom';
import { EASE_ART, gsap, prefersReducedMotion } from '@/lib/gsapSetup';

declare global {
  interface Window {
    __uniagentNavLockUntil?: number;
  }
}

let activeScrollRafId = 0;

export function cancelActiveNavScroll() {
  window.__uniagentNavLockUntil = 0;
  if (activeScrollRafId !== 0) {
    window.cancelAnimationFrame(activeScrollRafId);
    activeScrollRafId = 0;
  }
}

export function smoothScrollToSectionId(targetId: string) {
  const el = document.getElementById(targetId);
  if (!el) return;

  const targetY =
    targetId === 'hero'
      ? 0
      : Math.max(0, Math.round(el.getBoundingClientRect().top + window.scrollY - 68));

  cancelActiveNavScroll();

  const reduced = prefersReducedMotion();
  if (reduced) {
    window.scrollTo({ top: targetY, behavior: 'auto' });
    return;
  }

  const startY = window.scrollY;
  const delta = targetY - startY;
  if (Math.abs(delta) < 2) {
    window.scrollTo({ top: targetY, behavior: 'instant' as ScrollBehavior });
    window.__uniagentNavLockUntil = 0;
  } else {
    const duration = 560;
    const startTime = performance.now();
    window.__uniagentNavLockUntil = startTime + 120;

    const step = (now: number) => {
      const elapsed = now - startTime;
      const t = Math.min(1, elapsed / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      window.scrollTo({
        top: startY + delta * eased,
        behavior: 'instant' as ScrollBehavior,
      });
      if (t >= 1) {
        window.scrollTo({ top: targetY, behavior: 'instant' as ScrollBehavior });
        activeScrollRafId = 0;
        window.__uniagentNavLockUntil = 0;
        return;
      }
      window.__uniagentNavLockUntil = now + 120;
      activeScrollRafId = window.requestAnimationFrame(step);
    };

    activeScrollRafId = window.requestAnimationFrame(step);
  }

  // 为 1-6 栏切换提供同步聚焦入场反馈
  const megaTitle = el.querySelector<HTMLElement>('.module-en-display, .hero-poster-title');
  if (megaTitle) {
    gsap.fromTo(
      megaTitle,
      { y: 18, opacity: 0.45 },
      { y: 0, opacity: 1, duration: 0.68, ease: EASE_ART, overwrite: 'auto', clearProps: 'transform' },
    );
  }
}

/**
 * 路由切换与跨页锚点定位调度器
 * 确保从独立子路由跳回 /#sectionId 时能平滑定格，且不阻止用户滚轮自由上下滑动
 */
export function ScrollManager() {
  const { pathname, hash } = useLocation();

  useEffect(() => {
    if (hash) {
      const targetId = hash.slice(1);
      const rafId = window.requestAnimationFrame(() => {
        smoothScrollToSectionId(targetId);
      });
      return () => window.cancelAnimationFrame(rafId);
    }

    cancelActiveNavScroll();
    window.scrollTo({ top: 0, behavior: 'instant' as ScrollBehavior });
    return undefined;
  }, [pathname, hash]);

  return null;
}
