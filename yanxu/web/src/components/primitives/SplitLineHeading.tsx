import type { CSSProperties } from 'react';

interface SplitLineHeadingProps {
  lines: string[];
  as?: 'h1' | 'h2' | 'h3';
  className?: string;
}

/**
 * Masked Split-Line 逐行遮罩滑入标题（借鉴 React Bits Pro Agency）
 */
export function SplitLineHeading({
  lines,
  as: Tag = 'h1',
  className = '',
}: SplitLineHeadingProps) {
  return (
    <Tag className={className}>
      {lines.map((line, index) => (
        <span key={`${index}-${line}`} className="split-line-wrap">
          <span
            className="split-line-inner"
            style={{ '--line-index': index } as CSSProperties}
          >
            {line}
          </span>
        </span>
      ))}
    </Tag>
  );
}
