import { useNavigate } from 'react-router-dom';
import { useFoundation } from '@/context/FoundationContext';
import type { DemoTabId } from '@/types/site';
import { CurveExtractorLab } from './CurveExtractorLab';
import { IgnobelLab } from './IgnobelLab';
import { WorkflowLab } from './WorkflowLab';

const DEMO_BY_SLUG: Record<string, { tab: DemoTabId; title: string; cta: string; desc: string }> = {
  'b02-literature-matrix': {
    tab: 'compare',
    title: 'B02 多文献对比与零幻觉引文核验',
    cta: '运行 B02 实演',
    desc: '在实演 DEMO 中上传或粘贴文献，系统会生成段落锚点、抽取跨文献定量指标，并通过 Crossref / arXiv 逐条核验 DOI，未核实条目不会写入 BibTeX。',
  },
  'b03-edge-cloud-privacy': {
    tab: 'private',
    title: 'B03 端云协同隐私脱敏与隔离改参双测',
    cta: '运行 B03 实演',
    desc: '浏览器先替换常见标识与自定义词，服务端只接收脱敏文本；结果返回后在本机还原，并输出 leaked_count 审计与 Run A/B 单变量改参对比。',
  },
  'b04-forensic-audit': {
    tab: 'audit',
    title: 'B04 顶刊论文数值排雷与中性措辞门禁',
    cta: '运行 B04 实演',
    desc: '对统计段落执行样本量、百分比、GRIM、p 值与表文一致性复算；主观定罪措辞会被强制改写为客观中性表述。',
  },
};

const box: React.CSSProperties = {
  background: 'var(--bg-surface, rgba(12,21,41,.78))',
  border: '1px solid var(--border-subtle, rgba(148,163,184,.18))',
  borderRadius: 16,
  padding: 18,
};
const btn: React.CSSProperties = {
  border: '1px solid var(--accent-primary, #38bdf8)',
  background: 'rgba(56,189,248,.14)',
  color: 'var(--text-primary, #eaf1ff)',
  borderRadius: 9,
  padding: '9px 16px',
  fontSize: 13,
  cursor: 'pointer',
};

export function PluginLab({ slug }: { slug: string }) {
  const { setActiveDemoTab } = useFoundation();
  const navigate = useNavigate();

  if (slug === 'b05-curve-extractor') return <CurveExtractorLab />;
  if (slug === 'b06-ignobel-lab') return <IgnobelLab />;
  if (slug === 'b01-research-workflow') return <WorkflowLab />;

  const cfg = DEMO_BY_SLUG[slug];
  if (!cfg) return null;
  return (
    <div style={box} data-testid={`plugin-lab-${slug}`}>
      <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary, #38bdf8)' }}>INTERACTIVE LAB // {slug.toUpperCase()}</div>
      <strong style={{ display: 'block', fontSize: 16, marginTop: 4 }}>{cfg.title}</strong>
      <p style={{ fontSize: 13.5, color: 'var(--text-secondary, #9fb4d9)', margin: '8px 0 14px', lineHeight: 1.7 }}>{cfg.desc}</p>
      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
        <button type="button" style={btn} onClick={() => { setActiveDemoTab(cfg.tab); navigate('/#demo'); }}>{cfg.cta}</button>
        <a href="/research-b" style={{ ...btn, textDecoration: 'none', display: 'inline-flex', alignItems: 'center' }}>打开完整科研工作台 ↗</a>
        <a href="/card" style={{ ...btn, textDecoration: 'none', display: 'inline-flex', alignItems: 'center' }}>查看一页案例卡 ↗</a>
      </div>
    </div>
  );
}
