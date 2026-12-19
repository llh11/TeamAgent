import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Link } from 'react-router-dom';
import { ArrowUpRight, BookOpen, Eye, Play, X } from 'lucide-react';
import { smoothScrollToSectionId } from '@/components/layout/ScrollManager';
import { PluginVisualPreview } from '@/components/ui/PluginVisualPreview';
import { useFoundation } from '@/context/FoundationContext';
import { getPluginGuide } from '@/data/pluginGuides';
import { siteData } from '@/data/siteData';
import { EASE_ART, EASE_SMOOTH, ScrollTrigger, gsap, prefersReducedMotion } from '@/lib/gsapSetup';
import type { DemoTabId, ShowcaseCategory, ShowcaseItem } from '@/types/site';

function getColSpanClass(index: number, total: number): string {
  if (total === 1) return 'col-span-12';
  if (total === 2) return 'col-span-6';
  if (total === 3) return 'col-span-4';
  if (index < 2) return 'col-span-6';
  return total === 6 ? 'col-span-3' : 'col-span-6';
}

/**
 * 04 · 新手友好型六大即插即用科研插件库（大白话用途说明 + 一键跳转上方工作台实测）
 */
export function ShowcaseSection() {
  const { showcase } = siteData;
  const { setActiveDemoTab, setActiveSection } = useFoundation();
  const [selectedCategory, setSelectedCategory] = useState<ShowcaseCategory>('全部');
  const [previewItem, setPreviewItem] = useState<ShowcaseItem | null>(null);
  const showcaseRef = useRef<HTMLElement | null>(null);
  const cardsGridRef = useRef<HTMLDivElement | null>(null);
  const didMountFilter = useRef(false);

  const filteredItems =
    selectedCategory === '全部'
      ? showcase.items
      : showcase.items.filter((item) => item.category === selectedCategory);

  useLayoutEffect(() => {
    const root = showcaseRef.current;
    if (!root || prefersReducedMotion()) return undefined;

    const ctx = gsap.context(() => {
      const tl = gsap.timeline({
        scrollTrigger: {
          trigger: root,
          start: 'top 86%',
          once: true,
        },
      });

      // 04 PLUGINS: 英文大标题压缩揭开 -> 引导条 -> 6 卡大节奏波浪 + 图像双层 Reveal
      tl.fromTo(
        '.module-en-display',
        {
          yPercent: 108,
          scaleY: 1.3,
          opacity: 0.1,
          clipPath: 'inset(0 100% 0 0)',
          transformOrigin: 'left bottom',
        },
        {
          yPercent: 0,
          scaleY: 1,
          opacity: 1,
          clipPath: 'inset(0 0% 0 0)',
          duration: 1.25,
          ease: EASE_ART,
          clearProps: 'clipPath,transform',
        },
        0,
      )
        .from('.module-head-meta', { y: 22, opacity: 0, duration: 0.9, ease: EASE_SMOOTH, clearProps: 'transform' }, 0.18)
        .from('.plugin-guide-banner', { y: 26, opacity: 0, duration: 0.9, ease: EASE_SMOOTH, clearProps: 'transform' }, 0.26)
        .from(
          '.plugin-theater-card',
          {
            y: 64,
            scale: 0.96,
            opacity: 0,
            duration: 1.08,
            stagger: 0.11,
            ease: EASE_SMOOTH,
            clearProps: 'transform',
          },
          0.34,
        )
        .fromTo(
          '.plugin-svg-stage',
          { clipPath: 'inset(18% 0% 18% 0%)' },
          {
            clipPath: 'inset(0% 0% 0% 0%)',
            duration: 1.15,
            stagger: 0.11,
            ease: EASE_ART,
            clearProps: 'clipPath',
          },
          0.4,
        )
        .fromTo(
          '.plugin-svg-parallax',
          { scale: 1.16 },
          {
            scale: 1.04,
            duration: 1.35,
            stagger: 0.11,
            ease: EASE_ART,
          },
          0.4,
        );

      // 逐卡内层 SVG 舞台轻量 GPU 滚动视差（纯 translateY）
      const stageEls = root.querySelectorAll<HTMLElement>('.plugin-svg-stage');
      stageEls.forEach((stage) => {
        const inner = stage.querySelector<HTMLElement>('.plugin-svg-parallax');
        if (!inner) return;
        gsap.fromTo(
          inner,
          { y: -14 },
          {
            y: 14,
            ease: 'none',
            scrollTrigger: {
              trigger: stage,
              start: 'top bottom',
              end: 'bottom top',
              scrub: 0.9,
            },
          },
        );
      });
    }, showcaseRef);

    return () => ctx.revert();
  }, []);

  useLayoutEffect(() => {
    if (!didMountFilter.current) {
      didMountFilter.current = true;
      return;
    }
    const grid = cardsGridRef.current;
    if (!grid || prefersReducedMotion()) return;
    const cards = grid.querySelectorAll('.plugin-theater-card');
    if (cards.length > 0) {
      gsap.fromTo(
        cards,
        { y: 32, scale: 0.97, opacity: 0.15 },
        {
          y: 0,
          scale: 1,
          opacity: 1,
          duration: 0.85,
          stagger: 0.08,
          ease: EASE_ART,
          overwrite: 'auto',
          clearProps: 'transform',
        },
      );
    }
    ScrollTrigger.refresh();
  }, [selectedCategory]);

  useEffect(() => {
    if (!previewItem) return undefined;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setPreviewItem(null);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [previewItem]);

  const handleTryInWorkbench = (tabId: DemoTabId) => {
    setActiveDemoTab(tabId);
    setActiveSection('demo');
    smoothScrollToSectionId('demo');
  };

  return (
    <section
      ref={showcaseRef}
      id="showcase"
      className="section-block section-divider"
      data-section="showcase"
    >
      <div className="container" style={{ position: 'relative' }}>
        <div className="module-mega-head">
          <div className="module-en-display" aria-hidden="true">
            PLUGINS
          </div>
          <div className="module-head-meta">
            <span className="chapter-num-line">04 —— 即插即用科研插件库</span>
            <span className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              按科研场景直接选用，点击卡片即可在上方工作台真实试用
            </span>
          </div>
        </div>

        <div className="section-header" style={{ marginBottom: 16 }}>
          <div>
            <h2 className="section-title" style={{ marginTop: 0 }}>
              六大科研功能插件（即插即用）
            </h2>
            <p className="section-lead" style={{ marginTop: 8 }}>
              无需看懂代码结构：看清每个插件能解决什么研究痛点，点击「去工作台试一试」即可一键体验效果。
            </p>
          </div>

          <div className="filter-pills" role="tablist" aria-label="插件分类筛选">
            {showcase.categories.map((category) => (
              <button
                key={category}
                type="button"
                role="tab"
                aria-selected={selectedCategory === category}
                className={`filter-pill ${
                  selectedCategory === category ? 'is-active' : ''
                }`}
                onClick={() => setSelectedCategory(category)}
              >
                {category}
              </button>
            ))}
          </div>
        </div>

        <div className="plugin-guide-banner">
          <span>
            <strong style={{ color: 'var(--text-primary)' }}>第一次使用推荐：</strong>
            先试试 <strong>B02 文献对比</strong>（防编造假引文）、<strong>B03 隐私脱敏</strong>（病历不传出本地）或 <strong>B04 论文排雷</strong>（自动查表算错与删主观词）。
          </span>
          <Link to="/showcase" className="demo-tool-btn">
            <span>查看完整分类目录</span>
            <ArrowUpRight size={13} />
          </Link>
        </div>

        <div ref={cardsGridRef} className="grid-12">
          {filteredItems.map((item, idx) => {
            const isHeroPair = idx < 2 && filteredItems.length >= 4;
            const guide = getPluginGuide(item.slug);
            return (
              <div
                key={item.slug}
                className={getColSpanClass(idx, filteredItems.length)}
              >
                <article className="plugin-theater-card">
                  <div className={`plugin-svg-stage ${isHeroPair ? 'is-wide' : ''}`}>
                    <span className="plugin-stage-tag">
                      {item.index} · {item.category}
                    </span>
                    <span className="plugin-stage-num">
                      {guide.plainTitle}
                    </span>
                    <PluginVisualPreview slug={item.slug} />
                  </div>

                  <div style={{ flex: 1 }}>
                    <h3 className="bento-title">{item.title}</h3>
                    <p className="bento-summary" style={{ marginTop: 8 }}>
                      {guide.whatItDoes}
                    </p>
                  </div>

                  <div>
                    <div className="bento-tags">
                      {item.tags.slice(0, 2).map((tag) => (
                        <span key={tag} className="bento-tag">
                          {tag}
                        </span>
                      ))}
                    </div>

                    <div className="bento-actions" style={{ marginTop: 14 }}>
                      <button
                        type="button"
                        className="btn-skew btn-skew-sm btn-skew-cyan"
                        onClick={() => handleTryInWorkbench(guide.targetTab)}
                      >
                        <Play size={13} />
                        <span>去工作台试一试</span>
                      </button>

                      <div className="bento-secondary-actions">
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          style={{ borderRadius: 2 }}
                          onClick={() => setPreviewItem(item)}
                          title="快速看 3 步使用说明"
                        >
                          <Eye size={14} />
                          <span>速览</span>
                        </button>
                        <Link
                          to={`/showcase/${item.slug}`}
                          className="btn btn-ghost btn-sm"
                          style={{ borderRadius: 2 }}
                        >
                          <BookOpen size={14} />
                          <span>使用说明</span>
                        </Link>
                      </div>
                    </div>
                  </div>
                </article>
              </div>
            );
          })}
        </div>
      </div>

      {/* 快速使用指南弹窗（Portal 直挂 document.body，彻底免受祖先变换影响） */}
      {previewItem && typeof document !== 'undefined'
        ? createPortal(
            <div
              className="modal-backdrop"
              role="dialog"
              aria-modal="true"
              aria-labelledby="showcase-modal-title"
              onClick={() => setPreviewItem(null)}
            >
              <div
                className="modal-dialog"
                style={{ borderRadius: 4, clipPath: 'var(--chamfer-md)' }}
                onClick={(e) => e.stopPropagation()}
              >
                <div className="modal-header">
                  <div>
                    <span className="badge badge-accent">
                      {previewItem.index} · {getPluginGuide(previewItem.slug).plainTitle}
                    </span>
                    <h3
                      id="showcase-modal-title"
                      style={{ fontSize: 'var(--text-h2)', fontWeight: 700, marginTop: 10 }}
                    >
                      {previewItem.title}
                    </h3>
                  </div>

                  <button
                    type="button"
                    className="icon-btn"
                    onClick={() => setPreviewItem(null)}
                    aria-label="关闭速览弹窗"
                  >
                    <X size={16} />
                  </button>
                </div>

                <p style={{ color: 'var(--text-secondary)' }}>
                  {getPluginGuide(previewItem.slug).whatItDoes}
                </p>

                <div className="plugin-steps-list">
                  {getPluginGuide(previewItem.slug).steps.map((st) => (
                    <div key={st.step} className="plugin-step-box">
                      <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)' }}>
                        {st.step} · {st.title}
                      </div>
                      <div style={{ fontSize: 13, color: 'var(--text-secondary)', marginTop: 4 }}>
                        {st.desc}
                      </div>
                    </div>
                  ))}
                </div>

                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 12 }}>
                  <Link
                    to={`/showcase/${previewItem.slug}`}
                    className="btn btn-ghost"
                    onClick={() => setPreviewItem(null)}
                  >
                    完整使用指南
                  </Link>
                  <button
                    type="button"
                    className="btn-skew btn-skew-sm btn-skew-cyan"
                    onClick={() => {
                      const targetTab = getPluginGuide(previewItem.slug).targetTab;
                      setPreviewItem(null);
                      handleTryInWorkbench(targetTab);
                    }}
                  >
                    <Play size={14} />
                    <span>立即去工作台试用</span>
                  </button>
                </div>
              </div>
            </div>,
            document.body,
          )
        : null}
    </section>
  );
}
