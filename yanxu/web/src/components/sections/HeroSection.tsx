import { useLayoutEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowDown, ArrowDownRight, ArrowUpRight } from 'lucide-react';
import { smoothScrollToSectionId } from '@/components/layout/ScrollManager';
import { AmbientCanvas } from '@/components/primitives/AmbientCanvas';
import { CipherReveal } from '@/components/primitives/CipherReveal';
import { MagneticButton } from '@/components/primitives/MagneticButton';
import { OrbitalTelemetryHud } from '@/components/primitives/OrbitalTelemetryHud';
import { useFoundation } from '@/context/FoundationContext';
import { siteData } from '@/data/siteData';
import { EASE_ART, EASE_SMOOTH, gsap, prefersReducedMotion } from '@/lib/gsapSetup';
import type { DemoTabId } from '@/types/site';

const SLIDE_TO_DEMO_TAB: Record<string, DemoTabId> = {
  'stage-edge': 'private',
  'stage-cloud': 'compare',
  'stage-team': 'audit',
};

/**
 * 00 · 全屏首页 Hero（1700px 居中聚合黄金构图 × 精密轨道 HUD × 完整 Opening Art Animation）
 */
export function HeroSection() {
  const { hero } = siteData;
  const { setActiveDemoTab } = useFoundation();
  const [activeSlideId, setActiveSlideId] = useState(hero.stageSlides[0]?.id ?? '');
  const heroRef = useRef<HTMLElement | null>(null);

  useLayoutEffect(() => {
    const root = heroRef.current;
    if (!root || prefersReducedMotion()) return undefined;

    const ctx = gsap.context(() => {
      const tl = gsap.timeline({ defaults: { overwrite: 'auto' } });

      // Act 1: 极细序幕分割线与开场扫描光帘拉丝展开
      tl.fromTo(
        '.hero-art-rule',
        { scaleX: 0 },
        { scaleX: 1, duration: 1.15, ease: EASE_ART, stagger: 0.14, clearProps: 'transform' },
        0,
      )
        .fromTo(
          '.hero-curtain-sweep',
          { scaleX: 0, opacity: 0.9 },
          { scaleX: 1, opacity: 0, duration: 1.05, ease: EASE_ART, clearProps: 'transform,opacity' },
          0.04,
        )
        .from(
          '.hero-kicker-line',
          { y: 24, opacity: 0, duration: 0.85, ease: 'power3.out', clearProps: 'transform' },
          0.08,
        )
        // Act 2: 巨型英文/中文主标强遮罩压缩归位 + 字距收敛 + 青色高光切刀扫开
        .fromTo(
          '.hero-latin-display',
          { letterSpacing: '0.15em', opacity: 0.2 },
          { letterSpacing: '0.055em', opacity: 1, duration: 1.25, ease: EASE_ART, clearProps: 'letterSpacing,opacity' },
          0.14,
        )
        .fromTo(
          '.hero-art-line',
          {
            yPercent: 132,
            scaleY: 1.32,
            skewY: 2.6,
            opacity: 0.1,
            transformOrigin: 'left bottom',
          },
          {
            yPercent: 0,
            scaleY: 1,
            skewY: 0,
            opacity: 1,
            duration: 1.35,
            stagger: 0.16,
            ease: EASE_ART,
            clearProps: 'transform',
          },
          0.16,
        )
        .fromTo(
          '.hero-accent-skew',
          { clipPath: 'inset(0 100% 0 0)' },
          { clipPath: 'inset(0 0% 0 0)', duration: 1.0, ease: EASE_ART, clearProps: 'clipPath' },
          0.48,
        )
        // Act 3: 停顿半拍后，导语、四大红线指标与主按钮慢速交错落位
        .from(
          '.hero-desc',
          { y: 34, opacity: 0, duration: 1.0, ease: EASE_SMOOTH, clearProps: 'transform' },
          0.58,
        )
        .from(
          '.hero-redline-cell',
          { y: 40, opacity: 0, duration: 0.95, stagger: 0.09, ease: EASE_SMOOTH, clearProps: 'transform' },
          0.68,
        )
        .from(
          '.hero-cta-row',
          { y: 30, opacity: 0, duration: 0.95, ease: EASE_SMOOTH, clearProps: 'transform' },
          0.84,
        )
        // 右侧边栏 HUD：垂直幕布揭开（外框零 scale，严格守住 390px）+ 内部图谱镜头回拉
        .fromTo(
          '.hero-hud-stage',
          { clipPath: 'inset(0 0 100% 0)', y: 32, opacity: 0 },
          { clipPath: 'inset(0 0 0% 0)', y: 0, opacity: 1, duration: 1.25, ease: EASE_ART, clearProps: 'clipPath,transform' },
          0.28,
        )
        .fromTo(
          '.orbital-sidebar-svg',
          { scale: 1.14, opacity: 0 },
          { scale: 1, opacity: 1, duration: 1.35, ease: EASE_ART, clearProps: 'transform' },
          0.34,
        )
        .from(
          '.hero-scroll-cue',
          { y: 18, opacity: 0, duration: 0.9, ease: 'power3.out', clearProps: 'transform' },
          1.05,
        );

      // 首屏离屏轻度滚动视差（仅纯 GPU translateY）
      gsap.fromTo(
        '.hero-hud-column',
        { y: 0 },
        {
          y: -28,
          ease: 'none',
          scrollTrigger: {
            trigger: root,
            start: 'top top',
            end: 'bottom top',
            scrub: 0.8,
          },
        },
      );
    }, heroRef);

    return () => ctx.revert();
  }, []);

  const openWorkbench = (tabId?: DemoTabId) => {
    if (tabId) {
      setActiveDemoTab(tabId);
    }
    window.location.assign('/research-b');
  };

  const scrollToOverview = () => {
    smoothScrollToSectionId('overview');
  };

  const handleSelectSlide = (slideId: string) => {
    setActiveSlideId(slideId);
    const mappedTab = SLIDE_TO_DEMO_TAB[slideId];
    if (mappedTab) {
      setActiveDemoTab(mappedTab);
    }
  };

  return (
    <section ref={heroRef} id="hero" className="hero-section" data-section="hero">
      <AmbientCanvas />

      <div className="container hero-content">
        <div className="hero-art-rule" aria-hidden="true" style={{ marginBottom: 4 }} />
        <div className="hero-curtain-sweep" aria-hidden="true" />
        <div className="hero-balanced-grid">
          {/* 左侧：居中聚合超大海报级主标（Orbitron + Noto Sans SC 900） */}
          <div className="hero-left hero-left-focused">
            <div className="hero-kicker-line">
              <span className="hero-kicker-badge">00</span>
              <CipherReveal text={hero.cipherTag} />
            </div>

            <h1 className="hero-poster-title">
              <span className="art-mask-clip">
                <span className="hero-latin-display hero-art-line">
                  <span>RESEARCH</span>
                  <span className="hero-latin-x">AI</span>
                  <span>WORKSPACE</span>
                  <span className="hero-ver-tag">RESEARCH TOOLS</span>
                </span>
              </span>
              <span className="hero-zh-display">
                <span className="art-mask-clip">
                  <span className="hero-zh-line hero-art-line">
                    清晰<span className="hero-accent-skew">可信</span>
                  </span>
                </span>
                <span className="art-mask-clip">
                  <span className="hero-zh-line hero-zh-grad hero-art-line">通用科研工作台</span>
                </span>
              </span>
            </h1>

            <p className="hero-desc" style={{ maxWidth: '50ch' }}>
              {hero.description}
            </p>

            <div className="hero-redline-strip" aria-label="科研工作流程">
              <div className="hero-redline-cell">
                <span className="hero-redline-num">01</span>
                <span className="hero-redline-label">整理文献</span>
              </div>
              <div className="hero-redline-cell">
                <span className="hero-redline-num">02</span>
                <span className="hero-redline-label">保护隐私</span>
              </div>
              <div className="hero-redline-cell">
                <span className="hero-redline-num">03</span>
                <span className="hero-redline-label">核查数据</span>
              </div>
              <div className="hero-redline-cell">
                <span className="hero-redline-num">AI</span>
                <span className="hero-redline-label">辅助研究工作</span>
              </div>
            </div>

            <div className="hero-cta-row">
              <button
                type="button"
                className="btn-skew btn-skew-cyan"
                onClick={() => openWorkbench()}
              >
                <span>{hero.primaryCta}</span>
                <ArrowDownRight size={17} />
              </button>

              <MagneticButton
                to="/#overview"
                className="btn-skew btn-skew-outline"
                onClick={(e) => {
                  e.preventDefault();
                  scrollToOverview();
                }}
              >
                <span>{hero.secondaryCta}</span>
                <ArrowUpRight size={16} />
              </MagneticButton>

              <Link to="/research-b" className="hero-direct-link">
                打开完整科研工作台 ↗
              </Link>
            </div>
          </div>

          {/* 右侧：精密深空轨道科研遥测仪表盘 HUD */}
          <div className="hero-hud-column">
            <OrbitalTelemetryHud
              slides={hero.stageSlides}
              activeSlideId={activeSlideId}
              onSelectSlide={handleSelectSlide}
              onJumpDemo={(slideId) => openWorkbench(SLIDE_TO_DEMO_TAB[slideId] ?? 'private')}
            />
          </div>
        </div>
      </div>

      {/* 首屏底部直达 01 工作台 */}
      <div className="container hero-scroll-cue">
        <button
          type="button"
          className="hero-scroll-cue-btn"
          onClick={() => scrollToOverview()}
        >
          <span className="scroll-cue-arrow">
            <ArrowDown size={14} />
          </span>
          <span>01 // WORKSPACE · 向下探索研究工具</span>
        </button>
        <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
          LITERATURE · PRIVACY · DATA REVIEW
        </span>
      </div>
    </section>
  );
}
