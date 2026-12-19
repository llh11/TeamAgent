import { useFoundation } from '@/context/FoundationContext';

const COLUMNS = Array.from({ length: 12 }, (_, idx) => idx);

/**
 * 1700px 十二列对齐辅助层（不阻挡鼠标点击）
 */
export function GridOverlay() {
  const { showGridOverlay } = useFoundation();

  if (!showGridOverlay) return null;

  return (
    <div className="grid-overlay-backdrop" aria-hidden="true">
      <div className="grid-overlay-ruler">1700px 版心 · 12 列参考栅格</div>
      <div className="container grid-overlay-container">
        <div className="grid-overlay-cols">
          {COLUMNS.map((col) => (
            <div key={col} className="grid-overlay-col" />
          ))}
        </div>
      </div>
    </div>
  );
}
