import { ArrowDownRight } from 'lucide-react';
import type { HeroStageSlide } from '@/types/site';

interface OrbitalTelemetryHudProps {
  slides: HeroStageSlide[];
  activeSlideId: string;
  onSelectSlide: (id: string) => void;
  onJumpDemo: (slideId: string) => void;
}

const COMPACT_TABS = ['01 文献', '02 隐私', '03 核查'];

const COMPACT_NODES = [
  { x: 86, y: 74, label: 'PAPERS' },
  { x: 294, y: 74, label: 'PRIVACY' },
  { x: 190, y: 244, label: 'REVIEW' },
];

const RADIAL_TICKS = Array.from({ length: 36 }, (_, i) => i * 10);

/**
 * 精密紧凑右边栏科研遥测 HUD（390px 侧栏形态，低 GPU 开销 + 高清读数）
 */
export function OrbitalTelemetryHud({
  slides,
  activeSlideId,
  onSelectSlide,
  onJumpDemo,
}: OrbitalTelemetryHudProps) {
  const activeIndex = Math.max(
    0,
    slides.findIndex((s) => s.id === activeSlideId),
  );
  const activeSlide = slides[activeIndex] ?? slides[0];
  const progress = activeSlide?.progress ?? 100;

  const cx = 190;
  const cy = 148;
  const radius = 50;
  const circumference = 2 * Math.PI * radius;
  const progressOffset = circumference * (1 - Math.min(100, Math.max(0, progress)) / 100);

  return (
    <aside className="hero-hud-stage orbital-sidebar" aria-label="科研工具导航">
      {/* 紧凑 3 键切换条 */}
      <div className="orbital-sidebar-tabs" role="tablist" aria-label="科研工具切换">
        {slides.map((slide, idx) => (
          <button
            key={slide.id}
            type="button"
            role="tab"
            aria-selected={slide.id === activeSlide.id}
            className={`orbital-sidebar-tab ${slide.id === activeSlide.id ? 'is-active' : ''}`}
            onClick={() => onSelectSlide(slide.id)}
          >
            {COMPACT_TABS[idx] ?? slide.tabLabel}
          </button>
        ))}
      </div>

      {/* 紧凑精密轨道仪表盘 SVG（无全屏大渐变旋转，流畅低功耗） */}
      <svg
        className="orbital-sidebar-svg"
        viewBox="0 0 380 286"
        role="img"
        aria-label="科研工作流程图"
      >
        <g stroke="var(--border-strong)" strokeWidth="1.2" fill="none">
          <path d="M 12 30 L 12 10 L 32 10" />
          <path d="M 348 10 L 368 10 L 368 30" />
          <path d="M 12 256 L 12 276 L 32 276" />
          <path d="M 348 276 L 368 276 L 368 256" />
        </g>

        <text
          x="40"
          y="18"
          fill="var(--text-muted)"
          fontSize="9"
          fontFamily="var(--font-mono)"
          letterSpacing="1.2"
        >
          RESEARCH // WORKSPACE
        </text>
        <text
          x="340"
          y="18"
          textAnchor="end"
          fill="var(--accent-primary)"
          fontSize="9"
          fontFamily="var(--font-mono)"
        >
          AI + RESEARCH
        </text>

        <g stroke="var(--border-subtle)" strokeWidth="1" strokeDasharray="3 6">
          <line x1="28" y1={cy} x2="352" y2={cy} />
          <line x1={cx} y1="26" x2={cx} y2="270" />
        </g>

        {/* 单层轻量化缓转刻度环 */}
        <g className="hud-ring-cw" style={{ transformOrigin: `${cx}px ${cy}px` }}>
          <circle
            cx={cx}
            cy={cy}
            r="102"
            fill="none"
            stroke="var(--border-subtle)"
            strokeWidth="1"
            strokeDasharray="4 8"
          />
          {RADIAL_TICKS.map((deg) => {
            const rad = (deg * Math.PI) / 180;
            const major = deg % 30 === 0;
            const r1 = major ? 92 : 96;
            const r2 = 101;
            return (
              <line
                key={deg}
                x1={cx + r1 * Math.cos(rad)}
                y1={cy + r1 * Math.sin(rad)}
                x2={cx + r2 * Math.cos(rad)}
                y2={cy + r2 * Math.sin(rad)}
                stroke={major ? 'var(--accent-primary)' : 'var(--border-strong)'}
                strokeWidth={major ? 1.4 : 0.8}
                strokeOpacity={major ? 0.72 : 0.4}
              />
            );
          })}
        </g>

        {/* 3 个紧凑轨道卫星节点 */}
        {slides.map((slide, idx) => {
          const coord = COMPACT_NODES[idx] ?? COMPACT_NODES[0];
          const isActive = idx === activeIndex;
          return (
            <g
              key={slide.id}
              style={{ cursor: 'pointer' }}
              onClick={() => onSelectSlide(slide.id)}
            >
              <line
                x1={cx}
                y1={cy}
                x2={coord.x}
                y2={coord.y}
                stroke={isActive ? 'var(--accent-primary)' : 'var(--border-subtle)'}
                strokeWidth={isActive ? 2 : 1}
                strokeDasharray={isActive ? undefined : '4 4'}
              />
              <circle
                cx={coord.x}
                cy={coord.y}
                r={isActive ? 26 : 21}
                fill="var(--bg-canvas)"
                stroke={isActive ? 'var(--accent-primary)' : 'var(--border-strong)'}
                strokeWidth={isActive ? 2 : 1}
              />
              <text
                x={coord.x}
                y={coord.y + 3.5}
                textAnchor="middle"
                fill={isActive ? 'var(--accent-primary)' : 'var(--text-secondary)'}
                fontSize="8.8"
                fontFamily="var(--font-scifi)"
                fontWeight="700"
              >
                {coord.label}
              </text>
            </g>
          );
        })}

        {/* 中心反应核 + 动态完整度进度环 */}
        <circle cx={cx} cy={cy} r={radius} fill="none" stroke="var(--border-subtle)" strokeWidth="2.5" />
        <circle
          cx={cx}
          cy={cy}
          r={radius}
          fill="none"
          stroke="var(--accent-primary)"
          strokeWidth="3"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={progressOffset}
          transform={`rotate(-90 ${cx} ${cy})`}
          style={{ transition: 'stroke-dashoffset 520ms var(--ease-swiss)' }}
        />
        <polygon
          points={`${cx},${cy - 40} ${cx + 38},${cy - 18} ${cx + 38},${cy + 18} ${cx},${cy + 40} ${cx - 38},${cy + 18} ${cx - 38},${cy - 18}`}
          fill="var(--bg-canvas)"
          stroke="var(--accent-primary)"
          strokeWidth="2"
        />
        <text
          x={cx}
          y={cy - 10}
          textAnchor="middle"
          fill="var(--accent-primary)"
          fontSize="8"
          fontFamily="var(--font-mono)"
          fontWeight="700"
        >
          RESEARCH
        </text>
        <text
          x={cx}
          y={cy + 14}
          textAnchor="middle"
          fill="var(--text-primary)"
          fontSize="19"
          fontFamily="var(--font-scifi)"
          fontWeight="800"
        >
          AI
        </text>
      </svg>

      {/* 单列紧凑玻璃状态舱 */}
      <div className="orbital-sidebar-card">
        <div className="mono" style={{ fontSize: 10.5, color: 'var(--accent-primary)' }}>
          {activeSlide.tabLabel}
        </div>
        <strong style={{ fontSize: 14, display: 'block', marginTop: 4 }}>
          {activeSlide.slotTitle}
        </strong>
        <div className="mono" style={{ fontSize: 11, color: 'var(--text-secondary)', marginTop: 4 }}>
          {activeSlide.nodes[0]?.value} · {activeSlide.nodes[1]?.value}
        </div>

        <button
          type="button"
          className="btn-skew btn-skew-sm btn-skew-cyan"
          style={{ width: '100%', marginTop: 12 }}
          onClick={() => onJumpDemo(activeSlide.id)}
        >
          <span>打开对应科研工具</span>
          <ArrowDownRight size={14} />
        </button>
      </div>
    </aside>
  );
}
