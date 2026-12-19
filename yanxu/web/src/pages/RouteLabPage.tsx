import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowUpRight, Columns3, Moon, RefreshCw, Sparkles, Sun, Zap } from 'lucide-react';
import { AmbientCanvas } from '@/components/primitives/AmbientCanvas';
import { CipherReveal } from '@/components/primitives/CipherReveal';
import { InstrumentDial } from '@/components/primitives/InstrumentDial';
import { MagneticButton } from '@/components/primitives/MagneticButton';
import { RadarPanel } from '@/components/primitives/RadarPanel';
import { SplitLineHeading } from '@/components/primitives/SplitLineHeading';
import { SpotlightCard } from '@/components/primitives/SpotlightCard';
import { MetricCounter } from '@/components/ui/MetricCounter';
import { useFoundation } from '@/context/FoundationContext';
import { siteData } from '@/data/siteData';
import { APP_ROUTES } from '@/router/routes';

const TOKEN_SWATCHES = [
  { name: '--bg-canvas', label: '深海夜空底' },
  { name: '--bg-surface', label: '玻璃卡片层' },
  { name: '--bg-elevated', label: '抬升控件层' },
  { name: '--accent-primary', label: '轨道青蓝' },
  { name: '--accent-secondary', label: '翡翠合规绿' },
  { name: '--accent-amber', label: '琥珀高光' },
  { name: '--accent-indigo', label: '协同紫蓝' },
  { name: '--closing-bg', label: '反色收尾底' },
];

