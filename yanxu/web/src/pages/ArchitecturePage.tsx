import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, ArrowUpRight, CheckCircle2, ExternalLink } from 'lucide-react';
import { ARCHITECTURE_LAYERS } from '@/data/hackflowsData';

export function ArchitecturePage() {
  const [activeLayerId, setActiveLayerId] = useState(ARCHITECTURE_LAYERS[0]?.id ?? '');
  const activeLayer =
    ARCHITECTURE_LAYERS.find((layer) => layer.id === activeLayerId) ??
    ARCHITECTURE_LAYERS[0];

  return (
    <div className="page-enter">
      <section className="page-hero-compact">
        <div className="container">
          <Link to="/" className="btn btn-ghost btn-sm" style={{ marginBottom: 20 }}>
            <ArrowLeft size={14} />
            <span>返回首页总览</span>
          </Link>

          <div
            style={{
              display: 'flex',
              alignItems: 'flex-end',
              justifyContent: 'space-between',
              gap: 20,
              flexWrap: 'wrap',
            }}
          >
            <div>
              <span className="eyebrow-tag">
                <span className="eyebrow-dot" />
                ROUTE // /ARCHITECTURE · 1200×680 矢量架构图解
              </span>
              <h1 className="section-title">端云协同 × TeamAgent 四层系统架构</h1>
              <p className="section-lead" style={{ marginTop: 12 }}>
                端侧 4B 拦截原始敏感数据，云端 Spark-X2.6 结合 Crossref/arXiv 与纯 Python
                精算完成可信推理，五人经由 MCP 协同门禁直出双模案例卡。
              </p>
            </div>

            <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
              <a
                href="/assets/architecture.svg"
                target="_blank"
                rel="noreferrer"
                className="btn btn-secondary btn-sm"
              >
                <ExternalLink size={14} />
                <span>打开高清原图 SVG</span>
              </a>
              <Link to="/card" className="btn btn-primary btn-sm">
                <span>体验一页案例卡</span>
                <ArrowUpRight size={14} />
              </Link>
            </div>
          </div>
        </div>
      </section>

      <section className="section-block">
        <div className="container" style={{ display: 'flex', flexDirection: 'column', gap: 28 }}>
          {/* 1700px 宽屏矢量架构图舞台 */}
          <div
            className="arch-stage"
            style={{ borderRadius: 4, clipPath: 'var(--chamfer-lg)' }}
          >
            <img
              src="/assets/architecture.svg"
              alt="端云协同 × TeamAgent 零幻觉科研插件底座架构图"
              className="arch-stage-img"
              style={{ borderRadius: 2 }}
            />
          </div>

          {/* 4 层交互选择器（切角 + 顶部高光条） */}
          <div className="combat-stage-tabs" role="tablist" aria-label="架构层级选择">
            {ARCHITECTURE_LAYERS.map((layer) => (
              <button
                key={layer.id}
                type="button"
                role="tab"
                aria-selected={layer.id === activeLayer.id}
                className={`combat-stage-tab ${
                  layer.id === activeLayer.id ? 'is-active' : ''
                }`}
                onClick={() => setActiveLayerId(layer.id)}
              >
                <span className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)' }}>
                  {layer.code}
                </span>
                <strong style={{ display: 'block', fontSize: 'var(--text-base)', marginTop: 4 }}>
                  {layer.title}
                </strong>
                <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-secondary)' }}>
                  {layer.subtitle}
                </span>
              </button>
            ))}
          </div>

          {/* 当前选中层的详细规格与红线保证 */}
          <div className="combat-console">
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 16,
                flexWrap: 'wrap',
              }}
            >
              <div>
                <span className="badge badge-accent">{activeLayer.code}</span>
                <h2 style={{ fontSize: 'var(--text-h2)', fontWeight: 700, marginTop: 10 }}>
                  {activeLayer.title}
                </h2>
              </div>

              <Link
                to={`/showcase/${activeLayer.relatedSlug}`}
                className="btn btn-secondary btn-sm"
              >
                <span>查看对应技能包详情</span>
                <ArrowUpRight size={14} />
              </Link>
            </div>

            <p className="prose-box" style={{ color: 'var(--text-secondary)' }}>
              {activeLayer.summary}
            </p>

            <div className="preview-log-grid">
              {activeLayer.specs.map((spec) => (
                <div key={spec.label} className="preview-log-chip">
                  <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>{spec.label}</span>
                  <strong style={{ fontSize: 'var(--text-sm)' }}>{spec.value}</strong>
                </div>
              ))}
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <strong style={{ fontSize: 'var(--text-sm)' }}>确定性保障与门禁约束</strong>
              {activeLayer.guarantees.map((item) => (
                <div
                  key={item}
                  style={{
                    display: 'flex',
                    alignItems: 'flex-start',
                    gap: 10,
                    fontSize: 'var(--text-sm)',
                    color: 'var(--text-secondary)',
                  }}
                >
                  <CheckCircle2
                    size={16}
                    color="var(--accent-secondary)"
                    style={{ marginTop: 3, flexShrink: 0 }}
                  />
                  <span>{item}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
