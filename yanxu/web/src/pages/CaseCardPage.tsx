import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ArrowLeft, ChevronDown, Printer, SunMoon } from 'lucide-react';
import { useFoundation } from '@/context/FoundationContext';
import { DEMO_CASE_BUNDLE, SCENE_CASE_BUNDLES } from '@/data/hackflowsData';
import type { ResearchScene } from '@/types/site';

type FindingFilter = 'all' | 'pass' | 'warn' | 'info';

export function CaseCardPage() {
  const { liveCardBundles } = useFoundation();
  const [searchParams, setSearchParams] = useSearchParams();
  const rawScene = searchParams.get('scene');
  const activeScene: ResearchScene | 'overview' =
    rawScene === 'compare' || rawScene === 'private' || rawScene === 'audit'
      ? rawScene
      : 'overview';

  const bundle =
    activeScene === 'overview'
      ? DEMO_CASE_BUNDLE
      : liveCardBundles[activeScene] ?? SCENE_CASE_BUNDLES[activeScene];

  const isLiveGenerated = activeScene !== 'overview' && Boolean(liveCardBundles[activeScene]);
  const [isPaperMode, setIsPaperMode] = useState(false);
  const [statusFilter, setStatusFilter] = useState<FindingFilter>('all');
  const [openIds, setOpenIds] = useState<Record<string, boolean>>(() => {
    const firstId = bundle.audit_trace[0]?.id;
    return firstId ? { [firstId]: true } : {};
  });
  const [highlightedId, setHighlightedId] = useState<string | null>(null);

  const handleSelectScene = (scene: ResearchScene | 'overview') => {
    if (scene === 'overview') {
      setSearchParams({});
    } else {
      setSearchParams({ scene });
    }
    setStatusFilter('all');
  };

  const allExpanded = bundle.audit_trace.every((t) => Boolean(openIds[t.id]));

  const toggleAllTraces = () => {
    const next = !allExpanded;
    const mapped: Record<string, boolean> = {};
    for (const trace of bundle.audit_trace) {
      mapped[trace.id] = next;
    }
    setOpenIds(mapped);
  };

  const handlePrint = () => {
    const allOpen: Record<string, boolean> = {};
    for (const trace of bundle.audit_trace) {
      allOpen[trace.id] = true;
    }
    setOpenIds(allOpen);
    window.setTimeout(() => window.print(), 60);
  };

  const handleJumpToAnchor = (anchorId: string) => {
    setOpenIds((prev) => ({ ...prev, [anchorId]: true }));
    setHighlightedId(anchorId);
    const el = document.getElementById(`trace-${anchorId}`);
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  };

  const filteredFindings =
    statusFilter === 'all'
      ? bundle.findings
      : bundle.findings.filter((item) => item.status === statusFilter);

  return (
    <div className="page-enter">
      <section className="page-hero-compact no-print">
        <div className="container">
          <Link to="/" className="btn btn-ghost btn-sm" style={{ marginBottom: 20 }}>
            <ArrowLeft size={14} />
            <span>返回首页总览</span>
          </Link>

          <span className="eyebrow-tag">
            <span className="eyebrow-dot" />
            ROUTE // /CARD · 同构 REPORT_CARD_LIB 在线交互版
          </span>
          <h1 className="section-title">在线《一页案例卡》与白底三线表预览</h1>
          <p className="section-lead" style={{ marginTop: 12 }}>
            完整对齐离线包 <code>report_card_lib</code> 的 <code>bundle.json</code>{' '}
            数据结构，支持深空星轨与学术白底实时切换、状态筛选、证据锚点定位及 A4 PDF 打印。
          </p>
        </div>
      </section>

      <section className="section-block" style={{ paddingTop: 32 }}>
        <div className="container">
          <div className="case-card-toolbar no-print">
            <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
              <span className="mono" style={{ fontSize: 12, color: 'var(--accent-primary)', marginRight: 6 }}>
                {isLiveGenerated ? '工作台实时结果同步' : bundle.meta.track}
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
                  style={{ padding: '4px 11px', fontSize: 12 }}
                  onClick={() => handleSelectScene(s.id)}
                >
                  {s.label}
                </button>
              ))}
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setIsPaperMode((v) => !v)}
              >
                <SunMoon size={14} />
                <span>{isPaperMode ? '切回深空星轨模式' : '切换学术白底预览'}</span>
              </button>

              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={toggleAllTraces}
              >
                <span>{allExpanded ? '收起全部证据锚点' : '展开全部证据锚点'}</span>
              </button>

              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={handlePrint}
              >
                <Printer size={14} />
                <span>打印 A4 / 学术三线表 PDF</span>
              </button>
            </div>
          </div>

          <article
            className={`case-card-shell ${isPaperMode ? 'is-paper' : ''}`}
            style={{ borderRadius: 4, clipPath: 'var(--chamfer-lg)' }}
          >
            {/* 头部信息与 4 枚红线徽章 */}
            <header
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'flex-start',
                gap: 24,
                flexWrap: 'wrap',
                paddingBottom: 20,
                borderBottom: '1px solid var(--border-subtle)',
              }}
            >
              <div style={{ maxWidth: 680 }}>
                <div className="mono case-muted" style={{ fontSize: 12, color: 'var(--accent-primary)' }}>
                  {bundle.meta.track} · {bundle.meta.generated_at}
                </div>
                <h2 style={{ fontSize: 'var(--text-h2)', fontWeight: 700, marginTop: 8 }}>
                  {bundle.title}
                </h2>
                <p className="case-muted" style={{ marginTop: 8, color: 'var(--text-secondary)' }}>
                  {bundle.subtitle}
                </p>
              </div>

              <div
                className="redline-strip"
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(2, max-content)',
                  gap: 10,
                }}
              >
                {bundle.badges.map((badge) => (
                  <span
                    key={badge.label}
                    className={`redline-chip ${
                      badge.status === 'pass' ? 'is-pass' : 'is-info'
                    }`}
                  >
                    <span className="redline-dot" />
                    <span>{badge.label}</span>
                  </span>
                ))}
              </div>
            </header>

            {/* 4 宫格 KPI 无框竖线数字带（消除盒中套盒） */}
            <div className="kpi-band" style={{ marginBlock: 18 }}>
              {bundle.kpis.map((kpi, idx) => (
                <div key={kpi.label} className="kpi-band-cell" style={{ padding: '18px 20px' }}>
                  <div className="mono case-muted" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                    KPI 0{idx + 1}
                  </div>
                  <div
                    className={`kpi-band-num tabular-nums ${idx < 2 && !isPaperMode ? 'is-accent' : ''}`}
                    style={{ fontSize: 30, marginTop: 4 }}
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

            {/* 对比矩阵 + 核查发现 + 原文锚点证据抽屉 */}
            <div className="grid-12" style={{ alignItems: 'start' }}>
              <div className="col-span-7" style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
                <div
                  className="case-subpanel"
                  style={{
                    padding: 18,
                    borderRadius: 'var(--radius-lg)',
                    border: '1px solid var(--border-subtle)',
                    backgroundColor: 'var(--bg-canvas)',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 12 }}>
                    <strong style={{ fontSize: 14 }}>01 // 数据对比矩阵</strong>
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
                              <td
                                key={cIdx}
                                style={cIdx === 0 ? { fontWeight: 600, color: 'inherit' } : undefined}
                              >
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
                    padding: 18,
                    borderRadius: 'var(--radius-lg)',
                    border: '1px solid var(--border-subtle)',
                    backgroundColor: 'var(--bg-canvas)',
                  }}
                >
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 12,
                      flexWrap: 'wrap',
                      marginBottom: 12,
                    }}
                  >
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
                          className={`filter-pill ${
                            statusFilter === tab.id ? 'is-active' : ''
                          }`}
                          style={{ padding: '4px 12px', fontSize: 12 }}
                          onClick={() => setStatusFilter(tab.id)}
                        >
                          {tab.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {filteredFindings.map((item) => (
                      <div
                        key={item.id}
                        className="case-subpanel"
                        style={{
                          padding: 12,
                          borderRadius: 'var(--radius-md)',
                          border: '1px solid var(--border-subtle)',
                          backgroundColor: 'var(--bg-surface)',
                        }}
                      >
                        <div
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'space-between',
                            gap: 10,
                            flexWrap: 'wrap',
                          }}
                        >
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                            <span className="badge badge-accent">{item.id}</span>
                            <span className="mono case-muted" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                              {item.category}
                            </span>
                            <strong style={{ fontSize: 13 }}>{item.title}</strong>
                          </div>

                          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                            <span className="mono" style={{ fontSize: 11, color: 'var(--accent-amber)' }}>
                              {item.metric}
                            </span>
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm no-print"
                              style={{ height: 26, padding: '0 9px' }}
                              onClick={() => handleJumpToAnchor(item.anchor_id)}
                            >
                              定位 {item.anchor_id}
                            </button>
                          </div>
                        </div>

                        <p
                          className="case-muted"
                          style={{ fontSize: 12.5, color: 'var(--text-secondary)', marginTop: 6 }}
                        >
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
                    padding: 18,
                    borderRadius: 'var(--radius-lg)',
                    border: '1px solid var(--border-subtle)',
                    backgroundColor: 'var(--bg-canvas)',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 12 }}>
                    <strong style={{ fontSize: 14 }}>03 // 原文锚点证据抽屉</strong>
                    <span className="mono case-muted" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                      AUDIT TRACE
                    </span>
                  </div>

                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {bundle.audit_trace.map((trace) => {
                      const isOpen = Boolean(openIds[trace.id]);
                      return (
                        <details
                          key={trace.id}
                          id={`trace-${trace.id}`}
                          open={isOpen}
                          onToggle={(e) => {
                            const nextOpen = (e.currentTarget as HTMLDetailsElement).open;
                            setOpenIds((prev) => ({ ...prev, [trace.id]: nextOpen }));
                          }}
                          className={`trace-drawer case-subpanel ${
                            highlightedId === trace.id ? 'is-highlighted' : ''
                          }`}
                        >
                          <summary>
                            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                              <span className="badge badge-accent">{trace.anchor}</span>
                              <span style={{ fontSize: 12.5 }}>{trace.source}</span>
                            </div>
                            <ChevronDown size={15} />
                          </summary>

                          <div className="trace-drawer-body">
                            <blockquote className="trace-quote">{trace.quote}</blockquote>
                            <div className="case-muted" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                              核验结论：{trace.note}
                            </div>
                          </div>
                        </details>
                      );
                    })}
                  </div>
                </div>
              </div>
            </div>

            <footer
              className="case-muted"
              style={{
                marginTop: 20,
                paddingTop: 14,
                borderTop: '1px solid var(--border-subtle)',
                display: 'flex',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: 12,
                fontSize: 12,
                color: 'var(--text-muted)',
              }}
            >
              <span>{bundle.outline_markdown}</span>
              <span className="mono">1700px PC Showcase × @media print A4</span>
            </footer>
          </article>
        </div>
      </section>
    </div>
  );
}
