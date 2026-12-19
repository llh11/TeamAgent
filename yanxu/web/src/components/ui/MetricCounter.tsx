import { SpotlightCard } from '@/components/primitives/SpotlightCard';
import { useAnimatedNumber } from '@/hooks/useAnimatedNumber';

interface MetricCounterProps {
  value: number;
  label: string;
  deltaNote: string;
  prefix?: string;
  suffix?: string;
  decimals?: number;
}

export function MetricCounter({
  value,
  label,
  deltaNote,
  prefix = '',
  suffix = '',
  decimals = 0,
}: MetricCounterProps) {
  const animated = useAnimatedNumber(value);
  const formatted =
    decimals > 0
      ? animated.toFixed(decimals)
      : Math.round(animated).toLocaleString('en-US');

  return (
    <SpotlightCard className="kpi-card">
      <div className="kpi-value tabular-nums">
        {prefix}
        {formatted}
        {suffix}
      </div>
      <div className="kpi-label">{label}</div>
      <div className="kpi-delta">{deltaNote}</div>
    </SpotlightCard>
  );
}
