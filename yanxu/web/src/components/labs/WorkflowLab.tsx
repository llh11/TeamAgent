import { useState } from 'react';
import { useFoundation } from '@/context/FoundationContext';

const SAMPLE_MATRIX = `4,5,4,5,4
3,4,4,4,5
5,5,4,5,4
4,3,4,4,4
2,4,3,4,3
5,4,5,5,4
4,5,4,5,5
3,3,4,4,4`;
const SAMPLE_TABLE = JSON.stringify(
  {
    caption: '表 1  各维度描述统计与信度（示例数据）',
    columns: ['维度', '题项数', '均值', '标准差', 'Cronbach α'],
    rows: [['研究动机', '5', '4.125', '0.781', '0.86'], ['方法掌握', '4', '3.900', '0.742', '0.82']],
    note: '注：示例数据用于演示三线表排版；实际结果以你上传的数据为准。',
  },
  null,
  2,
);
const SAMPLE_RECORDS = JSON.stringify(
  [
    { participant: 'S01', group: 'A', score: 18, notes: { round: 1 } },
    { participant: 'S02', group: 'B', score: 21.5, extra: 'makeup' },
    { participant: 'S03', group: 'A', score: 17 },
  ],
  null,
  2,
);

const box: React.CSSProperties = {
  background: 'var(--bg-surface, rgba(12,21,41,.78))',
  border: '1px solid var(--border-subtle, rgba(148,163,184,.18))',
  borderRadius: 16,
  padding: 18,
};
const label: React.CSSProperties = { display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12, color: 'var(--text-secondary, #9fb4d9)' };
const area: React.CSSProperties = {
  background: 'var(--bg-canvas, #07111d)',
  border: '1px solid var(--border-subtle, rgba(148,163,184,.25))',
  borderRadius: 8,
  color: 'var(--text-primary, #eaf1ff)',
  padding: '8px 10px',
  fontSize: 12.5,
  fontFamily: 'ui-monospace, Consolas, monospace',
  minHeight: 92,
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

function parseMatrix(text: string): number[][] {
  return text
    .split(/\n+/)
    .map((l) => l.trim())
    .filter(Boolean)
    .map((l) => l.split(/[,\s，]+/).map(Number))
    .filter((row) => row.length > 0 && row.every((n) => Number.isFinite(n)));
}

interface WorkflowResult {
  ok: boolean;
  error?: string;
  cronbach?: { ok?: boolean; alpha?: number | null; level?: string; n?: number; k?: number; mean_total?: number; total_variance?: number; sum_item_variance?: number; items?: { item: number; mean: number; variance: number; citc: number | null }[] };
  three_line_table?: { ok?: boolean; html?: string; markdown?: string };
  records?: { ok?: boolean; row_count?: number; columns?: string[]; csv?: string };
  integrity?: { ok?: boolean; root?: string; files?: { name: string; bytes: number; sha256: string }[] };
}

export function WorkflowLab({ compact = false }: { compact?: boolean }) {
  const { apiBase } = useFoundation();
  const [matrix, setMatrix] = useState(SAMPLE_MATRIX);
  const [tableJson, setTableJson] = useState(SAMPLE_TABLE);
  const [recordsJson, setRecordsJson] = useState(SAMPLE_RECORDS);
  const [inputsJson, setInputsJson] = useState('');
  const [result, setResult] = useState<WorkflowResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('B01 日常科研流程：Cronbach α / 顶刊三线表 / 异构记录转 CSV / SHA-256 校验，纯 Python 确定性计算。');

  const run = async () => {
    setBusy(true);
    setMessage('正在运行 B01 流程…');
    try {
      const body: Record<string, unknown> = { matrix: parseMatrix(matrix) };
      if (tableJson.trim()) body.table = JSON.parse(tableJson);
      if (recordsJson.trim()) body.records = JSON.parse(recordsJson);
      if (inputsJson.trim()) body.inputs = JSON.parse(inputsJson);
      const res = await fetch(`${(apiBase || '').replace(/\/+$/, '')}/api/research-b/run/workflow`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      const data = (await res.json()) as WorkflowResult;
      setResult(data);
      setMessage(data.ok ? 'B01 完成：所有数值均为确定性复算结果。' : data.error || `运行失败（HTTP ${res.status}）`);
    } catch (err) {
      setMessage(`运行失败：${err instanceof Error ? err.message : '网络或 JSON 格式错误'}`);
    } finally {
      setBusy(false);
    }
  };

  const downloadCsv = () => {
    const csv = result?.records?.csv;
    if (!csv) return;
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url; a.download = 'yanxu-normalized-records.csv'; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  return (
    <div style={box} data-testid="b01-workflow-lab">
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', alignItems: 'center', marginBottom: 10 }}>
        <div>
          <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary, #38bdf8)' }}>B01 // RESEARCH WORKFLOW LAB</div>
          <strong style={{ fontSize: 16 }}>Cronbach α · 顶刊三线表 · 记录转 CSV · SHA-256</strong>
        </div>
        <button type="button" style={btn} onClick={run} disabled={busy}>{busy ? '运行中…' : '运行 B01 流程'}</button>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: compact ? '1fr 1fr' : 'repeat(auto-fit,minmax(260px,1fr))', gap: 10 }}>
        <label style={label}>作答矩阵（每行一份样本，逗号分隔，至少 2 题 × 2 样本）<textarea style={area} value={matrix} onChange={(e) => setMatrix(e.target.value)} /></label>
        <label style={label}>三线表定义（JSON：columns / rows / caption / note）<textarea style={area} value={tableJson} onChange={(e) => setTableJson(e.target.value)} /></label>
        <label style={label}>异构实验记录（JSON 数组或 JSONL）<textarea style={area} value={recordsJson} onChange={(e) => setRecordsJson(e.target.value)} /></label>
        <label style={label}>输入语料 SHA-256（可选，JSON：name/content 数组）<textarea style={{ ...area, minHeight: 60 }} value={inputsJson} placeholder='[{"name":"raw.csv","content":"a,b"}]' onChange={(e) => setInputsJson(e.target.value)} /></label>
      </div>

      <p style={{ fontSize: 13, color: 'var(--text-secondary, #9fb4d9)', margin: '10px 0 0' }}>{message}</p>

      {result?.ok ? (
        <div style={{ marginTop: 14, display: 'grid', gap: 14 }}>
          {result.cronbach?.ok ? (
            <div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit,minmax(160px,1fr))', gap: 10, marginBottom: 8 }}>
                <div style={{ ...box, padding: 12 }}><div style={{ fontSize: 12, color: 'var(--text-muted)' }}>Cronbach α</div><strong style={{ fontSize: 22 }}>{result.cronbach.alpha == null ? '—' : result.cronbach.alpha}</strong><div style={{ fontSize: 12, color: 'var(--text-muted)' }}>{result.cronbach.level}</div></div>
                <div style={{ ...box, padding: 12 }}><div style={{ fontSize: 12, color: 'var(--text-muted)' }}>样本 × 题目</div><strong style={{ fontSize: 22 }}>{result.cronbach.n} × {result.cronbach.k}</strong><div style={{ fontSize: 12, color: 'var(--text-muted)' }}>总分均值 {result.cronbach.mean_total}</div></div>
                <div style={{ ...box, padding: 12 }}><div style={{ fontSize: 12, color: 'var(--text-muted)' }}>总分方差 / 题目方差和</div><strong style={{ fontSize: 18 }}>{result.cronbach.total_variance} / {result.cronbach.sum_item_variance}</strong></div>
              </div>
              <div style={{ overflowX: 'auto' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12.5 }}>
                  <thead><tr><th>题目</th><th>均值</th><th>方差</th><th>校正项总相关 CITC</th></tr></thead>
                  <tbody>{(result.cronbach.items || []).map((it) => (<tr key={it.item}><td>Q{it.item}</td><td>{it.mean}</td><td>{it.variance}</td><td>{it.citc == null ? '—' : it.citc}</td></tr>))}</tbody>
                </table>
              </div>
            </div>
          ) : null}

          {result.three_line_table?.ok ? (
            <div>
              <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>顶刊三线表预览（可打印为 A4）</div>
              <div style={{ background: '#fff', color: '#111', borderRadius: 10, padding: 14, overflowX: 'auto' }} dangerouslySetInnerHTML={{ __html: `<style>.three-line-table{border-collapse:collapse;width:100%}.three-line-table{border-top:2px solid #111;border-bottom:2px solid #111}.three-line-table th{border-bottom:1px solid #111}.three-line-table th,.three-line-table td{padding:6px 10px;text-align:left;font-size:13px}.three-line-table caption{caption-side:top;text-align:left;font-weight:700;padding-bottom:6px}.tbl-note{font-size:12px;color:#444;margin-top:6px}</style>${result.three_line_table.html || ''}` }} />
            </div>
          ) : null}

          {result.records?.ok ? (
            <div>
              <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', marginBottom: 6 }}>
                <strong style={{ fontSize: 13 }}>规范化 CSV（{result.records.row_count} 行 × {result.records.columns?.length} 列）</strong>
                <button type="button" style={{ ...btn, padding: '5px 10px', fontSize: 12 }} onClick={downloadCsv}>下载规范化 CSV</button>
              </div>
              <pre style={{ margin: 0, fontSize: 12, background: 'var(--bg-canvas, #07111d)', padding: 12, borderRadius: 8, overflowX: 'auto' }}>{result.records.csv}</pre>
            </div>
          ) : null}

          {result.integrity?.ok ? (
            <div>
              <strong style={{ fontSize: 13 }}>输入语料 SHA-256 清单</strong>
              <div style={{ fontSize: 12, color: 'var(--text-muted)', wordBreak: 'break-all', margin: '4px 0 6px' }}>汇总指纹：{result.integrity.root}</div>
              <div style={{ overflowX: 'auto' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                  <thead><tr><th>文件</th><th>字节</th><th>SHA-256</th></tr></thead>
                  <tbody>{(result.integrity.files || []).map((f) => (<tr key={f.name}><td>{f.name}</td><td>{f.bytes}</td><td style={{ wordBreak: 'break-all' }}>{f.sha256}</td></tr>))}</tbody>
                </table>
              </div>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
