import { smoothScrollToSectionId } from '@/components/layout/ScrollManager';
import { useFoundation } from '@/context/FoundationContext';
import type { SectionId } from '@/types/site';

const RAIL_ITEMS: { id: SectionId; code: string; label: string }[] = [
  { id: 'hero', code: '00', label: '00 HERO' },
  { id: 'demo', code: '01', label: '01 DEMO' },
  { id: 'overview', code: '02', label: '02 ARCH' },
  { id: 'case-card', code: '03', label: '03 CARD' },
  { id: 'showcase', code: '04', label: '04 PLUGINS' },
  { id: 'contact', code: '05', label: '05 CONTACT' },
];

/**
 * 固定在右侧视口边缘的悬浮垂直章节标尺（挂载于 AppShell 根层，不受 page-enter 影响）
 */
export function SectionRail() {
  const { activeSection, setActiveSection } = useFoundation();

  const jumpTo = (id: SectionId) => {
    setActiveSection(id);
    smoothScrollToSectionId(id);
  };

  return (
    <aside className="section-rail" aria-label="页面章节快捷标尺">
      {RAIL_ITEMS.map((item) => (
        <button
          key={item.id}
          type="button"
          className={`rail-item ${activeSection === item.id ? 'is-active' : ''}`}
          onClick={() => jumpTo(item.id)}
          aria-label={`跳转到 ${item.label}`}
        >
          <span className="rail-label">{item.label}</span>
          <span className="rail-code">{item.code}</span>
          <span className="rail-tick" />
        </button>
      ))}
    </aside>
  );
}