export function RouteLabPage() {
  const {
    theme,
    setTheme,
    toggleDarkHour,
    ambientMode,
    setAmbientMode,
    showGridOverlay,
    toggleGridOverlay,
    pushToast,
  } = useFoundation();

  const [viewportWidth, setViewportWidth] = useState<number>(() =>
    typeof window !== 'undefined' ? window.innerWidth : 1700,
  );
  const [replayKey, setReplayKey] = useState(0);
  const [sandboxMetric, setSandboxMetric] = useState(280);

  useEffect(() => {
    const onResize = () => setViewportWidth(window.innerWidth);
    window.addEventListener('resize', onResize, { passive: true });
    return () => window.removeEventListener('resize', onResize);
  }, []);

  const firstShowcasePath = `/showcase/${siteData.showcase.items[0]?.slug ?? ''}`;

  return (
    <div className="page-enter">
      <section className="page-hero-compact">
        <div className="container">
          <div>
            <span className="eyebrow-tag">
              <span className="eyebrow-dot" />
              ROUTE // /LAB · 底层架构与视觉检视台
            </span>
          </div>
          <h1 className="section-title">路由拓扑、1700px 标尺与原语沙盒</h1>
          <p className="section-lead" style={{ marginTop: 12 }}>
            用于核对 PC 版心对齐、快速切换皮肤与背景氛围，并集中预览本底座吸收的 React Bits
            交互原语。后续拿到正式视觉参考后，可在此直接核验样式映射效果。
          </p>

          <div className="ruler-bar" style={{ marginTop: 24 }}>
            <span>CONTAINER MAX-WIDTH: 1700px · GUTTER: clamp(24px, 3vw, 48px)</span>
            <span>
              当前视口宽度：{viewportWidth}px（
              {viewportWidth >= 1796 ? '已锁定 1700px 满版心' : '自适应左右安全留白收缩中'}
              ）
            </span>
          </div>
        </div>
      </section>

      <section className="section-block">
        <div className="container">
          <div className="grid-12">
            {/* 左侧 6 列：全局皮肤 / 氛围 / 网格控制台 + Design Tokens 色板 */}
            <div className="col-span-6" style={{ display: 'flex', flexDirection: 'column', gap: 24 }}>
              <SpotlightCard className="lab-panel">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <h2 style={{ fontSize: 'var(--text-h3)', fontWeight: 600 }}>
                    实时外观与版心控制器
                  </h2>
                  <span className="badge badge-accent">{theme}</span>
                </div>

                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
                  <button
                    type="button"
                    className={`btn btn-sm ${
                      theme === 'deep-space' ? 'btn-primary' : 'btn-secondary'
                    }`}
                    onClick={() => setTheme('deep-space')}
                  >
                    <Moon size={14} />
                    <span>深海极蓝（Deep Space）</span>
                  </button>

                  <button
                    type="button"
                    className={`btn btn-sm ${
                      theme === 'dark-hour' ? 'btn-primary' : 'btn-secondary'
                    }`}
                    onClick={toggleDarkHour}
                  >
                    <Zap size={14} />
                    <span>影时间超频（Dark Hour）</span>
                  </button>

                  <button
                    type="button"
                    className={`btn btn-sm ${
                      theme === 'editorial-light' ? 'btn-primary' : 'btn-secondary'
                    }`}
                    onClick={() => setTheme('editorial-light')}
                  >
                    <Sun size={14} />
                    <span>学术白底（Light）</span>
                  </button>

                  <button
                    type="button"
                    className={`btn btn-sm ${showGridOverlay ? 'btn-primary' : 'btn-secondary'}`}
                    onClick={toggleGridOverlay}
                  >
                    <Columns3 size={14} />
                    <span>{showGridOverlay ? '关闭 12 列网格' : '开启 1700px 12 列网格'}</span>
                  </button>
                </div>

                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center' }}>
                  <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>
                    氛围背景模式：
                  </span>
                  <button
                    type="button"
                    className={`filter-pill ${ambientMode === 'flow-wave' ? 'is-active' : ''}`}
                    onClick={() => setAmbientMode('flow-wave')}
                  >
                    <Sparkles size={13} style={{ display: 'inline', marginRight: 6 }} />
                    流体光带 Flow Wave
                  </button>
                  <button
                    type="button"
                    className={`filter-pill ${ambientMode === 'dot-matrix' ? 'is-active' : ''}`}
                    onClick={() => setAmbientMode('dot-matrix')}
                  >
                    交互点阵 Dot Matrix
                  </button>
                </div>

                <div
                  style={{
                    position: 'relative',
                    height: 180,
                    borderRadius: 'var(--radius-md)',
                    border: '1px solid var(--border-subtle)',
                    overflow: 'hidden',
                    backgroundColor: 'var(--bg-canvas)',
                  }}
                >
                  <AmbientCanvas />
                  <div
                    style={{
                      position: 'relative',
                      zIndex: 2,
                      padding: 16,
                      fontSize: 12,
                      color: 'var(--text-secondary)',
                    }}
                  >
                    氛围画布实时预览（移动鼠标可感知交互偏置）
                  </div>
                </div>
              </SpotlightCard>

              <SpotlightCard className="lab-panel">
                <h2 style={{ fontSize: 'var(--text-h3)', fontWeight: 600 }}>
                  Design Tokens 色彩变量槽位
                </h2>
                <p style={{ fontSize: 'var(--text-sm)', color: 'var(--text-secondary)' }}>
                  全部定义在 <code>src/styles/tokens.css</code>，预留{' '}
                  <code>VISUAL_REFERENCE_THEME_SLOT</code> 用于导入新视觉参考。
                </p>

                <div className="token-swatch-grid">
                  {TOKEN_SWATCHES.map((swatch) => (
                    <div key={swatch.name} className="token-swatch">
                      <div
                        className="swatch-preview"
                        style={{ backgroundColor: `var(${swatch.name})` }}
                      />
                      <strong style={{ fontSize: 12 }}>{swatch.label}</strong>
                      <code style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                        {swatch.name}
                      </code>
                    </div>
                  ))}
                </div>
              </SpotlightCard>
            </div>

            {/* 右侧 6 列：站内路由拓扑 + 交互原语沙盒 */}
            <div className="col-span-6" style={{ display: 'flex', flexDirection: 'column', gap: 24 }}>
              <SpotlightCard className="lab-panel">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <h2 style={{ fontSize: 'var(--text-h3)', fontWeight: 600 }}>
                    站内路由拓扑地图（routes.ts）
                  </h2>
                  <span className="badge">{APP_ROUTES.length} 条已注册路线</span>
                </div>

                <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                  {APP_ROUTES.map((route) => {
                    const target = route.path.includes(':') ? firstShowcasePath : route.path;
                    return (
                      <Link key={route.path} to={target} className="route-map-card">
                        <div>
                          <div className="mono" style={{ fontSize: 12, color: 'var(--accent-primary)' }}>
                            {route.code} · {route.path}
                          </div>
                          <strong style={{ display: 'block', marginTop: 4 }}>{route.title}</strong>
                          <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-secondary)' }}>
                            {route.description}
                          </span>
                        </div>
                        <ArrowUpRight size={18} color="var(--text-secondary)" />
                      </Link>
                    );
                  })}
                </div>
              </SpotlightCard>

              <SpotlightCard className="lab-panel">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <h2 style={{ fontSize: 'var(--text-h3)', fontWeight: 600 }}>
                    交互原语快速测试沙盒
                  </h2>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => setReplayKey((k) => k + 1)}
                  >
                    <RefreshCw size={13} />
                    <span>重播遮罩标题</span>
                  </button>
                </div>

                <div
                  style={{
                    padding: 20,
                    borderRadius: 'var(--radius-md)',
                    border: '1px solid var(--border-subtle)',
                    backgroundColor: 'var(--bg-canvas)',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 12,
                  }}
                >
                  <div className="mono" style={{ fontSize: 12, color: 'var(--accent-primary)' }}>
                    <CipherReveal key={`cipher-${replayKey}`} text="CIPHER_REVEAL // ZERO HALLUCINATION" />
                  </div>
                  <SplitLineHeading
                    key={replayKey}
                    as="h3"
                    lines={['Masked Split-Line 逐行遮罩动效', '随时可挂载至任意新页面']}
                    className="bento-title"
                  />
                </div>

                <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap' }}>
                  <MagneticButton
                    className="btn btn-primary"
                    onClick={() => {
                      const next = Math.floor(68 + Math.random() * 32);
                      setSandboxMetric(next);
                      pushToast(`已触发磁吸交互、RAF 插值与机械表盘同步：${next}%`);
                    }}
                  >
                    <span>悬停磁吸 &amp; 随机波动指标</span>
                  </MagneticButton>

                  <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-muted)' }}>
                    支持键盘 Focus 与减弱动效降级
                  </span>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14, alignItems: 'center' }}>
                  <RadarPanel
                    labels={['脱敏', '零假引', '精算', '溯源', '复现']}
                    scores={[100, sandboxMetric, 98, 95, 96]}
                    activeIndex={1}
                  />
                  <InstrumentDial
                    label="SVG 机械刻度表盘"
                    value={`${Math.min(100, sandboxMetric)}%`}
                    percent={Math.min(100, sandboxMetric)}
                    subtext="270° 阻尼指针联动"
                    tone="cyan"
                  />
                </div>
                <MetricCounter
                  value={sandboxMetric}
                  prefix="+"
                  suffix="%"
                  label="交互原语 RAF 插值演示值"
                  deltaNote="点击上方磁吸按钮实时波动"
                />
              </SpotlightCard>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
