import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';

gsap.registerPlugin(ScrollTrigger);

/**
 * 高端创意机构级统一动效缓动与节奏常量
 * 强调慢速、高阻尼、大位移遮罩揭开与零廉价弹跳
 */
export const EASE_ART = 'expo.out';
export const EASE_SMOOTH = 'power4.out';
export const EASE_NAV = 'expo.out';

export function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false;
  }
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export { gsap, ScrollTrigger };
