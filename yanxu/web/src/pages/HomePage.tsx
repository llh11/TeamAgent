import { useEffect } from 'react';
import { useLocation } from 'react-router-dom';
import { ScrollScrubStatement } from '@/components/primitives/ScrollScrubStatement';
import { CaseCardSection } from '@/components/sections/CaseCardSection';
import { ClosingContactSection } from '@/components/sections/ClosingContactSection';
import { HeroSection } from '@/components/sections/HeroSection';
import { OverviewSection } from '@/components/sections/OverviewSection';
import { ShowcaseSection } from '@/components/sections/ShowcaseSection';
import { siteData } from '@/data/siteData';

/**
 * 首页总览（完整叙事）：
 * 00 Hero → 宣言擦亮 → 02 端云架构与实时指标推演 → 03 一页案例卡
 * → 04 科研技能包矩阵 B01–B06 → 05 战队与致谢收尾。
 */
export function HomePage() {
  const location = useLocation();

  useEffect(() => {
    if (!location.hash) return;
    let id = decodeURIComponent(location.hash.slice(1));
    if (!id) return;
    if (id === 'research-capabilities') id = 'overview';
    if (id === 'demo') {
      window.location.assign('/demo');
      return;
    }
    window.requestAnimationFrame(() => {
      document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  }, [location.hash]);

  return (
    <>
      <HeroSection />
      <ScrollScrubStatement segments={siteData.scrubStatement} eyebrow="OUR THESIS // 我们的主张" />
      <OverviewSection />
      <CaseCardSection />
      <ShowcaseSection />
      <ClosingContactSection />
    </>
  );
}
