import { useLayoutEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowUpRight, ChevronDown, Printer, SunMoon } from 'lucide-react';
import { useFoundation } from '@/context/FoundationContext';
import { DEMO_CASE_BUNDLE, SCENE_CASE_BUNDLES } from '@/data/hackflowsData';
import { EASE_ART, EASE_SMOOTH, gsap, prefersReducedMotion } from '@/lib/gsapSetup';
import type { ResearchScene } from '@/types/site';

type FindingFilter = 'all' | 'pass' | 'warn' | 'info';

/**
 * 03 · 首页连贯第 4 栏《一页案例卡》在线同构舞台（与工作台 B02/B03/B04 实测结果实时联动）
 */
export function CaseCardSection() {
  const { liveCardBundles } = useFoundation();
  const [activeScene, setActiveScene] = useState<ResearchScene | 'overview'>('overview');
  const [isPaperMode, setIsPaperMode] = useState(false);
  const [statusFilter, setStatusFilter] = useState<FindingFilter>('all');
  const [openIds, setOpenIds] = useState<Record<string, boolean>>({});
  const [highlightedId, setHighlightedId] = useState<string | null>(null);
  const sectionRef = useRef<HTMLElement | null>(null);

  const bundle =
    activeScene === 'overview'
      ? DEMO_CASE_BUNDLE
      : liveCardBundles[activeScene] ?? SCENE_CASE_BUNDLES[activeScene];

  const isLiveGenerated = activeScene !== 'overview' && Boolean(liveCardBundles[activeScene]);

  useLayoutEffect(() => {
    const root = sectionRef.current;
    if (!root || prefersReducedMotion()) return undefined;

    const ctx = gsap.context(() => {
      const tl = gsap.timeline({
        scrollTrigger: {
          trigger: root,
          start: 'top 86%',
          once: true,
        },
      });

      // 03 CASE CARD: 学术手稿铺开质感（大标题大幅揭开 -> 外壳幕布纵向展开 -> 指标与证据子栏缓落）
      tl.fromTo(
        '.module-en-display',
        {
          yPercent: 105,
          scaleY: 1.26,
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
        .from('.case-card-toolbar', { y: 24, opacity: 0, duration: 0.85, ease: EASE_SMOOTH, clearProps: 'transform' }, 0.32)
        .fromTo(
          '.case-card-reveal-wrap',
          { clipPath: 'inset(0 0 26% 0)', y: 48, scale: 0.96, opacity: 0 },
          {
            clipPath: 'inset(0 0 0% 0)',
            y: 0,
            scale: 1,
            opacity: 1,
            duration: 1.2,
            ease: EASE_ART,
            clearProps: 'clipPath,transform',
          },
          0.32,
        )
        .from(
          '.case-kpi-cell',
          { y: 40, opacity: 0, duration: 0.95, stagger: 0.1, ease: EASE_SMOOTH, clearProps: 'transform' },
          0.56,
        )
        .from(
          '.case-subpanel',
          { y: 36, opacity: 0, duration: 0.95, stagger: 0.12, ease: EASE_SMOOTH, clearProps: 'transform' },
          0.68,
        );
    }, sectionRef);

    return () => ctx.revert();
  }, []);

  const handleJumpToAnchor = (anchorId: string) => {
    setOpenIds((prev) => ({ ...prev, [anchorId]: true }));
    setHighlightedId(anchorId);
    const el = document.getElementById(`home-trace-${anchorId}`);
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  };

  const filteredFindings =
    statusFilter === 'all'
      ? bundle.findings
      : bundle.findings.filter((item) => item.status === statusFilter);

  return (
    <section
      ref={sectionRef}
      id="case-card"
      className="section-block section-divider"
      data-section="case-card"
    >
      <div className="container" style={{ position: 'relative' }}>
        <div className="module-mega-head">
          <div className="module-en-display" aria-hidden="true">
            CASE CARD
          </div>
          <div className="module-head-meta">
            <span className="chapter-num-line">03 —— ONE-PAGE CASE CARD</span>
            <span className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              同构 report_card_lib · 深空星轨 / 学术期刊三线表双模输出
            </span>
          </div>
        </div>

        <div className="case-card-toolbar no-print">
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
            <span className="mono" style={{ fontSize: 12, color: 'var(--accent-primary)', marginRight: 6 }}>
              {isLiveGenerated ? '工作台实时同步输出' : bundle.meta.track}
            </span>
            {(
              [
                { id: 'overview', label: '综合总览卡' },
                { id: 'compare', label: 'B02 文献对比卡' },
                { id: 'private', label: 'B03 端云脱敏卡' },
                { id: 'audit', label: 'B04 论文排雷卡' },
              ] as const
            ).map((s) => (
              <button
                key={s.id}
                type="button"
                className={`filter-pill ${activeScene === s.id ? 'is-active' : ''}`}
                style={{ padding: '5px 12px', fontSize: 12 }}
                onClick={() => {
                  setActiveScene(s.id);
                  setStatusFilter('all');
                }}
              >
                {s.label}
              </button>
            ))}
          </div>

          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="demo-tool-btn"
              onClick={() => setIsPaperMode((v) => !v)}
            >
              <SunMoon size={13} />
              <span>{isPaperMode ? '切回深空星轨' : '切换学术白底预览'}</span>
            </button>

            <button
              type="button"
              className="demo-tool-btn"
              onClick={() => window.print()}
            >
              <Printer size={13} />
              <span>打印三线表 PDF</span>
            </button>

            <Link
              to={activeScene === 'overview' ? '/card' : `/card?scene=${activeScene}`}
              className="btn-skew btn-skew-sm btn-skew-cyan"
            >
              <span>全屏印刷版 /card</span>
              <ArrowUpRight size={13} />
            </Link>
          </div>
        </div>

        <div className="case-card-reveal-wrap">
          <article
            className={`case-card-shell ${isPaperMode ? 'is-paper' : ''}`}
            style={{ borderRadius: 4, clipPath: 'var(--chamfer-lg)' }}
          >
          <header
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'flex-start',
              gap: 20,
              flexWrap: 'wrap',
              paddingBottom: 16,
              borderBottom: '1px solid var(--border-subtle)',
            }}
          >
            <div style={{ maxWidth: 720 }}>
              <div className="mono case-muted" style={{ fontSize: 11.5, color: 'var(--accent-primary)' }}>
                {bundle.meta.track} · {bundle.meta.generated_at}
              </div>
              <h2 style={{ fontSize: 'var(--text-h2)', fontWeight: 700, marginTop: 6 }}>
                {bundle.title}
              </h2>
              <p className="case-muted" style={{ marginTop: 6, color: 'var(--text-secondary)', fontSize: 14 }}>
                {bundle.subtitle}
              </p>
            </div>

            <div
              className="redline-strip"
              style={{ display: 'grid', gridTemplateColumns: 'repeat(2, max-content)', gap: 8 }}
            >
              {bundle.badges.map((badge) => (
                <span
                  key={badge.label}
                  className={`redline-chip ${badge.status === 'pass' ? 'is-pass' : 'is-info'}`}
                >
                  <span className="redline-dot" />
                  <span>{badge.label}</span>
                </span>
              ))}
            </div>
          </header>

          {/* 4 宫格 KPI 数字带 */}
          <div className="kpi-band" style={{ marginBlock: 16 }}>
            {bundle.kpis.map((kpi, idx) => (
              <div key={kpi.label} className="kpi-band-cell case-kpi-cell" style={{ padding: '14px 18px' }}>
                <div className="mono case-muted" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                  KPI 0{idx + 1}
                </div>
                <div
                  className={`kpi-band-num tabular-nums ${idx < 2 && !isPaperMode ? 'is-accent' : ''}`}
                  style={{ fontSize: 28, marginTop: 4 }}
                >
                  {kpi.value}
                </div>
                <div style={{ fontSize: 13, fontWeight: 600, marginTop: 4 }}>{kpi.label}</div>
                <div className="case-muted" style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 2 }}>
                  {kpi.subtext}
                </div>
              </div>
            ))}
          </div>

          <div className="grid-12" style={{ alignItems: 'start' }}>
            <div className="col-span-7" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              <div
                className="case-subpanel"
                style={{
                  padding: 16,
                  borderRadius: 'var(--radius-md)',
                  border: '1px solid var(--border-subtle)',
                  backgroundColor: 'var(--bg-canvas)',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 10 }}>
                  <strong style={{ fontSize: 14 }}>01 // 数据对比矩阵（三线表）</strong>
                  <span className="mono case-muted" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                    DETERMINISTIC MATRIX
                  </span>
                </div>
                <div style={{ overflowX: 'auto' }}>
                  <table className="academic-matrix">
                    <thead>
                      <tr>
                        {bundle.matrix.columns.map((col) => (
                          <th key={col}>{col}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {bundle.matrix.rows.map((row, rIdx) => (
                        <tr key={rIdx}>
                          {row.map((cell, cIdx) => (
                            <td key={cIdx} style={cIdx === 0 ? { fontWeight: 600, color: 'inherit' } : undefined}>
                              {cell}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div
                className="case-subpanel"
                style={{
                  padding: 16,
                  borderRadius: 'var(--radius-md)',
                  border: '1px solid var(--border-subtle)',
                  backgroundColor: 'var(--bg-canvas)',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap', marginBottom: 10 }}>
                  <strong style={{ fontSize: 14 }}>02 // 核查发现与客观结论</strong>
                  <div className="filter-pills no-print">
                    {(
                      [
                        { id: 'all', label: '全部' },
                        { id: 'pass', label: '通过' },
                        { id: 'warn', label: '关注' },
                        { id: 'info', label: '说明' },
                      ] as const
                    ).map((tab) => (
                      <button
                        key={tab.id}
                        type="button"
                        className={`filter-pill ${statusFilter === tab.id ? 'is-active' : ''}`}
                        style={{ padding: '3px 10px', fontSize: 11.5 }}
                        onClick={() => setStatusFilter(tab.id)}
                      >
                        {tab.label}
                      </button>
                    ))}
                  </div>
                </div>

                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {filteredFindings.map((item) => (
                    <div
                      key={item.id}
                      className="case-subpanel"
                      style={{
                        padding: 11,
                        borderRadius: 'var(--radius-sm)',
                        border: '1px solid var(--border-subtle)',
                        backgroundColor: 'var(--bg-surface)',
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                          <span className="badge badge-accent">{item.id}</span>
                          <strong style={{ fontSize: 13 }}>{item.title}</strong>
                        </div>
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm no-print"
                          style={{ height: 24, padding: '0 8px', fontSize: 11.5 }}
                          onClick={() => handleJumpToAnchor(item.anchor_id)}
                        >
                          定位 {item.anchor_id}
                        </button>
                      </div>
                      <p className="case-muted" style={{ fontSize: 12.5, color: 'var(--text-secondary)', marginTop: 4 }}>
                        {item.summary}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            <div className="col-span-5">
              <div
                className="case-subpanel"
                style={{
                  padding: 16,
                  borderRadius: 'var(--radius-md)',
                  border: '1px solid var(--border-subtle)',
                  backgroundColor: 'var(--bg-canvas)',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 10 }}>
                  <strong style={{ fontSize: 14 }}>03 // 原文锚点证据抽屉</strong>
                  <span className="mono case-muted" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                    AUDIT TRACE
                  </span>
                </div>

                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {bundle.audit_trace.map((trace, tIdx) => {
                    const isOpen = openIds[trace.id] ?? tIdx === 0;
                    return (
                      <details
                        key={trace.id}
                        id={`home-trace-${trace.id}`}
                        open={isOpen}
                        onToggle={(e) => {
                          const nextOpen = (e.currentTarget as HTMLDetailsElement).open;
                          setOpenIds((prev) => ({ ...prev, [trace.id]: nextOpen }));
                        }}
                        className={`trace-drawer case-subpanel ${highlightedId === trace.id ? 'is-highlighted' : ''}`}
                      >
                        <summary>
                          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                            <span className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)' }}>
                              {trace.anchor}
                            </span>
                            <span>{trace.source}</span>
                          </span>
                          <ChevronDown size={14} />
                        </summary>
                        <div className="trace-drawer-body">
                          <blockquote className="trace-quote">{trace.quote}</blockquote>
                          <p className="case-muted" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                            {trace.note}
                          </p>
                        </div>
                      </details>
                    );
                  })}
                </div>
              </div>
            </div>
          </div>
          </article>
        </div>
      </div>
    </section>
  );
}
