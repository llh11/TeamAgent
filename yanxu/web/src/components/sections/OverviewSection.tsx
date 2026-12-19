import { useLayoutEffect, useRef, useState } from 'react';
import {
  CheckCircle2,
  Clock3,
  Code2,
  Copy,
  SlidersHorizontal,
  Terminal,
} from 'lucide-react';
import { RadarPanel } from '@/components/primitives/RadarPanel';
import { ASTUDIO_EVIDENCE } from '@/config/astudioEvidence';
import { useFoundation } from '@/context/FoundationContext';
import { siteData } from '@/data/siteData';
import { EASE_ART, EASE_SMOOTH, gsap, prefersReducedMotion } from '@/lib/gsapSetup';

const RADAR_LABELS = ['隐私脱敏', '引文验真', '确定精算', '锚点溯源', '异机复现'];
const RADAR_NOTES = [
  'RTX 3050 Ti 4B + <2s 自动回退正则，原始病历 0 出端',
  'Crossref / arXiv 实名核验，拦截未登记幽灵引文',
  'GRIM 整数均值与 p 值交由纯 Python 确定性重算',
  '[DocID:P页:Para段] 原文坐标与案例卡证据抽屉一一对齐',
  '零 MySQL 与零外网 CDN 依赖，干净环境 4.2 分钟跑通',
];

/**
 * 02 · 后置原理解析层（先展示 Demo，再深入剖析为什么能做到零幻觉与零泄露）
 */
