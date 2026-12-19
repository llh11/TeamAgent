import { Link, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, ArrowRight, CheckCircle2, Play } from 'lucide-react';
import { SpotlightCard } from '@/components/primitives/SpotlightCard';
import { PluginVisualPreview } from '@/components/ui/PluginVisualPreview';
import { PluginLab } from '@/components/labs/PluginLab';
import { useFoundation } from '@/context/FoundationContext';
import { getPluginGuide } from '@/data/pluginGuides';
import { siteData } from '@/data/siteData';

/**
 * 新手友好的科研插件使用指南详情页（完全消除开发术语与重复编号）
 */
export function ProjectDetailPage() {
  const { slug } = useParams<{ slug: string }>();
  const navigate = useNavigate();
  const { setActiveDemoTab } = useFoundation();
  const { items } = siteData.showcase;
  const currentIndex = items.findIndex((item) => item.slug === slug);
  const item = currentIndex >= 0 ? items[currentIndex] : undefined;

  if (!item) {
    return (
      <div className="not-found-wrap page-enter">
        <span className="badge">未找到该插件</span>
        <h1 className="section-title">找不到对应的科研插件说明页</h1>
        <p style={{ color: 'var(--text-secondary)' }}>
          请返回插件库选择需要查看与试用的功能模块。
        </p>
        <Link to="/showcase" className="btn btn-primary">
          返回插件库列表
        </Link>
      </div>
    );
  }

  const guide = getPluginGuide(item.slug);
  const prevItem = items[(currentIndex - 1 + items.length) % items.length];
  const nextItem = items[(currentIndex + 1) % items.length];

  const handleGoTry = () => {
    setActiveDemoTab(guide.targetTab);
    navigate('/#demo');
  };

  return (
    <div className="page-enter">
      <section className="page-hero-compact">
        <div className="container">
          <div style={{ display: 'flex', gap: 10, marginBottom: 20, flexWrap: 'wrap' }}>
            <Link to="/showcase" className="btn btn-ghost btn-sm">
              <ArrowLeft size={14} />
              <span>返回插件库</span>
            </Link>
            <Link to="/#showcase" className="btn btn-ghost btn-sm">
              <span>回到首页插件区</span>
            </Link>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <span className="eyebrow-tag">
              <span className="eyebrow-dot" />
              {item.index} · {item.category}
            </span>
            <span className="badge">{guide.plainTitle}</span>
            <span className="badge">{item.role}</span>
          </div>

          <h1 className="section-title" style={{ maxWidth: '24ch', marginTop: 14 }}>
            {item.title}
          </h1>
          <p className="section-lead" style={{ marginTop: 12 }}>
            {guide.whatItDoes}
          </p>

          <div style={{ display: 'flex', gap: 12, marginTop: 22, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="btn-skew btn-skew-cyan"
              onClick={handleGoTry}
            >
              <Play size={15} />
              <span>{guide.tryLabel}</span>
            </button>

            <Link to="/card" className="btn-skew btn-skew-outline">
              <span>查看对应一页案例卡</span>
              <ArrowRight size={15} />
            </Link>
          </div>
        </div>
      </section>

      <section className="section-block">
        <div className="container">
          <div className="grid-12" style={{ alignItems: 'stretch' }}>
            {/* 左 7 列：直观原理图解 + 核心效果数据 */}
            <div className="col-span-7">
              <div className="detail-stage-box" style={{ height: '100%' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 12 }}>
                  <span className="badge badge-accent">工作原理示意图</span>
                  <div className="bento-tags">
                    {item.tags.map((tag) => (
                      <span key={tag} className="bento-tag">
                        {tag}
                      </span>
                    ))}
                  </div>
                </div>

                <div
                  style={{
                    height: 210,
                    background: 'var(--bg-canvas)',
                    border: '1px solid var(--border-subtle)',
                    padding: 12,
                  }}
                >
                  <PluginVisualPreview slug={item.slug} />
                </div>

                <p style={{ color: 'var(--text-secondary)', fontSize: 14, lineHeight: 1.7 }}>
                  {item.summary}
                </p>

                <div className="preview-log-grid">
                  {item.metrics.map((metric) => (
                    <div key={metric.label} className="preview-log-chip">
                      <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                        {metric.label}
                      </span>
                      <strong style={{ fontSize: 'var(--text-h3)' }}>{metric.value}</strong>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            {/* 右 5 列：第一次使用 3 步走指南 */}
            <div className="col-span-5">
              <SpotlightCard className="lab-panel" >
                <h2 style={{ fontSize: 'var(--text-h3)', fontWeight: 700 }}>
                  第一次怎么用？（3 步直接上手）
                </h2>
                <p style={{ fontSize: 13.5, color: 'var(--text-secondary)', marginTop: 6 }}>
                  {item.architectureNote}
                </p>

                <div className="plugin-steps-list">
                  {guide.steps.map((st) => (
                    <div key={st.step} className="plugin-step-box">
                      <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)', fontWeight: 700 }}>
                        {st.step} · {st.title}
                      </div>
                      <div style={{ fontSize: 13, color: 'var(--text-secondary)', marginTop: 4, lineHeight: 1.6 }}>
                        {st.desc}
                      </div>
                    </div>
                  ))}
                </div>

                <div style={{ marginTop: 18 }}>
                  <button
                    type="button"
                    className="btn-skew btn-skew-sm btn-skew-cyan"
                    style={{ width: '100%' }}
                    onClick={handleGoTry}
                  >
                    <Play size={14} />
                    <span>{guide.tryLabel}</span>
                  </button>
                </div>
              </SpotlightCard>
            </div>
          </div>

          {/* 确定性安全保障清单 */}
          <div style={{ marginTop: 24 }}>
            <SpotlightCard className="lab-panel">
              <h2 style={{ fontSize: 'var(--text-h3)', fontWeight: 600 }}>
                这个插件帮您守住哪些科研底线？
              </h2>
              <ul style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 14, marginTop: 14 }}>
                {item.highlights.map((hl) => (
                  <li
                    key={hl}
                    style={{
                      display: 'flex',
                      alignItems: 'flex-start',
                      gap: 10,
                      color: 'var(--text-secondary)',
                      fontSize: 13.5,
                    }}
                  >
                    <CheckCircle2
                      size={17}
                      color="var(--accent-secondary)"
                      style={{ marginTop: 2, flexShrink: 0 }}
                    />
                    <span>{hl}</span>
                  </li>
                ))}
              </ul>
            </SpotlightCard>
          </div>

          {/* 可交互实验台：把宣传页承诺的能力真正跑起来（B01 流程 / B05 曲线寻峰 / B06 趣研实验室 / B02–B04 实演入口） */}
          <div style={{ marginTop: 24 }}>
            <PluginLab slug={item.slug} />
          </div>

          {/* 上下篇路由切换（彻底去除重复编号） */}
          <div className="detail-pager">
            <Link to={`/showcase/${prevItem.slug}`} className="detail-pager-card">
              <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                <ArrowLeft size={13} style={{ display: 'inline', verticalAlign: 'middle' }} /> 上一个插件
              </span>
              <strong>{prevItem.title}</strong>
              <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                {getPluginGuide(prevItem.slug).plainTitle}
              </span>
            </Link>

            <Link
              to={`/showcase/${nextItem.slug}`}
              className="detail-pager-card"
              style={{ textAlign: 'right', alignItems: 'flex-end' }}
            >
              <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                下一个插件 <ArrowRight size={13} style={{ display: 'inline', verticalAlign: 'middle' }} />
              </span>
              <strong>{nextItem.title}</strong>
              <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                {getPluginGuide(nextItem.slug).plainTitle}
              </span>
            </Link>
          </div>
        </div>
      </section>
    </div>
  );
}
