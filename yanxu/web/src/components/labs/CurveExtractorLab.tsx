import { useCallback, useEffect, useRef, useState } from 'react';
import {
  compareCurves,
  demoCurveA,
  demoCurveB,
  digitizeColumns,
  parseColorHex,
  type CurveComparison,
  type PixelBox,
} from '@/lib/curveLab';

const W = 760;
const H = 400;

const panelStyle: React.CSSProperties = {
  background: 'var(--bg-surface, rgba(12,21,41,.78))',
  border: '1px solid var(--border-subtle, rgba(148,163,184,.18))',
  borderRadius: 16,
  padding: 18,
};
const fieldStyle: React.CSSProperties = {
  display: 'flex',
  flexDirection: 'column',
  gap: 4,
  fontSize: 12,
  color: 'var(--text-secondary, #9fb4d9)',
};
const inputStyle: React.CSSProperties = {
  background: 'var(--bg-canvas, #07111d)',
  border: '1px solid var(--border-subtle, rgba(148,163,184,.25))',
  borderRadius: 8,
  color: 'var(--text-primary, #eaf1ff)',
  padding: '7px 9px',
  fontSize: 13,
  width: '100%',
};
const btnStyle: React.CSSProperties = {
  border: '1px solid var(--accent-primary, #38bdf8)',
  background: 'rgba(56,189,248,.14)',
  color: 'var(--text-primary, #eaf1ff)',
  borderRadius: 9,
  padding: '8px 14px',
  fontSize: 13,
  cursor: 'pointer',
};

