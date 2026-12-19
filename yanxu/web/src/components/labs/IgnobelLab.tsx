import { useState } from 'react';
import { useFoundation } from '@/context/FoundationContext';

const SAMPLE_PAIRS = `2.0,1.0
2.5,2.0
3.0,1.5
3.5,2.0
4.0,2.5
4.5,2.0
5.0,3.0
5.5,2.5
6.0,3.0
6.5,3.5
7.0,6.0
7.2,6.5
7.5,6.0
7.8,7.0
8.0,7.5
8.2,6.5
8.5,7.0
8.8,7.5
9.0,8.0
9.2,7.0
9.5,8.5
9.8,8.0
6.8,5.5
5.2,3.5`;

const box: React.CSSProperties = {
  background: 'var(--bg-surface, rgba(12,21,41,.78))',
  border: '1px solid var(--border-subtle, rgba(148,163,184,.18))',
  borderRadius: 16,
  padding: 18,
};
const label: React.CSSProperties = { display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12, color: 'var(--text-secondary, #9fb4d9)' };
const input: React.CSSProperties = {
  background: 'var(--bg-canvas, #07111d)',
  border: '1px solid var(--border-subtle, rgba(148,163,184,.25))',
  borderRadius: 8,
  color: 'var(--text-primary, #eaf1ff)',
  padding: '8px 10px',
  fontSize: 13,
  width: '100%',
};
const btn: React.CSSProperties = {
  border: '1px solid var(--accent-primary, #38bdf8)',
  background: 'rgba(56,189,248,.14)',
  color: 'var(--text-primary, #eaf1ff)',
  borderRadius: 9,
  padding: '8px 14px',
  fontSize: 13,
  cursor: 'pointer',
};

interface IgnobelResult {
  ok: boolean;
  error?: string;
  stats?: {
    n: number; pearson_r: number | null; spearman_rho: number | null;
    threshold: { threshold: number; left_n: number; right_n: number; left_mean: number; right_mean: number; effect: number; step_r2: number; permutation_p: number } | null;
  };
  paper_markdown?: string;
  case_bundle?: Record<string, unknown>;
}

