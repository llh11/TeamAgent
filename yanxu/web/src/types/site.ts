export type ThemeMode = 'deep-space' | 'dark-hour' | 'editorial-light';

export type AmbientMode = 'flow-wave' | 'dot-matrix';

export type SectionId = 'hero' | 'demo' | 'overview' | 'case-card' | 'showcase' | 'contact';

export type ResearchScene = 'compare' | 'private' | 'audit';

export type DemoTabId = 'compare' | 'private' | 'audit' | 'b01' | 'embed';

export interface DemoPresetSlot {
  id: string;
  label: string;
  url: string;
  badge: string;
  description: string;
}

export interface RouteMeta {
  path: string;
  title: string;
  code: string;
  description: string;
  showInNav: boolean;
}

export interface HomeSectionMeta {
  id: SectionId;
  code: string;
  label: string;
}

export interface RedlineBadge {
  label: string;
  status: 'pass' | 'info';
}

export interface HeroStageSlide {
  id: string;
  tabLabel: string;
  slotTitle: string;
  slotHint: string;
  progress: number;
  nodes: { label: string; value: string }[];
}

export interface OverviewDialItem {
  label: string;
  value: string;
  percent: number;
  subtext: string;
  tone: 'cyan' | 'emerald' | 'amber' | 'indigo';
}

export interface OverviewKpi {
  id: string;
  label: string;
  baseValue: number;
  suffix: string;
  prefix?: string;
  decimals?: number;
  deltaNote: string;
}

export interface OverviewDimension {
  id: string;
  index: string;
  title: string;
  subtitle: string;
  summary: string;
  previewBars: { label: string; score: number }[];
  radarScores: number[];
  dials: OverviewDialItem[];
  telemetryChips: { label: string; value: string }[];
  kpis: OverviewKpi[];
}

export type ShowcaseCategory =
  | '全部'
  | '核心 P0'
  | '隐私端侧'
  | '科研精算'
  | '游园吸睛 P1';

export interface ShowcaseItem {
  slug: string;
  index: string;
  title: string;
  category: Exclude<ShowcaseCategory, '全部'>;
  span: 'wide' | 'normal';
  year: string;
  role: string;
  summary: string;
  architectureNote: string;
  tags: string[];
  metrics: { label: string; value: string }[];
  highlights: string[];
}

export interface FlowingCapability {
  index: string;
  title: string;
  description: string;
  tags: string[];
  targetPath: string;
}

export interface TeamMember {
  name: string;
  role: string;
  scope: string;
}

export interface ContactChannel {
  id: string;
  label: string;
  value: string;
  hint: string;
  actionLabel: string;
}

export interface ArchLayerDetail {
  id: string;
  code: string;
  title: string;
  subtitle: string;
  tone: 'emerald' | 'cyan' | 'indigo' | 'amber';
  summary: string;
  specs: { label: string; value: string }[];
  guarantees: string[];
  relatedSlug: string;
}

export interface CaseBundleData {
  title: string;
  subtitle: string;
  meta: {
    project: string;
    track: string;
    generated_at: string;
  };
  badges: { label: string; status: 'pass' | 'info' | 'warn' | 'fail' }[];
  kpis: {
    label: string;
    value: string;
    subtext: string;
    tone: 'cyan' | 'emerald' | 'amber' | 'indigo';
  }[];
  matrix: {
    columns: string[];
    rows: string[][];
  };
  findings: {
    id: string;
    title: string;
    status: 'pass' | 'warn' | 'info';
    category: string;
    metric: string;
    summary: string;
    anchor_id: string;
  }[];
  audit_trace: {
    id: string;
    anchor: string;
    source: string;
    quote: string;
    status: 'pass' | 'warn' | 'info';
    note: string;
  }[];
  outline_markdown: string;
}

export interface SiteConfig {
  brand: {
    name: string;
    shortCode: string;
    tagline: string;
    wordmark: string;
    copyright: string;
  };
  hero: {
    eyebrow: string;
    cipherTag: string;
    titleLines: string[];
    description: string;
    redlines: RedlineBadge[];
    primaryCta: string;
    secondaryCta: string;
    metaStrip: { label: string; value: string }[];
    stageSlides: HeroStageSlide[];
  };
  scrubStatement: string[];
  overview: {
    eyebrow: string;
    title: string;
    lead: string;
    dimensions: OverviewDimension[];
  };
  showcase: {
    eyebrow: string;
    title: string;
    lead: string;
    categories: ShowcaseCategory[];
    items: ShowcaseItem[];
    flowingCapabilities: FlowingCapability[];
  };
  closing: {
    eyebrow: string;
    title: string;
    subtitle: string;
    primaryEmail: string;
    teamMembers: TeamMember[];
    channels: ContactChannel[];
    availabilityNote: string;
  };
}
