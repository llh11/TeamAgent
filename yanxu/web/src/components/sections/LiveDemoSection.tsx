import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { createPortal } from 'react-dom';
import { Link } from 'react-router-dom';
import {
  ArrowDownRight,
  ArrowUpRight,
  CheckCircle2,
  Code2,
  Copy,
  Expand,
  ExternalLink,
  Layers,
  Minimize2,
  PlugZap,
  RefreshCw,
  ScanLine,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Terminal,
  UploadCloud,
} from 'lucide-react';
import { WorkflowLab } from '@/components/labs/WorkflowLab';
import { CustomMountedDemo, DEMO_MOUNT_CONFIG } from '@/config/demoMount';
import { useFoundation } from '@/context/FoundationContext';
import { EASE_ART, EASE_SMOOTH, gsap, prefersReducedMotion } from '@/lib/gsapSetup';
import {
  DEFAULT_ASTUDIO_RECORD,
  DEFAULT_PLUGIN_STATUS,
  executeB02Compare,
  executeB03Private,
  executeB04Audit,
  fetchWorkbenchStatus,
  sceneResultToCaseBundle,
  triggerAstudioInit,
  uploadPluginBundle,
  type B02CompareResponse,
  type B03PrivateResponse,
  type B04AuditResponse,
  type PluginStatusItem,
} from '@/services/researchApi';
import type { DemoTabId } from '@/types/site';

interface LiveDemoSectionProps {
  standalone?: boolean;
}

const MODE_TABS: { id: DemoTabId; kbd: string; label: string }[] = [
  { id: 'compare', kbd: '1', label: '01 文献对比防假引' },
  { id: 'private', kbd: '2', label: '02 隐私脱敏防泄露' },
  { id: 'audit', kbd: '3', label: '03 论文数值排雷' },
  { id: 'b01', kbd: '4', label: '04 插件与复现状态' },
  { id: 'embed', kbd: '5', label: '05 嵌入真实工作台' },
];

const DEFAULT_B03_RUN_A = JSON.stringify(
  { params: { learning_rate: 0.001, epochs: 10 }, metrics: { f1: 0.81, auc: 0.86 } },
  null,
  2,
);

const DEFAULT_B03_RUN_B = JSON.stringify(
  { params: { learning_rate: 0.003, epochs: 10 }, metrics: { f1: 0.87, auc: 0.91 } },
  null,
  2,
);

const B03_DEFAULT_TEXT =
  '受试者张伟在青岛附属医院参与临床科研课题，联系电话 13812345678，联系邮箱 zhangwei@qdhospital.org，内网节点 10.24.8.19，基线模型 F1=0.81。';

const B03_SYN_TEXT =
  '患者：赵子虚（编号 SYN-001，联系电话 13800000001），现于示例市第一合成医院参与队列建模，内部课题代号X 基线 F1=0.81。';

const B04_DEFAULT_PAPER =
  'Total N=100, Group A (n=62), Group B (n=49). Percentage split: 62.5% and 49.0%. Primary scale (N=23): mean=3.45. Secondary index: p=1.25.';

const B04_DEFAULT_DRAFT =
  '该论文存在明显造假与学术不端嫌疑，p值与样本量涉嫌蓄意篡改和伪造数据。';

function sanitizeDemoUrl(raw: string): string | null {
  const trimmed = raw.trim();
  if (!trimmed) return '';
  if (trimmed.startsWith('/') && !trimmed.startsWith('//')) {
    return trimmed;
  }
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      return parsed.toString();
    }
  } catch {
    return null;
  }
  return null;
}

/**
 * 将含有 <<TAG_001>> 的脱敏文本拆分成可视化 Token 节点，支持本地无损还原切换
 */
function renderMaskedTokens(
  maskedText: string,
  tokenMap: Record<string, string>,
  restored: boolean,
) {
  const parts = maskedText.split(/(<<[A-Z0-9_]+>>)/g);
  return parts.map((part, idx) => {
    const orig = tokenMap[part];
    if (orig !== undefined) {
      return (
        <mark
          key={`${idx}-${part}`}
          className={`demo-token ${restored ? 'is-restored' : ''}`}
          title={restored ? `映射占位符：${part}` : `端侧保留原文：${orig}`}
        >
          {restored ? orig : part}
        </mark>
      );
    }
    return <Fragment key={idx}>{part}</Fragment>;
  });
}

/**
 * 01 · 项目本体深度融合科研工作台（B01-B04 双轨实时引擎 × 先展示后讲解核心舞台）
 */
