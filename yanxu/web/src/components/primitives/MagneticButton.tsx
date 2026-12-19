import { useRef, useState, type MouseEventHandler, type ReactNode } from 'react';
import { Link } from 'react-router-dom';

interface MagneticButtonProps {
  children: ReactNode;
  className?: string;
  to?: string;
  href?: string;
  type?: 'button' | 'submit' | 'reset';
  onClick?: MouseEventHandler<HTMLElement>;
  strength?: number;
  ariaLabel?: string;
}

/**
 * MagneticButton 磁吸交互按钮原语
 * 支持渲染为站内 Link、外部锚点 a 或原生 button
 */
export function MagneticButton({
  children,
  className = 'btn btn-primary',
  to,
  href,
  type = 'button',
  onClick,
  strength = 0.22,
  ariaLabel,
}: MagneticButtonProps) {
  const wrapRef = useRef<HTMLSpanElement | null>(null);
  const [offset, setOffset] = useState({ x: 0, y: 0 });

  const handleMouseMove = (event: React.MouseEvent<HTMLSpanElement>) => {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const el = wrapRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const dx = (event.clientX - (rect.left + rect.width / 2)) * strength;
    const dy = (event.clientY - (rect.top + rect.height / 2)) * strength;
    setOffset({
      x: Math.max(-10, Math.min(10, dx)),
      y: Math.max(-8, Math.min(8, dy)),
    });
  };

  const resetOffset = () => setOffset({ x: 0, y: 0 });

  const content = to ? (
    <Link to={to} className={className} onClick={onClick} aria-label={ariaLabel}>
      {children}
    </Link>
  ) : href ? (
    <a href={href} className={className} onClick={onClick} aria-label={ariaLabel}>
      {children}
    </a>
  ) : (
    <button type={type} className={className} onClick={onClick} aria-label={ariaLabel}>
      {children}
    </button>
  );

  return (
    <span
      ref={wrapRef}
      className="magnetic-wrap"
      onMouseMove={handleMouseMove}
      onMouseLeave={resetOffset}
      style={{
        transform: `translate3d(${offset.x}px, ${offset.y}px, 0)`,
      }}
    >
      {content}
    </span>
  );
}