export function CurveExtractorLab() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const sourceRef = useRef<HTMLCanvasElement | null>(null);
  const dragRef = useRef<{ startX: number; startY: number } | null>(null);
  const [imageName, setImageName] = useState('内置示例：模拟双曲线光谱');
  const [box, setBox] = useState<PixelBox | null>(null);
  const [cal, setCal] = useState({ xMin: 0, xMax: 10, yMin: 0, yMax: 60 });
  const [colorA, setColorA] = useState('#38bdf8');
  const [colorB, setColorB] = useState('#f59e0b');
  const [tolerance, setTolerance] = useState(80);
  const [result, setResult] = useState<CurveComparison | null>(null);
  const [points, setPoints] = useState<{ a: number; b: number } | null>(null);
  const [message, setMessage] = useState('在内置示例曲线上按住鼠标拖拽框选一段区域，系统会把像素回溯为数据坐标并自动寻峰。');

  const drawDemo = useCallback(() => {
    const src = sourceRef.current;
    if (!src) return;
    const ctx = src.getContext('2d');
    if (!ctx) return;
    ctx.fillStyle = '#07111d';
    ctx.fillRect(0, 0, W, H);
    // 网格
    ctx.strokeStyle = 'rgba(148,163,184,.16)';
    ctx.lineWidth = 1;
    for (let i = 0; i <= 10; i += 1) {
      const x = 44 + (i / 10) * (W - 70);
      ctx.beginPath(); ctx.moveTo(x, 18); ctx.lineTo(x, H - 42); ctx.stroke();
      const y = 18 + (i / 10) * (H - 60);
      ctx.beginPath(); ctx.moveTo(44, y); ctx.lineTo(W - 26, y); ctx.stroke();
    }
    // 坐标轴
    ctx.strokeStyle = 'rgba(203,213,225,.55)';
    ctx.beginPath(); ctx.moveTo(44, 18); ctx.lineTo(44, H - 42); ctx.lineTo(W - 26, H - 42); ctx.stroke();
    const xToPx = (x: number) => 44 + ((x - cal.xMin) / (cal.xMax - cal.xMin)) * (W - 70);
    const yToPx = (y: number) => H - 42 - ((y - cal.yMin) / (cal.yMax - cal.yMin)) * (H - 60);
    const plot = (fn: (x: number) => number, color: string) => {
      ctx.strokeStyle = color;
      ctx.lineWidth = 2.6;
      ctx.beginPath();
      for (let i = 0; i <= 320; i += 1) {
        const x = cal.xMin + ((cal.xMax - cal.xMin) * i) / 320;
        const y = fn(x);
        const px = xToPx(x);
        const py = yToPx(y);
        if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }
      ctx.stroke();
    };
    plot(demoCurveA, colorA);
    plot(demoCurveB, colorB);
    ctx.fillStyle = 'rgba(203,213,225,.75)';
    ctx.font = '12px ui-monospace, Consolas, monospace';
    ctx.fillText(`X: ${cal.xMin} → ${cal.xMax}`, W - 150, H - 18);
    ctx.fillText(`Y: ${cal.yMin} → ${cal.yMax}`, 8, 16);
  }, [cal, colorA, colorB]);

  const paint = useCallback(() => {
    const canvas = canvasRef.current;
    const src = sourceRef.current;
    if (!canvas || !src) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.drawImage(src, 0, 0);
    const b = dragRef.current
      ? null
      : box;
    if (b) {
      ctx.strokeStyle = '#f8fafc';
      ctx.setLineDash([6, 4]);
      ctx.lineWidth = 1.5;
      ctx.strokeRect(Math.min(b.x0, b.x1), Math.min(b.y0, b.y1), Math.abs(b.x1 - b.x0), Math.abs(b.y1 - b.y0));
      ctx.setLineDash([]);
    }
  }, [box]);

  useEffect(() => {
    if (!sourceRef.current) {
      sourceRef.current = document.createElement('canvas');
      sourceRef.current.width = W;
      sourceRef.current.height = H;
    }
    if (imageName.startsWith('内置示例')) drawDemo();
    paint();
  }, [drawDemo, paint, imageName]);

  const canvasPoint = (ev: React.PointerEvent<HTMLCanvasElement>) => {
    const rect = ev.currentTarget.getBoundingClientRect();
    return {
      x: ((ev.clientX - rect.left) / rect.width) * W,
      y: ((ev.clientY - rect.top) / rect.height) * H,
    };
  };

  const onPointerDown = (ev: React.PointerEvent<HTMLCanvasElement>) => {
    ev.currentTarget.setPointerCapture(ev.pointerId);
    const p = canvasPoint(ev);
    dragRef.current = { startX: p.x, startY: p.y };
    setBox({ x0: p.x, y0: p.y, x1: p.x, y1: p.y });
  };
  const onPointerMove = (ev: React.PointerEvent<HTMLCanvasElement>) => {
    if (!dragRef.current) return;
    const p = canvasPoint(ev);
    const next = { x0: dragRef.current.startX, y0: dragRef.current.startY, x1: p.x, y1: p.y };
    setBox(next);
    paint();
    const canvas = canvasRef.current; const ctx = canvas?.getContext('2d'); const src = sourceRef.current;
    if (canvas && ctx && src) {
      ctx.drawImage(src, 0, 0);
      ctx.strokeStyle = '#f8fafc'; ctx.setLineDash([6, 4]); ctx.lineWidth = 1.5;
      ctx.strokeRect(Math.min(next.x0, next.x1), Math.min(next.y0, next.y1), Math.abs(next.x1 - next.x0), Math.abs(next.y1 - next.y0));
      ctx.setLineDash([]);
    }
  };
  const onPointerUp = () => {
    const drag = dragRef.current;
    dragRef.current = null;
    if (!drag || !box) return;
    const w = Math.abs(box.x1 - box.x0);
    const h = Math.abs(box.y1 - box.y0);
    if (w < 12 || h < 12) {
      setMessage('框选区域太小，请拖拽覆盖一段完整曲线。');
      return;
    }
    const src = sourceRef.current;
    const ctx = src?.getContext('2d');
    if (!src || !ctx) return;
    const img = ctx.getImageData(0, 0, W, H);
    const a = digitizeColumns(img, box, cal, parseColorHex(colorA), tolerance);
    const b = digitizeColumns(img, box, cal, parseColorHex(colorB), tolerance);
    if (a.length < 4 || b.length < 4) {
      setPoints({ a: a.length, b: b.length });
      setResult(null);
      setMessage(`曲线 A 提取 ${a.length} 个点、曲线 B 提取 ${b.length} 个点；请确认框选范围与曲线颜色（可用取色框调整），或改用内置示例。`);
      return;
    }
    const cmp = compareCurves(a, b, 0.06);
    setPoints({ a: a.length, b: b.length });
    setResult(cmp);
    setMessage(`已从框选区域回溯 ${a.length + b.length} 个数据点，并完成自动寻峰与面积对比。`);
    paint();
  };

  const onFile = (ev: React.ChangeEvent<HTMLInputElement>) => {
    const file = ev.target.files?.[0];
    const src = sourceRef.current;
    const sctx = src?.getContext('2d');
    if (!file || !src || !sctx) return;
    const img = new Image();
    img.onload = () => {
      sctx.fillStyle = '#07111d';
      sctx.fillRect(0, 0, W, H);
      const scale = Math.min(W / img.width, H / img.height);
      const dw = img.width * scale; const dh = img.height * scale;
      sctx.drawImage(img, (W - dw) / 2, (H - dh) / 2, dw, dh);
      setImageName(`已载入图片：${file.name}`);
      setBox(null); setResult(null); setPoints(null);
      setMessage('图片已载入。请先按图设置 X/Y 标定范围与两条曲线颜色，再拖拽框选曲线区域。');
      paint();
    };
    img.src = URL.createObjectURL(file);
  };

  const exportCsv = () => {
    if (!result) return;
    const rows = ['curve,index,x,y,prominence'];
    result.aPeaks.forEach((p, i) => rows.push(`A,${i + 1},${p.x},${p.y},${p.prominence}`));
    result.bPeaks.forEach((p, i) => rows.push(`B,${i + 1},${p.x},${p.y},${p.prominence}`));
    rows.push(`# area,A,${result.aArea}`); rows.push(`# area,B,${result.bArea}`);
    const blob = new Blob([rows.join('\n') + '\n'], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = 'yanxu-curve-peaks.csv'; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  // 重新运行分析（在参数改动后）
  const analyzeAgain = () => {
    if (!box || !sourceRef.current) { setMessage('请先在图上拖拽框选一段曲线区域。'); return; }
    const ctx = sourceRef.current.getContext('2d');
    if (!ctx) return;
    const img = ctx.getImageData(0, 0, W, H);
    const a = digitizeColumns(img, box, cal, parseColorHex(colorA), tolerance);
    const b = digitizeColumns(img, box, cal, parseColorHex(colorB), tolerance);
    if (a.length < 4 || b.length < 4) {
      setPoints({ a: a.length, b: b.length }); setResult(null);
      setMessage(`曲线 A 提取 ${a.length} 个点、曲线 B 提取 ${b.length} 个点；请调整框选范围、标定范围或颜色容差。`);
      return;
    }
    setPoints({ a: a.length, b: b.length });
    setResult(compareCurves(a, b, 0.06));
    setMessage(`已按当前标定重新计算：A ${a.length} 点 / B ${b.length} 点。`);
  };

  return (
    <div style={panelStyle} data-testid="b05-curve-lab">
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', alignItems: 'center', marginBottom: 12 }}>
        <div>
          <div className="mono" style={{ fontSize: 11, color: 'var(--accent-primary, #38bdf8)' }}>B05 // CURVE EXTRACTOR LAB</div>
          <strong style={{ fontSize: 16 }}>曲线框选与自动寻峰（零配置前端）</strong>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <label className="btn btn-ghost btn-sm" style={{ cursor: 'pointer', margin: 0 }}>
            上传曲线图
            <input type="file" accept="image/*" onChange={onFile} style={{ display: 'none' }} />
          </label>
          <button type="button" style={btnStyle} onClick={() => { setImageName('内置示例：模拟双曲线光谱'); setBox(null); setResult(null); setPoints(null); setMessage('已重置为内置示例。拖拽框选一段区域开始分析。'); }}>重置示例</button>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit,minmax(140px,1fr))', gap: 8, marginBottom: 10 }}>
        <label style={fieldStyle}>X 起点<input style={inputStyle} type="number" value={cal.xMin} onChange={(e) => setCal({ ...cal, xMin: Number(e.target.value) })} /></label>
        <label style={fieldStyle}>X 终点<input style={inputStyle} type="number" value={cal.xMax} onChange={(e) => setCal({ ...cal, xMax: Number(e.target.value) })} /></label>
        <label style={fieldStyle}>Y 起点<input style={inputStyle} type="number" value={cal.yMin} onChange={(e) => setCal({ ...cal, yMin: Number(e.target.value) })} /></label>
        <label style={fieldStyle}>Y 终点<input style={inputStyle} type="number" value={cal.yMax} onChange={(e) => setCal({ ...cal, yMax: Number(e.target.value) })} /></label>
        <label style={fieldStyle}>曲线 A 颜色<input style={{ ...inputStyle, height: 34, padding: 2 }} type="color" value={colorA} onChange={(e) => setColorA(e.target.value)} /></label>
        <label style={fieldStyle}>曲线 B 颜色<input style={{ ...inputStyle, height: 34, padding: 2 }} type="color" value={colorB} onChange={(e) => setColorB(e.target.value)} /></label>
        <label style={fieldStyle}>颜色容差（0–160）<input style={inputStyle} type="number" min={0} max={160} value={tolerance} onChange={(e) => setTolerance(Math.max(0, Math.min(160, Number(e.target.value))))} /></label>
      </div>

      <div style={{ fontSize: 12, color: 'var(--text-secondary, #9fb4d9)', marginBottom: 6 }}>{imageName}</div>
      <canvas
        ref={canvasRef}
        width={W}
        height={H}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        style={{ width: '100%', height: 'auto', borderRadius: 12, border: '1px solid var(--border-subtle, rgba(148,163,184,.25))', cursor: 'crosshair', touchAction: 'none', display: 'block' }}
      />

      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center', marginTop: 10 }}>
        <button type="button" style={btnStyle} onClick={analyzeAgain}>按当前框选与标定重新计算</button>
        {box ? <span style={{ fontSize: 12, color: 'var(--text-muted, #8fa8d6)' }}>框选区域：x {Math.round(Math.min(box.x0, box.x1))}–{Math.round(Math.max(box.x0, box.x1))}px，y {Math.round(Math.min(box.y0, box.y1))}–{Math.round(Math.max(box.y0, box.y1))}px</span> : null}
      </div>
      <p style={{ fontSize: 13, color: 'var(--text-secondary, #9fb4d9)', margin: '10px 0 0' }}>{message}{points ? `（A ${points.a} 点 / B ${points.b} 点）` : ''}</p>

      {result ? (
        <div style={{ marginTop: 14 }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit,minmax(170px,1fr))', gap: 10, marginBottom: 12 }}>
            <div style={{ ...panelStyle, padding: 12 }}>
              <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>曲线 A 最高峰</div>
              <strong style={{ fontSize: 18 }}>{result.aHighest ? `x=${result.aHighest.x}, y=${result.aHighest.y}` : '—'}</strong>
              <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>峰数 {result.aPeaks.length} · 面积 {result.aArea}</div>
            </div>
            <div style={{ ...panelStyle, padding: 12 }}>
              <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>曲线 B 最高峰</div>
              <strong style={{ fontSize: 18 }}>{result.bHighest ? `x=${result.bHighest.x}, y=${result.bHighest.y}` : '—'}</strong>
              <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>峰数 {result.bPeaks.length} · 面积 {result.bArea}</div>
            </div>
            <div style={{ ...panelStyle, padding: 12 }}>
              <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>峰位差 / 面积差</div>
              <strong style={{ fontSize: 18 }}>{result.peakShift == null ? '—' : `Δx=${result.peakShift}`} · {result.areaDiffPct == null ? '—' : `${result.areaDiffPct}%`}</strong>
              <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>B − A 面积差 {result.areaDiff}</div>
            </div>
          </div>
          <div style={{ overflowX: 'auto' }}>
            <table className="res" style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12.5 }}>
              <thead><tr><th>曲线</th><th>#</th><th>峰位 x</th><th>峰值 y</th><th>显著度 prominence</th></tr></thead>
              <tbody>
                {result.aPeaks.map((p, i) => (<tr key={`a${i}`}><td>A</td><td>{i + 1}</td><td>{p.x}</td><td>{p.y}</td><td>{p.prominence}</td></tr>))}
                {result.bPeaks.map((p, i) => (<tr key={`b${i}`}><td>B</td><td>{i + 1}</td><td>{p.x}</td><td>{p.y}</td><td>{p.prominence}</td></tr>))}
              </tbody>
            </table>
          </div>
          <button type="button" style={{ ...btnStyle, marginTop: 10 }} onClick={exportCsv}>导出峰位 CSV</button>
        </div>
      ) : null}
    </div>
  );
}