export function OverviewSection() {
  const { overview } = siteData;
  const { pushToast } = useFoundation();
  const [activeDimId, setActiveDimId] = useState(overview.dimensions[0]?.id ?? '');
  const [batchPapers, setBatchPapers] = useState(20);
  const [isEdge4B, setIsEdge4B] = useState(true);
  const [activeVertex, setActiveVertex] = useState(0);
  const [showTraceJson, setShowTraceJson] = useState(false);
  const overviewRef = useRef<HTMLElement | null>(null);

  useLayoutEffect(() => {
    const root = overviewRef.current;
    if (!root || prefersReducedMotion()) return undefined;

    const ctx = gsap.context(() => {
      const tl = gsap.timeline({
        scrollTrigger: {
          trigger: root,
          start: 'top 86%',
          once: true,
        },
      });

      // 02 ARCHITECTURE: 英文大标题竖向抬升 -> 宣言横向展幕 -> 指标与实据慢拍 stagger
      tl.fromTo(
        '.module-en-display',
        { yPercent: 105, scaleY: 1.28, opacity: 0.1, transformOrigin: 'left bottom' },
        { yPercent: 0, scaleY: 1, opacity: 1, duration: 1.25, ease: EASE_ART, clearProps: 'transform' },
        0,
      )
        .from('.module-head-meta', { y: 24, opacity: 0, duration: 0.9, ease: EASE_SMOOTH, clearProps: 'transform' }, 0.18)
        .fromTo(
          '.manifesto-chamfer',
          { clipPath: 'inset(0 100% 0 0)', x: -24, opacity: 0 },
          {
            clipPath: 'inset(0 0% 0 0)',
            x: 0,
            opacity: 1,
            duration: 1.15,
            ease: EASE_ART,
            clearProps: 'clipPath,transform',
          },
          0.32,
        )
        .from(
          '.kpi-band-cell',
          { y: 54, opacity: 0, duration: 1.05, stagger: 0.1, ease: EASE_SMOOTH, clearProps: 'transform' },
          0.48,
        )
        .from(
          '.astudio-evidence-card',
          { y: 52, opacity: 0, duration: 1.05, stagger: 0.11, ease: EASE_SMOOTH, clearProps: 'transform' },
          0.56,
        );

      // 下半区战斗面板独立滞后入场
      const consoleTl = gsap.timeline({
        scrollTrigger: {
          trigger: '.combat-console',
          start: 'top 86%',
          once: true,
        },
      });

      consoleTl
        .from(
          '.combat-stage-tab',
          { y: 34, opacity: 0, duration: 0.9, stagger: 0.09, ease: EASE_SMOOTH, clearProps: 'transform' },
          0,
        )
        .from(
          '.combat-console',
          { y: 48, opacity: 0, duration: 1.15, ease: EASE_ART, clearProps: 'transform' },
          0.12,
        );

      // 五维雷达轻量 GPU 滚动视差
      gsap.fromTo(
        '.combat-radar-parallax',
        { y: 24 },
        {
          y: -24,
          ease: 'none',
          scrollTrigger: {
            trigger: '.combat-console',
            start: 'top bottom',
            end: 'bottom top',
            scrub: 0.9,
          },
        },
      );
    }, overviewRef);

    return () => ctx.revert();
  }, []);

  const handleCopyInit = async () => {
    const cmd = ASTUDIO_EVIDENCE.initRecord.command;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(cmd);
      }
      pushToast(`已复制 AStudio 初始化命令：${cmd}`);
    } catch {
      pushToast(`请手动复制：${cmd}`);
    }
  };

  const activeDim =
    overview.dimensions.find((dim) => dim.id === activeDimId) ??
    overview.dimensions[0];

  const adjustedRadarScores = activeDim.radarScores.map((score, i) => {
    const delta = (batchPapers - 20) * 0.15 + (isEdge4B ? 0 : i === 0 ? -3 : -1);
    return Math.min(100, Math.max(60, Math.round(score - delta)));
  });

  const bandMetrics = [
    { num: '0 篇', label: '虚假文献引文数', sub: 'Crossref / arXiv 双重验真', accent: true },
    { num: '0 次', label: '原始隐私泄露', sub: 'RTX 3050 Ti 4B + 正则兜底', accent: true },
    { num: '0 词', label: '主观定罪禁词', sub: 'RESEARCH_FORBIDDEN 拦截', accent: false },
    {
      num: `${isEdge4B ? (4.2 + (batchPapers - 20) * 0.08).toFixed(1) : (3.6 + (batchPapers - 20) * 0.06).toFixed(1)} min`,
      label: '干净环境异机复现',
      sub: `模拟 ${batchPapers} 篇盲测 · 零 MySQL`,
      accent: false,
    },
  ];

  return (
    <section
      ref={overviewRef}
      id="overview"
      className="section-block section-divider"
      data-section="overview"
    >
      <div className="container" style={{ position: 'relative' }}>
        <div className="module-mega-head">
          <div className="module-en-display" aria-hidden="true">
            ARCHITECTURE
          </div>
          <div className="module-head-meta">
            <span className="chapter-num-line">02 —— EXPLAINER &amp; TELEMETRY</span>
            <span className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              为什么实演台能做到 0 泄露、0 假引文与十分钟复现
            </span>
          </div>
        </div>

        {/* 全幅切角设计宣言面板 */}
        <div className="manifesto-chamfer">
          <h2 className="manifesto-quote">
            “工作再多变，工具不用变 —— 换技能包，内核一行不改。”
          </h2>
          <p
            style={{
              marginTop: 14,
              color: 'var(--text-secondary)',
              fontSize: 'var(--text-base)',
              maxWidth: '64ch',
            }}
          >
            让原始病历留驻端侧 4B 护栏，让长文推理上云配合 Crossref 与纯 Python 精算，把
            0 假引文与 0 隐私泄露固化为可 10 分钟异机复现的工程事实。
          </p>
        </div>

        {/* 无框巨型等宽数字指标带（0.5px 竖线分隔，消灭小卡片堆砌） */}
        <div className="kpi-band" aria-label="核心红线量化指标">
          {bandMetrics.map((m) => (
            <div key={m.label} className="kpi-band-cell">
              <div className={`kpi-band-num tabular-nums ${m.accent ? 'is-accent' : ''}`}>
                {m.num}
              </div>
              <div style={{ fontSize: 'var(--text-sm)', fontWeight: 600, marginTop: 4 }}>
                {m.label}
              </div>
              <div className="mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                {m.sub}
              </div>
            </div>
          ))}
        </div>

        {/* AStudio 原生深度与执行实据面板（对应 HackFlows 评审 25% + Page 7 专属必交项） */}
        <div className="astudio-evidence-panel" aria-label="AStudio 原生深度与执行实据">
          <div className="astudio-evidence-head">
            <div>
              <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)' }}>
                {ASTUDIO_EVIDENCE.badge}
              </div>
              <h3 style={{ fontSize: 'var(--text-h3)', fontWeight: 700, marginTop: 4 }}>
                讯飞 AStudio `/init` 原生执行与 Spark-X2.6 (1M) 轨迹实据槽
              </h3>
              <p style={{ fontSize: 12.5, color: 'var(--text-secondary)', marginTop: 4 }}>
                {ASTUDIO_EVIDENCE.statusNote}
              </p>
            </div>

            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
              <button
                type="button"
                className="demo-tool-btn"
                onClick={handleCopyInit}
              >
                <Copy size={13} />
                <span>复制 /init 命令</span>
              </button>
              <button
                type="button"
                className="demo-tool-btn"
                onClick={() => setShowTraceJson((prev) => !prev)}
                aria-expanded={showTraceJson}
              >
                <Code2 size={13} />
                <span>{showTraceJson ? '收起 JSON 轨迹契约' : '展开 JSON 轨迹契约'}</span>
              </button>
            </div>
          </div>

          <div className="astudio-evidence-grid">
            <div className="astudio-evidence-card">
              <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)', display: 'flex', alignItems: 'center', gap: 6 }}>
                <Terminal size={13} />
                <span>01 // ASTUDIO /INIT 工程实据</span>
              </div>
              <code className="astudio-cmd-code">{ASTUDIO_EVIDENCE.initRecord.command}</code>
              <div style={{ fontSize: 12.5, color: 'var(--text-secondary)', lineHeight: 1.65 }}>
                <div>架构层：{ASTUDIO_EVIDENCE.initRecord.workspace}</div>
                <div style={{ marginTop: 4 }}>技能包：{ASTUDIO_EVIDENCE.initRecord.loadedPacks}</div>
              </div>
            </div>

            <div className="astudio-evidence-card">
              <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)' }}>
                02 // {ASTUDIO_EVIDENCE.sparkTrace.model}
              </div>
              <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                上下文窗口：{ASTUDIO_EVIDENCE.sparkTrace.contextWindow}
              </div>
              <ul className="astudio-trace-list">
                {ASTUDIO_EVIDENCE.sparkTrace.pipeline.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </div>

            <div className="astudio-evidence-card">
              <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)' }}>
                03 // 12/19 24:00 官方必交自检清单
              </div>
              <div className="astudio-checklist">
                {ASTUDIO_EVIDENCE.submissionChecklist.map((item) => (
                  <div key={item.id} className="astudio-check-row">
                    <span className={`demo-status-pill ${item.status === 'ready' ? 'is-pass' : 'is-danger'}`}>
                      {item.status === 'ready' ? <CheckCircle2 size={12} /> : <Clock3 size={12} />}
                      <span>{item.status === 'ready' ? '已就绪' : '待合龙'}</span>
                    </span>
                    <div>
                      <strong style={{ fontSize: 12.5, display: 'block' }}>{item.label}</strong>
                      <span style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>{item.detail}</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          {showTraceJson ? (
            <pre className="astudio-trace-pre" aria-label="AStudio 标准轨迹 JSON 契约">
              <code>{ASTUDIO_EVIDENCE.sparkTrace.jsonPreview}</code>
            </pre>
          ) : null}
        </div>

        {/* P3R 战斗面板级互动区 */}
        <div style={{ marginTop: 34 }}>
          <div className="section-header" style={{ marginBottom: 18 }}>
            <div>
              <h2 className="section-title" style={{ marginTop: 0 }}>
                {overview.title}
              </h2>
            </div>
            <p className="section-lead">{overview.lead}</p>
          </div>

          <div className="combat-stage-tabs" role="tablist" aria-label="架构层级视角">
            {overview.dimensions.map((dim) => (
              <button
                key={dim.id}
                type="button"
                role="tab"
                aria-selected={dim.id === activeDim.id}
                className={`combat-stage-tab ${
                  dim.id === activeDim.id ? 'is-active' : ''
                }`}
                onClick={() => setActiveDimId(dim.id)}
              >
                <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)' }}>
                  STAGE {dim.index}
                </div>
                <strong style={{ display: 'block', fontSize: 14, marginTop: 4 }}>
                  {dim.title.split('（')[0]}
                </strong>
                <span style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                  {dim.subtitle}
                </span>
              </button>
            ))}
          </div>

          <div className="combat-console">
            <div className="grid-12" style={{ alignItems: 'center' }}>
              {/* 左 5 列：五维能力雷达星图 + 硬件与批量推演滑块 */}
              <div className="col-span-5">
                <div className="combat-radar-parallax">
                  <RadarPanel
                    labels={RADAR_LABELS}
                    scores={adjustedRadarScores}
                    activeIndex={activeVertex}
                    onSelectVertex={setActiveVertex}
                  />
                </div>

                <div className="radar-vertex-readout" aria-live="polite">
                  <strong style={{ color: 'var(--accent-primary)' }}>
                    0{activeVertex + 1} {RADAR_LABELS[activeVertex]} · {adjustedRadarScores[activeVertex]} 分：
                  </strong>
                  <span>{RADAR_NOTES[activeVertex]}</span>
                </div>

                <div
                  style={{
                    paddingTop: 14,
                    borderTop: '1px solid var(--border-subtle)',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 12,
                  }}
                >
                  <div className="control-row">
                    <span
                      style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: 8,
                        fontSize: 13,
                        fontWeight: 600,
                      }}
                    >
                      <SlidersHorizontal size={14} color="var(--accent-primary)" />
                      <span>模拟盲测批次：{batchPapers} 篇</span>
                    </span>
                    <div className="mode-toggle-group">
                      <button
                        type="button"
                        className={`mode-toggle-btn ${isEdge4B ? 'is-active' : ''}`}
                        onClick={() => setIsEdge4B(true)}
                      >
                        3050 Ti 4B
                      </button>
                      <button
                        type="button"
                        className={`mode-toggle-btn ${!isEdge4B ? 'is-active' : ''}`}
                        onClick={() => setIsEdge4B(false)}
                      >
                        无 GPU 正则
                      </button>
                    </div>
                  </div>

                  <input
                    type="range"
                    min={5}
                    max={30}
                    step={5}
                    value={batchPapers}
                    onChange={(e) => setBatchPapers(Number(e.target.value))}
                    className="range-slider"
                    aria-label="调整模拟盲测文献篇数"
                  />
                </div>
              </div>

              {/* 右 7 列：P3R 斜切平行四边形高光进度条 + 遥测摘要 */}
              <div
                className="col-span-7"
                style={{ display: 'flex', flexDirection: 'column', gap: 20 }}
              >
                <div>
                  <div className="mono" style={{ fontSize: 11.5, color: 'var(--accent-primary)' }}>
                    {activeDim.index} // {activeDim.subtitle}
                  </div>
                  <h3 style={{ fontSize: 'var(--text-h2)', fontWeight: 700, marginTop: 6 }}>
                    {activeDim.title}
                  </h3>
                  <p style={{ color: 'var(--text-secondary)', marginTop: 8 }}>
                    {activeDim.summary}
                  </p>
                </div>

                <div className="skew-bar-list">
                  {activeDim.previewBars.map((bar, idx) => {
                    const dynamicScore = Math.min(
                      100,
                      Math.max(
                        82,
                        Math.round(
                          bar.score - (batchPapers - 20) * 0.14 - (isEdge4B ? 0 : 1.5),
                        ),
                      ),
                    );
                    const focused = idx % 5 === activeVertex;
                    return (
                      <div
                        key={bar.label}
                        className={`skew-bar-row ${focused ? 'is-focused' : ''}`}
                        onMouseEnter={() => setActiveVertex(idx % 5)}
                        onClick={() => setActiveVertex(idx % 5)}
                      >
                        <div className="preview-bar-head">
                          <span style={{ fontWeight: 500 }}>{bar.label}</span>
                          <span
                            className="mono tabular-nums"
                            style={{ color: 'var(--accent-primary)', fontWeight: 700 }}
                          >
                            {dynamicScore}%
                          </span>
                        </div>
                        <div className="skew-bar-track">
                          <div
                            className="skew-bar-fill"
                            style={{ width: `${dynamicScore}%` }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>

                <div
                  style={{
                    display: 'flex',
                    flexWrap: 'wrap',
                    gap: 24,
                    paddingTop: 14,
                    borderTop: '1px solid var(--border-subtle)',
                  }}
                >
                  {activeDim.telemetryChips.map((chip) => (
                    <div key={chip.label}>
                      <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                        {chip.label}
                      </span>
                      <div style={{ fontSize: 13.5, fontWeight: 700, marginTop: 2 }}>
                        {chip.value}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