export function LiveDemoSection({ standalone = false }: LiveDemoSectionProps) {
  const {
    activeDemoTab,
    setActiveDemoTab,
    activeSection,
    apiBase,
    setApiBase,
    backendMode,
    setBackendMode,
    setLiveCardBundle,
    pushToast,
  } = useFoundation();

  // 全局连接条与原始 JSON 查看状态
  const [apiDraft, setApiDraft] = useState(apiBase);
  const [showRawJson, setShowRawJson] = useState(false);
  const [showDevControls, setShowDevControls] = useState(false);
  const [plugins, setPlugins] = useState<PluginStatusItem[]>(DEFAULT_PLUGIN_STATUS);
  const [astudioRecord, setAstudioRecord] = useState<Record<string, unknown>>(
    DEFAULT_ASTUDIO_RECORD,
  );
  const [lastLatencyMs, setLastLatencyMs] = useState(4);
  const demoSectionRef = useRef<HTMLElement | null>(null);
  const tabContentRef = useRef<HTMLDivElement | null>(null);
  const didMountTabAnim = useRef(false);

  // GSAP + ScrollTrigger 模块进场：巨型英文大标题先揭开进场 -> 工作台与分栏 Stagger
  useLayoutEffect(() => {
    const root = demoSectionRef.current;
    if (!root || prefersReducedMotion()) return undefined;

    const ctx = gsap.context(() => {
      const tl = gsap.timeline({
        scrollTrigger: standalone
          ? undefined
          : {
              trigger: root,
              start: 'top 86%',
              once: true,
            },
      });

      // 01 WORKBENCH: 巨型英文大标题横向高阻尼冲入 -> 滞后揭示新手条与分栏工作台
      tl.fromTo(
        '.module-en-display',
        {
          x: -72,
          yPercent: 68,
          scaleY: 1.26,
          opacity: 0,
          clipPath: 'inset(0 100% 0 0)',
          transformOrigin: 'left bottom',
        },
        {
          x: 0,
          yPercent: 0,
          scaleY: 1,
          opacity: 1,
          clipPath: 'inset(0 0% 0 0)',
          duration: 1.25,
          ease: EASE_ART,
          clearProps: 'clipPath,transform',
        },
        0,
      )
        .from(
          '.module-head-meta',
          { x: 36, opacity: 0, duration: 0.95, ease: EASE_SMOOTH, clearProps: 'transform' },
          0.18,
        )
        .from(
          '.demo-beginner-bar',
          { y: 28, opacity: 0, duration: 0.85, ease: EASE_SMOOTH, clearProps: 'transform' },
          0.3,
        )
        .fromTo(
          '.demo-shell',
          { clipPath: 'inset(0 0 18% 0)', y: 44, opacity: 0 },
          {
            clipPath: 'inset(0 0 0% 0)',
            y: 0,
            opacity: 1,
            duration: 1.15,
            ease: EASE_ART,
            clearProps: 'clipPath,transform',
          },
          0.3,
        )
        .from(
          '.demo-mode-tab',
          { y: 22, opacity: 0, duration: 0.8, stagger: 0.07, ease: EASE_SMOOTH, clearProps: 'transform' },
          0.46,
        )
        .from(
          '.demo-pane',
          { y: 42, opacity: 0, duration: 1.0, stagger: 0.14, ease: EASE_SMOOTH, clearProps: 'transform' },
          0.46,
        );
    }, demoSectionRef);

    return () => ctx.revert();
  }, [standalone]);

  // 切换 B01-B04 / Embed Tab 时施加高阻尼丝滑切换动效
  useLayoutEffect(() => {
    if (!didMountTabAnim.current) {
      didMountTabAnim.current = true;
      return;
    }
    const container = tabContentRef.current;
    if (!container || prefersReducedMotion()) return;
    gsap.fromTo(
      container,
      { y: 24, opacity: 0.15 },
      { y: 0, opacity: 1, duration: 0.68, ease: EASE_ART, overwrite: 'auto', clearProps: 'transform' },
    );
  }, [activeDemoTab]);

  // 扫描动画
  const [isScanning, setIsScanning] = useState(false);
  const scanTimerRef = useRef<number | null>(null);

  const triggerScanEffect = () => {
    if (scanTimerRef.current !== null) {
      window.clearTimeout(scanTimerRef.current);
    }
    setIsScanning(false);
    window.requestAnimationFrame(() => {
      setIsScanning(true);
      scanTimerRef.current = window.setTimeout(() => {
        setIsScanning(false);
      }, 360);
    });
  };

  useEffect(() => {
    return () => {
      if (scanTimerRef.current !== null) {
        window.clearTimeout(scanTimerRef.current);
      }
    };
  }, []);

  // 启动时按安全策略探活状态（仅在部署到真实后端域名或用户已填 apiBase 时自动发请求，本地 5173 默认 0 噪音）
  useEffect(() => {
    let cancelled = false;
    fetchWorkbenchStatus(apiBase, false).then((res) => {
      if (cancelled) return;
      setPlugins(res.data.plugins || DEFAULT_PLUGIN_STATUS);
      if (res.data.astudio_init_record) {
        setAstudioRecord(res.data.astudio_init_record);
      }
      setBackendMode(res.source);
      setLastLatencyMs(res.latencyMs);
    });
    return () => {
      cancelled = true;
    };
  }, [apiBase, setBackendMode]);

  // === Tab 1 · B02 多文献对比 & 零幻觉开题状态 ===
  const [b02Doc1, setB02Doc1] = useState('');
  const [b02Doc2, setB02Doc2] = useState('');
  const [b02Result, setB02Result] = useState<B02CompareResponse | null>(null);
  const [b02Running, setB02Running] = useState(false);

  // === Tab 2 · B03 端云隐私脱敏 & 隔离改参状态 ===
  const [b03Text, setB03Text] = useState(B03_DEFAULT_TEXT);
  const [b03Terms, setB03Terms] = useState('青岛附属医院,内部课题代号X');
  const [b03RunAStr, setB03RunAStr] = useState(DEFAULT_B03_RUN_A);
  const [b03RunBStr, setB03RunBStr] = useState(DEFAULT_B03_RUN_B);
  const [b03Restored, setB03Restored] = useState(false);
  const [b03Result, setB03Result] = useState<B03PrivateResponse | null>(null);
  const [b03Running, setB03Running] = useState(false);

  // === Tab 3 · B04 顶刊论文排雷 & 中性门禁状态 ===
  const [b04PaperText, setB04PaperText] = useState(B04_DEFAULT_PAPER);
  const [b04Draft, setB04Draft] = useState(B04_DEFAULT_DRAFT);
  const [b04N, setB04N] = useState(23);
  const [b04Mean, setB04Mean] = useState(3.45);
  const [b04Result, setB04Result] = useState<B04AuditResponse | null>(null);
  const [b04Running, setB04Running] = useState(false);

  // === Tab 4 · B01 ZIP 上传热插拔 ===
  const zipInputRef = useRef<HTMLInputElement | null>(null);
  const [uploadMsg, setUploadMsg] = useState('');

  // === Tab 5 · 16:9 嵌入舞台与全屏演播室 ===
  const [draftUrl, setDraftUrl] = useState(
    DEMO_MOUNT_CONFIG.defaultUrl || DEMO_MOUNT_CONFIG.presetSlots[0]?.url || '',
  );
  const [mountedUrl, setMountedUrl] = useState(DEMO_MOUNT_CONFIG.defaultUrl);
  const [isFullscreen, setIsFullscreen] = useState(false);

  // 首次初始化填充 B02 / B03 / B04 离线实演基准数据（确保任何 Tab 一切入就内容丰满）
  useEffect(() => {
    let cancelled = false;
    Promise.all([
      executeB02Compare('', { doc1: '', doc2: '', offline: true }),
      executeB03Private('', {
        text: B03_DEFAULT_TEXT,
        customTerms: ['青岛附属医院', '内部课题代号X'],
        runA: JSON.parse(DEFAULT_B03_RUN_A),
        runB: JSON.parse(DEFAULT_B03_RUN_B),
      }),
      executeB04Audit('', {
        paperText: B04_DEFAULT_PAPER,
        draftComment: B04_DEFAULT_DRAFT,
        sampleN: 23,
        reportedMean: 3.45,
      }),
    ]).then(([r2, r3, r4]) => {
      if (cancelled) return;
      setB02Result(r2.data);
      setB03Result(r3.data);
      setB04Result(r4.data);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  // 键盘快捷键 1-5 切 Tab；Esc 退出全屏
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && isFullscreen) {
        setIsFullscreen(false);
        return;
      }
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable)
      ) {
        return;
      }
      if (!standalone && activeSection !== 'demo') return;

      if (event.key === '1') setActiveDemoTab('compare');
      if (event.key === '2') setActiveDemoTab('private');
      if (event.key === '3') setActiveDemoTab('audit');
      if (event.key === '4') setActiveDemoTab('b01');
      if (event.key === '5') setActiveDemoTab('embed');
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [activeSection, isFullscreen, setActiveDemoTab, standalone]);

  const handleProbeBackend = async () => {
    const clean = apiDraft.trim().replace(/\/+$/, '');
    setApiBase(clean);
    const res = await fetchWorkbenchStatus(clean, true);
    setPlugins(res.data.plugins || DEFAULT_PLUGIN_STATUS);
    if (res.data.astudio_init_record) {
      setAstudioRecord(res.data.astudio_init_record);
    }
    setBackendMode(res.source);
    setLastLatencyMs(res.latencyMs);
    if (res.source === 'live') {
      pushToast(`已直连真实科研沙箱后端 (${res.latencyMs}ms)`);
    } else {
      pushToast(
        `后端暂不可达 (${res.fallbackReason || '未开启'})，已保持本地确定性双轨引擎就绪`,
      );
    }
  };

  const handleRunB02 = async (offlineMode: boolean) => {
    setB02Running(true);
    const res = await executeB02Compare(apiBase, {
      doc1: b02Doc1,
      doc2: b02Doc2,
      offline: offlineMode,
    });
    setB02Result(res.data);
    setBackendMode(res.source);
    setLastLatencyMs(res.latencyMs);
    setLiveCardBundle('compare', sceneResultToCaseBundle('compare', res.data, res.source));
    setB02Running(false);
    triggerScanEffect();
    pushToast(
      `B02 完成 (${res.source === 'live' ? '真实后端' : '本地同构引擎'}) · 拦截 ${res.data.summary.blocked_unverified_count} 条假引文`,
    );
  };

  const handleRunB03 = async () => {
    let runA: { params: Record<string, number>; metrics: Record<string, number> };
    let runB: { params: Record<string, number>; metrics: Record<string, number> };
    try {
      runA = JSON.parse(b03RunAStr);
      runB = JSON.parse(b03RunBStr);
    } catch {
      pushToast('Run A / Run B JSON 格式有误，请检查括号与逗号');
      return;
    }
    const terms = b03Terms
      .split(/[,，]/)
      .map((s) => s.trim())
      .filter(Boolean);

    setB03Running(true);
    const res = await executeB03Private(apiBase, {
      text: b03Text,
      customTerms: terms,
      runA,
      runB,
    });
    setB03Result(res.data);
    setB03Restored(false);
    setBackendMode(res.source);
    setLastLatencyMs(res.latencyMs);
    setLiveCardBundle('private', sceneResultToCaseBundle('private', res.data, res.source));
    setB03Running(false);
    triggerScanEffect();
    pushToast(
      `B03 完成 · leaked_count = ${res.data.leak_audit.leaked_count} · 改参隔离 ${res.data.compare.isolation_valid ? '有效' : '多变量'}`,
    );
  };

  const handleRunB04 = async () => {
    const safeN = Number.isFinite(b04N) ? Math.min(200, Math.max(5, Math.round(b04N))) : 23;
    const safeMean = Number.isFinite(b04Mean)
      ? Math.min(20, Math.max(1, Number(b04Mean.toFixed(2))))
      : 3.45;
    setB04N(safeN);
    setB04Mean(safeMean);
    setB04Running(true);

    const res = await executeB04Audit(apiBase, {
      paperText: b04PaperText,
      draftComment: b04Draft,
      sampleN: safeN,
      reportedMean: safeMean,
    });
    setB04Result(res.data);
    setBackendMode(res.source);
    setLastLatencyMs(res.latencyMs);
    setLiveCardBundle('audit', sceneResultToCaseBundle('audit', res.data, res.source));
    setB04Running(false);
    triggerScanEffect();
    pushToast(
      `B04 排雷完成 · 定位 ${res.data.summary.flagged_count} 项疑点，定罪词残留 = ${res.data.summary.forbidden_hits_after}`,
    );
  };

  const handleRunAstudioInit = async () => {
    const res = await triggerAstudioInit(apiBase);
    setAstudioRecord(res.data);
    setBackendMode(res.source);
    setLastLatencyMs(res.latencyMs);
    triggerScanEffect();
    pushToast(
      res.source === 'live'
        ? '已由真实后端生成 AStudio /init 实据并写入 evidence/'
        : '已在本地同构引擎生成标准 AStudio /init 实据快照',
    );
  };

  const handleUploadZip = async () => {
    const file = zipInputRef.current?.files?.[0];
    if (!file) {
      pushToast('请先选择要热加载的 .zip 模块包（如 report_card_lib.zip）');
      return;
    }
    setUploadMsg('正在上传并校验模块包...');
    const res = await uploadPluginBundle(apiBase, file);
    if (res.ok) {
      const msg = `上传并热加载成功（已解压 ${res.extracted_count ?? 0} 个文件）`;
      setUploadMsg(msg);
      pushToast(msg);
      const st = await fetchWorkbenchStatus(apiBase, true);
      setPlugins(st.data.plugins || DEFAULT_PLUGIN_STATUS);
    } else {
      const msg = res.error || '上传未成功';
      setUploadMsg(msg);
      pushToast(msg);
    }
  };

  const handleCopyText = async (text: string, label: string) => {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      }
      pushToast(`已复制${label}`);
    } catch {
      pushToast(`请手动选中复制${label}`);
    }
  };

  const handleMountSubmit = (event: FormEvent) => {
    event.preventDefault();
    const safe = sanitizeDemoUrl(draftUrl);
    if (safe === null) {
      pushToast('请输入合法的 http(s):// 地址或以 / 开头的本地路由');
      return;
    }
    setMountedUrl(safe);
    if (safe) {
      pushToast(`已将真实工作台挂载至舞台：${safe}`);
    }
  };

  const currentRawJson = useMemo(() => {
    if (activeDemoTab === 'compare') return JSON.stringify(b02Result, null, 2);
    if (activeDemoTab === 'private') return JSON.stringify(b03Result, null, 2);
    if (activeDemoTab === 'audit') return JSON.stringify(b04Result, null, 2);
    if (activeDemoTab === 'b01') return JSON.stringify({ plugins, astudioRecord }, null, 2);
    return JSON.stringify({ mountedUrl, presets: DEMO_MOUNT_CONFIG.presetSlots }, null, 2);
  }, [activeDemoTab, astudioRecord, b02Result, b03Result, b04Result, mountedUrl, plugins]);

  const jumpToOverview = () => {
    const el = document.getElementById('overview');
    if (!el) return;
    const prefersReduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    el.scrollIntoView({ behavior: prefersReduced ? 'auto' : 'smooth', block: 'start' });
  };

  const readyCount = plugins.filter((p) => p.ready).length;

  return (
    <section
      ref={demoSectionRef}
      id="demo"
      className="section-block section-divider"
      data-section="demo"
    >
      <div className="container" style={{ position: 'relative' }}>
        <div className="module-mega-head">
          <div className="module-en-display" aria-hidden="true">
            WORKBENCH
          </div>
          <div className="module-head-meta">
            <span className="chapter-num-line">
              01 —— LIVE WORKBENCH
            </span>
            <span className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              项目本体全功能直连 × 离线同构双轨实操舞台
            </span>
          </div>
        </div>

        <div className="demo-shell">
          {/* 新手 3 步极简引导条（默认清爽展示，点击「开发者连接 / JSON」展开端口与原始报文） */}
          <div className="demo-beginner-bar">
            <div className="demo-beginner-steps">
              <span className="demo-step-tag">
                <span className="demo-step-num">1</span>
                <span>选下方一个功能</span>
              </span>
              <span>→</span>
              <span className="demo-step-tag">
                <span className="demo-step-num">2</span>
                <span>用默认示例或修改文字</span>
              </span>
              <span>→</span>
              <span className="demo-step-tag">
                <span className="demo-step-num">3</span>
                <span>点青色按钮，右侧立刻看结果与案例卡</span>
              </span>
            </div>

            <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 10 }}>
              <span className={`demo-status-pill ${backendMode === 'live' ? 'is-pass' : ''}`} style={backendMode === 'offline' ? { background: 'var(--demo-chip-bg)', color: 'var(--demo-chip-fg)' } : undefined}>
                <span className={`conn-dot ${backendMode === 'live' ? 'is-live' : 'is-offline'}`} />
                <span>
                  {backendMode === 'live'
                    ? `已直连真机后端 (${lastLatencyMs}ms)`
                    : `离线演练就绪 (${readyCount}/${plugins.length})`}
                </span>
              </span>
              <button
                type="button"
                className={`demo-tool-btn ${showDevControls ? 'is-active' : ''}`}
                onClick={() => setShowDevControls((v) => !v)}
                aria-expanded={showDevControls}
              >
                <Code2 size={13} />
                <span>{showDevControls ? '收起开发者选项 ▴' : '开发者连接 / JSON ▾'}</span>
              </button>
            </div>
          </div>

          {/* 高阶连接控制条（按需展开，不干扰第一次体验的用户） */}
          {showDevControls ? (
            <div className="workbench-conn-bar">
              <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 12 }}>
                <span className="mono" style={{ fontSize: 11.5, color: 'var(--text-secondary)' }}>
                  {readyCount}/{plugins.length} 模块就绪 · 直通 /api/research-b/*
                </span>
              </div>

              <div className="workbench-conn-inputs">
                <input
                  type="text"
                  className="workbench-api-input"
                  value={apiDraft}
                  onChange={(e) => setApiDraft(e.target.value)}
                  placeholder="留空同源 /api/research-b/* 或填 https://research.teamagents.top"
                  aria-label="后端 API 基址"
                />
                <button
                  type="button"
                  className="demo-tool-btn"
                  onClick={() => setApiDraft('https://research.teamagents.top')}
                >
                  填入 18270
                </button>
                <button
                  type="button"
                  className="demo-tool-btn"
                  onClick={handleProbeBackend}
                >
                  <RefreshCw size={12} />
                  <span>探活直连</span>
                </button>
                <button
                  type="button"
                  className={`demo-tool-btn ${showRawJson ? 'is-active' : ''}`}
                  onClick={() => setShowRawJson((prev) => !prev)}
                  aria-pressed={showRawJson}
                >
                  <Code2 size={13} />
                  <span>{showRawJson ? '隐藏原始 JSON' : '查看原始 JSON'}</span>
                </button>
              </div>
            </div>
          ) : null}

          <div className="demo-header-bar">
            <div>
              <h2 className="section-title" style={{ marginTop: 0, fontSize: 'var(--text-h2)' }}>
                TeamAgent × AStudio · 科研协同实操工作台
              </h2>
              <p style={{ color: 'var(--text-secondary)', fontSize: 'var(--text-sm)', marginTop: 4 }}>
                直接融合全队 B01–B04 后端引擎契约，支持自由输数运行并实时生成可打印《一页案例卡》
              </p>
            </div>

            <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 10 }}>
              <div className="demo-mode-tabs" role="tablist" aria-label="科研工作台模块切换">
                {MODE_TABS.map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={activeDemoTab === tab.id}
                    className={`demo-mode-tab ${activeDemoTab === tab.id ? 'is-active' : ''}`}
                    onClick={() => setActiveDemoTab(tab.id)}
                  >
                    <kbd className="demo-kbd">{tab.kbd}</kbd>
                    <span>{tab.label}</span>
                  </button>
                ))}
              </div>

              {!standalone ? (
                <Link to="/demo" className="demo-tool-btn" title="进入独立全屏 /demo 工作台">
                  <Sparkles size={13} />
                  <span>/demo 全屏台</span>
                  <ArrowUpRight size={13} />
                </Link>
              ) : null}
            </div>
          </div>

          <div ref={tabContentRef}>
          {/* ==============================================================
              TAB 1 · B02 多文献对比 & 零幻觉开题（doc_anchor_lib + cite_verify_lib）
             ============================================================== */}
          {activeDemoTab === 'compare' && b02Result ? (
            <div className="demo-workspace-grid">
              <div className="col-span-5 demo-pane">
                <div className="demo-pane-head">
                  <div>
                    <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)' }}>
                      B02 // DOC_ANCHOR + CITE_VERIFY (金)
                    </div>
                    <strong style={{ fontSize: 15 }}>多文献锚点对比与假引文拦截</strong>
                  </div>
                </div>

                <label className="demo-num-field">
                  <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                    文献 1（留空默认含 10.48550/arXiv.1706.03762 + 假 DOI 10.9999/fake.2026.0001）
                  </span>
                  <textarea
                    className="demo-textarea"
                    style={{ minHeight: 96 }}
                    value={b02Doc1}
                    onChange={(e) => setB02Doc1(e.target.value)}
                    placeholder="# Paper A Title&#10;正文与 DOI..."
                  />
                </label>

                <label className="demo-num-field">
                  <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                    文献 2（留空默认含 10.48550/arXiv.1810.04805 与端侧 4B 实验综述）
                  </span>
                  <textarea
                    className="demo-textarea"
                    style={{ minHeight: 96 }}
                    value={b02Doc2}
                    onChange={(e) => setB02Doc2(e.target.value)}
                    placeholder="# Paper B Title&#10;正文与 DOI..."
                  />
                </label>

                <div className="demo-action-row">
                  <button
                    type="button"
                    className="demo-tool-btn"
                    disabled={b02Running}
                    onClick={() => handleRunB02(true)}
                  >
                    <span>离线红线运行</span>
                  </button>
                  <button
                    type="button"
                    className="btn-skew btn-skew-sm btn-skew-cyan"
                    disabled={b02Running}
                    onClick={() => handleRunB02(false)}
                  >
                    <ScanLine size={14} />
                    <span>{b02Running ? '核验运行中...' : '联网实测 (Crossref/arXiv)'}</span>
                  </button>
                </div>
              </div>

              <div className="col-span-7 demo-pane">
                <div className="demo-pane-head">
                  <div>
                    <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)' }}>
                      VERDICT &amp; MATRIX // {b02Result.engines_used.join(' + ')}
                    </div>
                    <strong style={{ fontSize: 15 }}>
                      {b02Result.summary.doc_count} 篇文献 · {b02Result.summary.chunk_count} 锚点 · 1M 预算 {b02Result.summary.total_tokens_est} tok
                    </strong>
                  </div>
                  <Link to="/card?scene=compare" className="hero-buoy-cta" style={{ textDecoration: 'none' }}>
                    <span>打开 B02 一页案例卡</span>
                    <ArrowUpRight size={12} />
                  </Link>
                </div>

                <div className={`b02-matrix-wrap ${isScanning ? 'demo-output-box is-scanning' : ''}`} style={isScanning ? undefined : { padding: 0, minHeight: 0, border: 'none', background: 'transparent' }}>
                  <table className="b02-matrix-table">
                    <thead>
                      <tr>
                        <th>文献</th>
                        <th>锚点跨度</th>
                        <th>Token</th>
                        <th>核心命题</th>
                      </tr>
                    </thead>
                    <tbody>
                      {b02Result.matrix.map((row) => (
                        <tr key={row.doc_id}>
                          <td><strong>{row.doc_id}</strong> {row.title.slice(0, 26)}...</td>
                          <td><code>{row.anchor_span}</code></td>
                          <td className="mono">{row.tokens_est}</td>
                          <td>{row.key_claim.slice(0, 56)}...</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <div className="demo-verdict-stack">
                  {b02Result.citations.map((c) => {
                    const isVerified = c.status === 'VERIFIED';
                    return (
                      <div key={c.cite_key} className={`demo-verdict-card ${!isVerified ? 'is-danger' : ''}`}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
                          <code style={{ fontSize: 12.5, fontWeight: 700, color: isVerified ? 'var(--demo-pass-fg)' : 'var(--demo-danger-fg)' }}>
                            [{c.status}] {c.doi}
                          </code>
                          <span className="demo-anchor-badge">{c.anchor_id} · {c.source}</span>
                        </div>
                        <div style={{ fontSize: 12.5, color: 'var(--text-secondary)' }}>
                          {isVerified
                            ? `${c.canonical?.title || 'Verified'} (${c.canonical?.year || ''})`
                            : c.reason || '已阻断未验证引文进入 BibTeX'}
                        </div>
                      </div>
                    );
                  })}
                </div>

                {b02Result.bibtex ? (
                  <div className="demo-audit-strip">
                    <span>已导出纯净 BibTeX（zero_fake_bibtex: true，仅收录 VERIFIED 条目）</span>
                    <button
                      type="button"
                      className="demo-tool-btn"
                      onClick={() => handleCopyText(b02Result.bibtex || '', '纯净 0 假引文 BibTeX')}
                    >
                      <Copy size={12} />
                      <span>复制纯净 BibTeX</span>
                    </button>
                  </div>
                ) : null}
              </div>
            </div>
          ) : null}

          {/* ==============================================================
              TAB 2 · B03 端云隐私脱敏 & 隔离改参双测（privacy_vault_lib）
             ============================================================== */}
          {activeDemoTab === 'private' && b03Result ? (
            <div className="demo-workspace-grid">
              <div className="col-span-6 demo-pane">
                <div className="demo-pane-head">
                  <div>
                    <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)' }}>
                      B03 // PRIVACY_VAULT + RUN A/B (青川)
                    </div>
                    <strong style={{ fontSize: 15 }}>端侧可逆脱敏与单变量隔离改参</strong>
                  </div>
                  <div className="demo-sample-pills">
                    <button
                      type="button"
                      className={`demo-sample-pill ${b03Text === B03_DEFAULT_TEXT ? 'is-active' : ''}`}
                      onClick={() => setB03Text(B03_DEFAULT_TEXT)}
                    >
                      青川样本
                    </button>
                    <button
                      type="button"
                      className={`demo-sample-pill ${b03Text === B03_SYN_TEXT ? 'is-active' : ''}`}
                      onClick={() => setB03Text(B03_SYN_TEXT)}
                    >
                      合成样本 SYN-001
                    </button>
                  </div>
                </div>

                <textarea
                  className="demo-textarea"
                  style={{ minHeight: 98 }}
                  value={b03Text}
                  onChange={(e) => setB03Text(e.target.value)}
                  aria-label="敏感科研原文输入"
                />
                <div className="mono" style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: -6 }}>
                  安全提示：测试演练用，请勿输入真实患者隐私或真实密钥（文本仅留驻浏览器内存）
                </div>

                <label className="demo-num-field">
                  <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                    自定义敏感专名（逗号分隔，自动映射为 &lt;&lt;CUSTOM_001&gt;&gt;）
                  </span>
                  <input
                    type="text"
                    className="demo-num-input"
                    value={b03Terms}
                    onChange={(e) => setB03Terms(e.target.value)}
                  />
                </label>

                <div className="demo-forensic-controls">
                  <label className="demo-num-field">
                    <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>Run A 基准 JSON</span>
                    <textarea
                      className="demo-textarea"
                      style={{ minHeight: 78, fontFamily: 'var(--font-mono)', fontSize: 11.5 }}
                      value={b03RunAStr}
                      onChange={(e) => setB03RunAStr(e.target.value)}
                    />
                  </label>
                  <label className="demo-num-field">
                    <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>Run B 改参 JSON</span>
                    <textarea
                      className="demo-textarea"
                      style={{ minHeight: 78, fontFamily: 'var(--font-mono)', fontSize: 11.5 }}
                      value={b03RunBStr}
                      onChange={(e) => setB03RunBStr(e.target.value)}
                    />
                  </label>
                </div>

                <div className="demo-action-row">
                  <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                    先过 leaked_count==0 审计再发云端对比
                  </span>
                  <button
                    type="button"
                    className="btn-skew btn-skew-sm btn-skew-cyan"
                    disabled={b03Running}
                    onClick={handleRunB03}
                  >
                    <ScanLine size={14} />
                    <span>{b03Running ? '双测运行中...' : '运行端云脱敏 + 改参双测'}</span>
                  </button>
                </div>
              </div>

              <div className="col-span-6 demo-pane">
                <div className="demo-pane-head">
                  <div>
                    <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)' }}>
                      VAULT &amp; ISOLATION // {b03Result.detector_used}
                    </div>
                    <strong style={{ fontSize: 15 }}>
                      {b03Restored ? '端侧映射表已无损还原' : '上云安全脱敏载荷与改参结果'}
                    </strong>
                  </div>

                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                    <button
                      type="button"
                      className={`demo-sample-pill ${b03Restored ? 'is-active' : ''}`}
                      onClick={() => {
                        const next = !b03Restored;
                        setB03Restored(next);
                        pushToast(next ? '已从本地 Vault 100% 无损还原原文' : '已切回安全脱敏视图');
                      }}
                    >
                      {b03Restored ? '切回脱敏密文' : '本地无损还原'}
                    </button>
                    <Link to="/card?scene=private" className="hero-buoy-cta" style={{ textDecoration: 'none' }}>
                      <span>B03 案例卡</span>
                      <ArrowUpRight size={12} />
                    </Link>
                  </div>
                </div>

                <div className={`demo-output-box ${isScanning ? 'is-scanning' : ''}`} style={{ minHeight: 96 }}>
                  {renderMaskedTokens(
                    b03Result.masked_text,
                    b03Result.vault.token_map || {},
                    b03Restored,
                  )}
                </div>

                <div className="demo-mapping-grid" aria-label="Vault 本地映射表">
                  {Object.entries(b03Result.vault.token_map || {}).map(([ph, orig]) => (
                    <div key={ph} className="demo-mapping-chip">
                      <code style={{ color: 'var(--accent-primary)', fontWeight: 700 }}>{ph}</code>
                      <span style={{ color: 'var(--text-secondary)' }}>
                        {b03Restored ? orig : `本地锁定 (${orig.slice(0, 1)}***)`}
                      </span>
                    </div>
                  ))}
                </div>

                {/* Run A vs Run B 隔离改参可视化面板 */}
                <div className="b03-compare-grid">
                  {Object.entries(b03Result.compare.parameter_changes || {}).map(([k, v]) => (
                    <div key={k} className="b03-diff-card">
                      <span className="mono" style={{ fontSize: 10.5, color: 'var(--text-muted)' }}>PARAM · {k}</span>
                      <strong style={{ fontSize: 14 }}>
                        {v.before} → {v.after}
                      </strong>
                      <span className="mono" style={{ fontSize: 11, color: v.delta !== 0 ? 'var(--accent-primary)' : 'var(--text-muted)' }}>
                        {v.delta !== 0 ? `变动 ${v.pct_change > 0 ? '+' : ''}${v.pct_change}%` : '隔离锁定未变'}
                      </span>
                    </div>
                  ))}
                  {Object.entries(b03Result.compare.metric_changes || {}).map(([k, v]) => (
                    <div key={k} className="b03-diff-card">
                      <span className="mono" style={{ fontSize: 10.5, color: 'var(--demo-pass-fg)' }}>METRIC · {k.toUpperCase()}</span>
                      <strong style={{ fontSize: 14 }}>
                        {v.before} → {v.after}
                      </strong>
                      <span className="mono" style={{ fontSize: 11, color: 'var(--demo-pass-fg)' }}>
                        {v.pct_change > 0 ? '+' : ''}{v.pct_change}%
                      </span>
                    </div>
                  ))}
                </div>

                <div className="demo-audit-strip">
                  <span>
                    changed_parameters: [{b03Result.compare.changed_parameters.join(', ') || 'none'}] · isolation_valid:{' '}
                    {String(b03Result.compare.isolation_valid)}
                  </span>
                  <span className="demo-status-pill is-pass">
                    <ShieldCheck size={13} />
                    <span>leaked_count = {b03Result.leak_audit.leaked_count}</span>
                  </span>
                </div>
              </div>
            </div>
          ) : null}

          {/* ==============================================================
              TAB 3 · B04 顶刊论文排雷 & 中性措辞门禁（numeric_audit_lib）
             ============================================================== */}
          {activeDemoTab === 'audit' && b04Result ? (
            <div className="demo-workspace-grid">
              <div className="col-span-5 demo-pane">
                <div className="demo-pane-head">
                  <div>
                    <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)' }}>
                      B04 // NUMERIC_AUDIT + FORBIDDEN GATE (晋)
                    </div>
                    <strong style={{ fontSize: 15 }}>5 类确定性统计复算与中性门禁</strong>
                  </div>
                </div>

                <label className="demo-num-field">
                  <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                    待排雷论文统计段落
                  </span>
                  <textarea
                    className="demo-textarea"
                    style={{ minHeight: 88 }}
                    value={b04PaperText}
                    onChange={(e) => setB04PaperText(e.target.value)}
                  />
                </label>

                <label className="demo-num-field">
                  <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                    含主观定罪词草稿（测试自动拦截清空）
                  </span>
                  <textarea
                    className="demo-textarea"
                    style={{ minHeight: 74 }}
                    value={b04Draft}
                    onChange={(e) => setB04Draft(e.target.value)}
                  />
                </label>

                <div className="demo-forensic-controls">
                  <label className="demo-num-field">
                    <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>GRIM 样本量 N</span>
                    <input
                      type="number"
                      min={5}
                      max={200}
                      value={b04N}
                      onChange={(e) => setB04N(Number(e.target.value))}
                      className="demo-num-input"
                    />
                  </label>
                  <label className="demo-num-field">
                    <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>GRIM 均值 mean (试改 3.43)</span>
                    <input
                      type="number"
                      step={0.01}
                      min={1}
                      max={20}
                      value={b04Mean}
                      onChange={(e) => setB04Mean(Number(e.target.value))}
                      className="demo-num-input"
                    />
                  </label>
                </div>

                <div className="demo-action-row">
                  <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                    108 单测全绿引擎规范
                  </span>
                  <button
                    type="button"
                    className="btn-skew btn-skew-sm btn-skew-cyan"
                    disabled={b04Running}
                    onClick={handleRunB04}
                  >
                    <ScanLine size={14} />
                    <span>{b04Running ? '复算校验中...' : '运行 5 类确定性排雷'}</span>
                  </button>
                </div>
              </div>

              <div className="col-span-7 demo-pane">
                <div className="demo-pane-head">
                  <div>
                    <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)' }}>
                      AUDIT VERDICT // 疑点 {b04Result.summary.flagged_count}/{b04Result.summary.total_checks} · 定罪词 {b04Result.summary.forbidden_hits_before} → {b04Result.summary.forbidden_hits_after}
                    </div>
                    <strong style={{ fontSize: 15 }}>确定性统计复算与客观改写输出</strong>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span className={`demo-status-pill ${b04Result.summary.flagged_count > 0 ? 'is-danger' : 'is-pass'}`}>
                      {b04Result.summary.flagged_count > 0 ? <ShieldAlert size={13} /> : <CheckCircle2 size={13} />}
                      <span>{b04Result.summary.flagged_count} 项可核查疑点</span>
                    </span>
                    <Link to="/card?scene=audit" className="hero-buoy-cta" style={{ textDecoration: 'none' }}>
                      <span>打开 B04 一页案例卡</span>
                      <ArrowUpRight size={12} />
                    </Link>
                  </div>
                </div>

                <div className={`demo-verdict-stack ${isScanning ? 'demo-output-box is-scanning' : ''}`} style={isScanning ? undefined : { border: 'none', padding: 0, background: 'transparent' }}>
                  {b04Result.checks.map((chk) => (
                    <div key={chk.check_id} className={`demo-verdict-card ${chk.status === 'flagged' ? 'is-danger' : ''}`}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
                        <strong style={{ fontSize: 13.5 }}>
                          {chk.check_id} · {chk.rule} ({chk.observed})
                        </strong>
                        <span className="demo-anchor-badge">{chk.anchor_id}</span>
                      </div>
                      <div className="mono" style={{ fontSize: 11.5, color: 'var(--accent-primary)' }}>
                        预期准则：{chk.expected}
                      </div>
                      <div style={{ fontSize: 12.5, color: 'var(--text-secondary)', lineHeight: 1.6 }}>
                        {chk.neutral_note}
                      </div>
                    </div>
                  ))}

                  <div className="demo-verdict-card">
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <strong style={{ fontSize: 13.5 }}>RESEARCH_FORBIDDEN 中性措辞门禁</strong>
                      <span className="demo-status-pill is-pass">定罪词残留 = {b04Result.summary.forbidden_hits_after}</span>
                    </div>
                    {b04Result.detected_forbidden_words?.length ? (
                      <div style={{ fontSize: 12.5 }}>
                        已拦截并清除：
                        {b04Result.detected_forbidden_words.map((w) => (
                          <del key={w} className="demo-strike">{w}</del>
                        ))}
                      </div>
                    ) : null}
                    <div style={{ fontSize: 12.5, color: 'var(--demo-pass-fg)' }}>
                      中性门禁输出：{b04Result.neutral_draft}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          ) : null}

          {/* ==============================================================
              TAB 4 · B01 插件热插拔、5绿灯监测与 AStudio /init
             ============================================================== */}
          {activeDemoTab === 'b01' ? (
            <>
            <div className="demo-workspace-grid">
              <div className="col-span-6 demo-pane">
                <div className="demo-pane-head">
                  <div>
                    <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)' }}>
                      B01 // 5-PLUGIN HOT-PLUG STATUS
                    </div>
                    <strong style={{ fontSize: 15 }}>全队 5 大科研模块实时状态灯</strong>
                  </div>
                  <button
                    type="button"
                    className="btn-skew btn-skew-sm btn-skew-cyan"
                    onClick={handleRunAstudioInit}
                  >
                    <Terminal size={13} />
                    <span>生成 AStudio /init 实据</span>
                  </button>
                </div>

                <div className="b01-plugin-grid">
                  {plugins.map((p) => (
                    <div key={p.module} className={`b01-plugin-pill ${p.mode === 'real_plugin' ? 'is-real' : 'is-builtin'}`}>
                      <div>
                        <strong style={{ fontSize: 13 }}>{p.label}</strong>
                        <div className="mono" style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 2 }}>
                          module: {p.module}
                        </div>
                      </div>
                      <span className={`demo-status-pill ${p.mode === 'real_plugin' ? 'is-pass' : ''}`} style={p.mode !== 'real_plugin' ? { background: 'var(--demo-chip-bg)', color: 'var(--demo-chip-fg)' } : undefined}>
                        {p.mode === 'real_plugin' ? '真实插件已合入' : '内置引擎运行中'}
                      </span>
                    </div>
                  ))}
                </div>

                <div className="b01-upload-box">
                  <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)', marginBottom: 6 }}>
                    PLUGIN ZIP HOT-SWAP // 模块包热插拔上传至 /api/research-b/plugins/upload
                  </div>
                  <div className="b01-upload-row">
                    <input
                      ref={zipInputRef}
                      type="file"
                      accept=".zip"
                      className="b01-file-input"
                      aria-label="选择要上传的插件 ZIP 包"
                    />
                    <button
                      type="button"
                      className="demo-tool-btn"
                      onClick={handleUploadZip}
                    >
                      <UploadCloud size={14} />
                      <span>上传并热加载插件包</span>
                    </button>
                  </div>
                  {uploadMsg ? (
                    <div style={{ fontSize: 12, color: 'var(--accent-primary)', marginTop: 6 }}>
                      {uploadMsg}
                    </div>
                  ) : null}
                </div>
              </div>

              <div className="col-span-6 demo-pane">
                <div className="demo-pane-head">
                  <div>
                    <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)' }}>
                      ASTUDIO /INIT &amp; TOKENPAY CHECK
                    </div>
                    <strong style={{ fontSize: 15 }}>AStudio /init 实据 &amp; 三场景案例卡直达</strong>
                  </div>
                </div>

                <pre className="workbench-json-pre">
                  <code>{JSON.stringify(astudioRecord, null, 2)}</code>
                </pre>

                <div className="demo-verdict-card">
                  <strong style={{ fontSize: 13.5 }}>TokenPay 闭环 &amp; 物理隔离自查</strong>
                  <ul className="astudio-trace-list" style={{ marginTop: 4 }}>
                    <li>TeamAgent 已内置 TokenDance/TokenPay OAuth 授权与 402 自动充值重试闭环</li>
                    <li>沙箱工作台（64.178.100.169:18270）独立 SQLite 与目录，与主站零冲突</li>
                  </ul>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 8 }}>
                    <Link to="/card?scene=compare" className="demo-tool-btn">
                      <Layers size={12} />
                      <span>B02 文献案例卡</span>
                    </Link>
                    <Link to="/card?scene=private" className="demo-tool-btn">
                      <Layers size={12} />
                      <span>B03 脱敏案例卡</span>
                    </Link>
                    <Link to="/card?scene=audit" className="demo-tool-btn">
                      <Layers size={12} />
                      <span>B04 排雷案例卡</span>
                    </Link>
                  </div>
                </div>
              </div>
            </div>
            <div style={{ marginTop: 14 }}>
              <WorkflowLab compact />
            </div>
            </>
          ) : null}

          {/* ==============================================================
              TAB 5 · 沙箱全屏嵌入舞台（URL 嵌入 / React 组件合龙 / 全屏演播室）
             ============================================================== */}
          {activeDemoTab === 'embed' ? (
            <div>
              {CustomMountedDemo ? (
                <div className="demo-embed-stage">
                  <div className="demo-embed-stage-bar">
                    <span>NATIVE REACT SLOT // 已挂载 CustomMountedDemo 组件</span>
                  </div>
                  <div style={{ flex: 1, overflow: 'auto', padding: 20 }}>
                    <CustomMountedDemo />
                  </div>
                </div>
              ) : (
                <>
                  <div className="demo-embed-controls">
                    <form className="demo-url-form" onSubmit={handleMountSubmit}>
                      <input
                        type="text"
                        className="demo-url-input"
                        value={draftUrl}
                        onChange={(e) => setDraftUrl(e.target.value)}
                        placeholder="输入地址，如 https://research.teamagents.top/research-b 或 /card"
                        aria-label="真实工作台 URL 地址"
                      />
                      <button type="submit" className="btn-skew btn-skew-sm btn-skew-cyan">
                        <PlugZap size={14} />
                        <span>装载到 16:9 舞台</span>
                      </button>
                      <button
                        type="button"
                        className="demo-tool-btn"
                        onClick={() => setIsFullscreen(true)}
                      >
                        <Expand size={13} />
                        <span>全屏演播室</span>
                      </button>
                      {mountedUrl ? (
                        <button
                          type="button"
                          className="demo-tool-btn"
                          onClick={() => setMountedUrl('')}
                        >
                          卸载返回
                        </button>
                      ) : null}
                    </form>

                    <div className="demo-preset-row">
                      <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                        快捷挂载预设：
                      </span>
                      {DEMO_MOUNT_CONFIG.presetSlots.map((slot) => (
                        <button
                          key={slot.id}
                          type="button"
                          className={`demo-preset-pill ${mountedUrl === slot.url ? 'is-active' : ''}`}
                          onClick={() => {
                            setDraftUrl(slot.url);
                            const safe = sanitizeDemoUrl(slot.url);
                            if (safe) {
                              setMountedUrl(safe);
                              pushToast(`已挂载预设舞台：${slot.label}`);
                            }
                          }}
                        >
                          <span className="mono" style={{ color: 'var(--accent-primary)', fontSize: 10 }}>
                            {slot.badge}
                          </span>
                          <span>{slot.label}</span>
                        </button>
                      ))}
                    </div>
                  </div>

                  <div className="demo-embed-stage">
                    <div className="demo-embed-stage-bar">
                      <span>
                        {mountedUrl
                          ? `LIVE MOUNTED // ${mountedUrl}`
                          : `MOUNT SLOT READY // ${DEMO_MOUNT_CONFIG.defaultTitle}`}
                      </span>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                        {mountedUrl ? (
                          <a href={mountedUrl} target="_blank" rel="noreferrer" className="demo-tool-btn">
                            <ExternalLink size={12} />
                            <span>新窗口打开</span>
                          </a>
                        ) : null}
                        <button type="button" className="demo-tool-btn" onClick={() => setIsFullscreen(true)}>
                          <Expand size={13} />
                          <span>全屏演播室</span>
                        </button>
                      </div>
                    </div>

                    {isFullscreen ? (
                      <div className="demo-embed-placeholder" style={{ alignItems: 'center', justifyContent: 'center', textAlign: 'center' }}>
                        <button
                          type="button"
                          className="btn-skew btn-skew-sm btn-skew-cyan"
                          onClick={() => setIsFullscreen(false)}
                        >
                          <Minimize2 size={13} />
                          <span>退出全屏返回页面 (Esc)</span>
                        </button>
                      </div>
                    ) : mountedUrl ? (
                      <iframe src={mountedUrl} title={DEMO_MOUNT_CONFIG.defaultTitle} className="demo-embed-iframe" />
                    ) : (
                      <div className="demo-embed-placeholder">
                        <div>
                          <div className="mono" style={{ fontSize: 11.5, color: 'var(--accent-primary)' }}>
                            SANDBOX &amp; EXTENSION SLOT
                          </div>
                          <h3 style={{ fontSize: 'var(--text-h2)', fontWeight: 700, marginTop: 8 }}>
                            点击上方预设一键在舞台内嵌入 `/card` 或团队 `18270/research-b` 工作台
                          </h3>
                        </div>
                        <div className="demo-mount-steps">
                          {DEMO_MOUNT_CONFIG.integrationSteps.map((s) => (
                            <div key={s.step} className="demo-mount-step-card">
                              <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary)' }}>
                                STEP {s.step}
                              </div>
                              <strong style={{ fontSize: 14.5 }}>{s.title}</strong>
                              <p style={{ fontSize: 12.5, color: 'var(--text-secondary)', lineHeight: 1.6 }}>
                                {s.detail}
                              </p>
                              <code style={{ marginTop: 'auto', padding: '6px 8px', background: 'var(--bg-canvas)', border: '1px solid var(--border-subtle)', fontSize: 11, color: 'var(--accent-primary)' }}>
                                {s.code}
                              </code>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>

                  {isFullscreen && typeof document !== 'undefined'
                    ? createPortal(
                        <>
                          <div
                            className="demo-fullscreen-backdrop"
                            onClick={() => setIsFullscreen(false)}
                            aria-hidden="true"
                          />
                          <div
                            className="demo-embed-stage is-fullscreen"
                            role="dialog"
                            aria-modal="true"
                            aria-label="真实工作台全屏演播室"
                          >
                            <div className="demo-embed-stage-bar">
                              <span>
                                {mountedUrl
                                  ? `STUDIO FULLSCREEN // ${mountedUrl}`
                                  : `STUDIO FULLSCREEN // ${DEMO_MOUNT_CONFIG.defaultTitle}`}
                              </span>
                              <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                                {mountedUrl ? (
                                  <a href={mountedUrl} target="_blank" rel="noreferrer" className="demo-tool-btn">
                                    <ExternalLink size={12} />
                                    <span>新窗口打开</span>
                                  </a>
                                ) : null}
                                <button
                                  type="button"
                                  className="demo-tool-btn"
                                  onClick={() => setIsFullscreen(false)}
                                >
                                  <Minimize2 size={13} />
                                  <span>退出全屏 (Esc)</span>
                                </button>
                              </div>
                            </div>
                            {mountedUrl ? (
                              <iframe src={mountedUrl} title={DEMO_MOUNT_CONFIG.defaultTitle} className="demo-embed-iframe" />
                            ) : (
                              <div className="demo-embed-placeholder" style={{ justifyContent: 'center', alignItems: 'center' }}>
                                <p style={{ color: 'var(--text-secondary)' }}>
                                  退出全屏后选择「本地离线案例卡 (/card)」或输入后端地址即可铺满展示。
                                </p>
                              </div>
                            )}
                          </div>
                        </>,
                        document.body,
                      )
                    : null}
                </>
              )}
            </div>
          ) : null}

          {/* 全局原始 JSON 实据审计展开区 */}
          </div>
          {showRawJson ? (
            <pre className="workbench-json-pre" style={{ marginTop: 18 }} aria-label="原始后端 JSON 返回快照">
              <code>{currentRawJson}</code>
            </pre>
          ) : null}

          {!standalone ? (
            <div className="demo-next-bridge">
              <div style={{ fontSize: 13.5, color: 'var(--text-secondary)' }}>
                <strong style={{ color: 'var(--text-primary)' }}>实演完毕 · 下一步原理与实据：</strong>
                展开 02 原理解析层查看 AStudio 轨迹契约、五维能力雷达与全队 5 人分工协同。
              </div>
              <button
                type="button"
                className="btn-skew btn-skew-sm btn-skew-outline"
                onClick={jumpToOverview}
              >
                <span>进入 02 原理解析与五维数据台</span>
                <ArrowDownRight size={14} />
              </button>
            </div>
          ) : null}
        </div>
      </div>
    </section>
  );
}
