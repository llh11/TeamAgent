import { useAnimatedNumber } from '@/hooks/useAnimatedNumber';

interface InstrumentDialProps {
  label: string;
  value: string;
  percent: number;
  subtext: string;
  tone?: 'cyan' | 'emerald' | 'amber' | 'indigo';
}

const TONE_COLOR_MAP: Record<NonNullable<InstrumentDialProps['tone']>, string> = {
  cyan: 'var(--accent-primary)',
  emerald: 'var(--accent-secondary)',
  amber: 'var(--accent-amber)',
  indigo: 'var(--accent-indigo)',
};

const TICKS = Array.from({ length: 19 }, (_, idx) => {
  const angleDeg = -135 + (idx / 18) * 270;
  const rad = ((angleDeg - 90) * Math.PI) / 180;
  const rInner = idx % 3 === 0 ? 40 : 43;
  const rOuter = 47;
  return {
    x1: 60 + Math.cos(rad) * rInner,
    y1: 58 + Math.sin(rad) * rInner,
    x2: 60 + Math.cos(rad) * rOuter,
    y2: 58 + Math.sin(rad) * rOuter,
    major: idx % 3 === 0,
  };
});

/**
 * InstrumentDial 270° 机械细线刻度表盘（借鉴 React Bits Pro Instrument Dial，纯 SVG + RAF）
 */
export function InstrumentDial({
  label,
  value,
  percent,
  subtext,
  tone = 'cyan',
}: InstrumentDialProps) {
  const clamped = Math.max(0, Math.min(100, percent));
  const animatedPercent = useAnimatedNumber(clamped, 480);

  const radius = 34;
  const arcSpan = 270;
  const totalCircumference = 2 * Math.PI * radius;
  const arcLength = totalCircumference * (arcSpan / 360);
  const dashOffset = arcLength * (1 - animatedPercent / 100);

  const pointerDeg = -135 + (animatedPercent / 100) * 270;
  const pointerRad = ((pointerDeg - 90) * Math.PI) / 180;
  const px = 60 + Math.cos(pointerRad) * 29;
  const py = 58 + Math.sin(pointerRad) * 29;
  const strokeColor = TONE_COLOR_MAP[tone];

  return (
    <div className="dial-card">
      <div className="dial-svg-wrap">
        <svg viewBox="0 0 120 100" width="120" height="100" aria-hidden="true">
          {TICKS.map((t, i) => (
            <line
              key={i}
              x1={t.x1}
              y1={t.y1}
              x2={t.x2}
              y2={t.y2}
              stroke="var(--border-strong)"
              strokeWidth={t.major ? 1.5 : 0.9}
              strokeLinecap="round"
            />
          ))}

          <circle
            cx="60"
            cy="58"
            r={radius}
            fill="none"
            stroke="var(--border-subtle)"
            strokeWidth="4.5"
            strokeDasharray={`${arcLength} ${totalCircumference}`}
            strokeLinecap="round"
            transform="rotate(135 60 58)"
          />

          <circle
            cx="60"
            cy="58"
            r={radius}
            fill="none"
            stroke={strokeColor}
            strokeWidth="4.5"
            strokeDasharray={`${arcLength} ${totalCircumference}`}
            strokeDashoffset={dashOffset}
            strokeLinecap="round"
            transform="rotate(135 60 58)"
          />

          <line
            x1="60"
            y1="58"
            x2={px}
            y2={py}
            stroke={strokeColor}
            strokeWidth="1.8"
            strokeLinecap="round"
          />
          <circle cx="60" cy="58" r="3" fill={strokeColor} />
        </svg>

        <span className="dial-center-value tabular-nums">{value}</span>
      </div>

      <div className="dial-label">{label}</div>
      <div className="dial-sub">{subtext}</div>
    </div>
  );
}
