import { useMemo } from 'react';

interface RadarPanelProps {
  labels: string[];
  scores: number[];
  activeIndex: number;
  onSelectVertex?: (index: number) => void;
}

/**
 * P3R 风格交互式五边形能力星图（纯 SVG）
 */
export function RadarPanel({
  labels,
  scores,
  activeIndex,
  onSelectVertex,
}: RadarPanelProps) {
  const cx = 170;
  const cy = 152;
  const maxR = 100;

  const pointsForLevel = (ratio: number) =>
    labels
      .map((_, i) => {
        const angle = -Math.PI / 2 + (i * 2 * Math.PI) / labels.length;
        const r = maxR * ratio;
        return `${(cx + Math.cos(angle) * r).toFixed(1)},${(cy + Math.sin(angle) * r).toFixed(1)}`;
      })
      .join(' ');

  const { dataPolygon, vertices } = useMemo(() => {
    const verts = labels.map((label, i) => {
      const score = Math.max(20, Math.min(100, scores[i] ?? 85));
      const angle = -Math.PI / 2 + (i * 2 * Math.PI) / labels.length;
      const r = maxR * (score / 100);
      const lx = cx + Math.cos(angle) * (maxR + 24);
      const ly = cy + Math.sin(angle) * (maxR + 20);
      return {
        x: cx + Math.cos(angle) * r,
        y: cy + Math.sin(angle) * r,
        ox: cx + Math.cos(angle) * maxR,
        oy: cy + Math.sin(angle) * maxR,
        lx,
        ly,
        label,
        score,
      };
    });
    return {
      dataPolygon: verts.map((v) => `${v.x.toFixed(1)},${v.y.toFixed(1)}`).join(' '),
      vertices: verts,
    };
  }, [labels, scores]);

  return (
    <svg viewBox="0 0 340 304" width="100%" height="304" role="img" aria-label="五维可信能力雷达星图">
      <defs>
        <linearGradient id="radarFill" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="var(--accent-primary)" stopOpacity="0.42" />
          <stop offset="100%" stopColor="var(--accent-blue)" stopOpacity="0.18" />
        </linearGradient>
      </defs>

      {[0.25, 0.5, 0.75, 1].map((lvl) => (
        <polygon
          key={lvl}
          points={pointsForLevel(lvl)}
          fill="none"
          stroke="var(--border-subtle)"
          strokeWidth={lvl === 1 ? 1.2 : 0.8}
          strokeDasharray={lvl === 1 ? undefined : '3 4'}
        />
      ))}

      {vertices.map((v, i) => (
        <line
          key={`axis-${i}`}
          x1={cx}
          y1={cy}
          x2={v.ox}
          y2={v.oy}
          stroke="var(--border-subtle)"
          strokeWidth="0.9"
        />
      ))}

      <polygon
        points={dataPolygon}
        fill="url(#radarFill)"
        stroke="var(--accent-primary)"
        strokeWidth="2"
      />

      {vertices.map((v, i) => {
        const isCurrent = i === activeIndex;
        return (
          <g
            key={v.label}
            style={{ cursor: onSelectVertex ? 'pointer' : 'default' }}
            onClick={() => onSelectVertex?.(i)}
          >
            <circle
              cx={v.x}
              cy={v.y}
              r={isCurrent ? 6.5 : 4.2}
              fill={isCurrent ? 'var(--accent-amber)' : 'var(--accent-primary)'}
              stroke="#030917"
              strokeWidth="1.5"
            />
            <text
              x={v.lx}
              y={v.ly}
              textAnchor={
                Math.abs(v.lx - cx) < 12 ? 'middle' : v.lx > cx ? 'start' : 'end'
              }
              dominantBaseline="middle"
              fill={isCurrent ? 'var(--accent-primary)' : 'var(--text-secondary)'}
              fontSize="11.5"
              fontWeight={isCurrent ? 700 : 500}
            >
              {v.label}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