export function IgnobelLab() {
  const { apiBase } = useFoundation();
  const [topic, setTopic] = useState('');
  const [xLabel, setXLabel] = useState('');
  const [yLabel, setYLabel] = useState('');
  const [pairs, setPairs] = useState(SAMPLE_PAIRS);
  const [result, setResult] = useState<IgnobelResult | null>(null);
  const [message, setMessage] = useState('B06 趣研实验室：输入 (x, y) 观测，系统做两段均值临界点检测 + 2000 次置换检验，并生成幽默短论文与一页总结卡。');
  const [busy, setBusy] = useState(false);

  const run = async () => {
    setBusy(true);
    setMessage('正在寻找临界点并准备论文…');
    try {
      const body: Record<string, unknown> = {};
      if (topic.trim()) body.topic = topic.trim();
      if (xLabel.trim()) body.x_label = xLabel.trim();
      if (yLabel.trim()) body.y_label = yLabel.trim();
      const parsed = pairs.split(/\n+/).map((l) => l.split(/[,\s，]+/).map(Number)).filter((p) => p.length >= 2 && Number.isFinite(p[0]) && Number.isFinite(p[1]));
      if (parsed.length) body.pairs = parsed;
      const res = await fetch(`${(apiBase || '').replace(/\/+$/, '')}/api/research-b/run/ignobel`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      const data = (await res.json()) as IgnobelResult;
      setResult(data);
      setMessage(data.ok ? '分析完成：所有数值由实际输入确定性复算，不虚构引用。' : data.error || `运行失败（HTTP ${res.status}）`);
    } catch (err) {
      setMessage(`运行失败：${err instanceof Error ? err.message : '网络错误'}`);
    } finally {
      setBusy(false);
    }
  };

  const downloadMd = () => {
    if (!result?.paper_markdown) return;
    const url = URL.createObjectURL(new Blob([result.paper_markdown], { type: 'text/markdown;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url; a.download = 'yanxu-ignobel-paper.md'; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const openCard = async () => {
    if (!result?.case_bundle) return;
    try {
      const res = await fetch(`${(apiBase || '').replace(/\/+$/, '')}/api/research-b/card/render`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scene: 'ignobel', payload: { case_bundle: result.case_bundle } }),
      });
      const data = await res.json();
      if (data.ok && data.html) {
        const url = URL.createObjectURL(new Blob([data.html], { type: 'text/html;charset=utf-8' }));
        window.open(url, '_blank', 'noopener,noreferrer');
        setTimeout(() => URL.revokeObjectURL(url), 30000);
      } else {
        setMessage(data.error || '一页总结卡渲染失败');
      }
    } catch {
      setMessage('渲染服务暂时不可用。');
    }
  };

  const th = result?.stats?.threshold;
  return (
    <div style={box} data-testid="b06-ignobel-lab">
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', alignItems: 'center', marginBottom: 10 }}>
        <div>
          <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary, #38bdf8)' }}>B06 // IGNOBEL LAB</div>
          <strong style={{ fontSize: 16 }}>趣研实验室：临界点检测 × 置换检验 × 幽默短论文</strong>
        </div>
        <button type="button" style={btn} onClick={run} disabled={busy}>{busy ? '计算中…' : '运行趣研分析'}</button>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit,minmax(230px,1fr))', gap: 10 }}>
        <label style={label}>研究题目（留空使用默认题目）<input style={input} value={topic} placeholder="下午茶甜度与灵感闪现次数的临界效应" onChange={(e) => setTopic(e.target.value)} /></label>
        <label style={label}>X 变量名称<input style={input} value={xLabel} placeholder="下午茶甜度（0–10 分）" onChange={(e) => setXLabel(e.target.value)} /></label>
        <label style={label}>Y 变量名称<input style={input} value={yLabel} placeholder="两小时内自称“灵感闪现”的次数（次）" onChange={(e) => setYLabel(e.target.value)} /></label>
      </div>
      <label style={{ ...label, marginTop: 10 }}>观测数据（每行一组：x, y）
        <textarea style={{ ...input, minHeight: 110, fontFamily: 'ui-monospace, Consolas, monospace', fontSize: 12.5 }} value={pairs} onChange={(e) => setPairs(e.target.value)} />
      </label>

      <p style={{ fontSize: 13, color: 'var(--text-secondary, #9fb4d9)', margin: '10px 0 0' }}>{message}</p>

      {result?.ok && result.stats ? (
        <div style={{ marginTop: 14, display: 'grid', gap: 12 }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit,minmax(160px,1fr))', gap: 10 }}>
            <div style={{ ...box, padding: 12 }}><div style={{ fontSize: 12, color: 'var(--text-muted)' }}>有效观测</div><strong style={{ fontSize: 22 }}>n = {result.stats.n}</strong></div>
            <div style={{ ...box, padding: 12 }}><div style={{ fontSize: 12, color: 'var(--text-muted)' }}>Pearson r / Spearman ρ</div><strong style={{ fontSize: 20 }}>{result.stats.pearson_r} / {result.stats.spearman_rho}</strong></div>
            <div style={{ ...box, padding: 12 }}><div style={{ fontSize: 12, color: 'var(--text-muted)' }}>临界点候选</div><strong style={{ fontSize: 22 }}>{th ? th.threshold : '—'}</strong><div style={{ fontSize: 12, color: 'var(--text-muted)' }}>{th ? `阶跃 R² ${th.step_r2} · 效应 ${th.effect}` : ''}</div></div>
            <div style={{ ...box, padding: 12 }}><div style={{ fontSize: 12, color: 'var(--text-muted)' }}>置换检验 p</div><strong style={{ fontSize: 22 }}>{th ? th.permutation_p : '—'}</strong><div style={{ fontSize: 12, color: 'var(--text-muted)' }}>2000 次 max-statistic</div></div>
          </div>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            <button type="button" style={btn} onClick={downloadMd}>下载短论文 Markdown</button>
            <button type="button" style={btn} onClick={openCard}>打开一页总结卡</button>
          </div>
          <pre style={{ margin: 0, whiteSpace: 'pre-wrap', background: 'var(--bg-canvas, #07111d)', border: '1px solid var(--border-subtle, rgba(148,163,184,.25))', borderRadius: 10, padding: 14, fontSize: 12.5, lineHeight: 1.7, maxHeight: 360, overflow: 'auto' }}>{result.paper_markdown}</pre>
        </div>
      ) : null}
    </div>
  );
}
