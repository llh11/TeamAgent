/**
 * B05 · 开源曲线交互框选与寻峰（确定性算法，浏览器与 Node 测试共用）。
 * - 把框选区域内的彩色像素回溯成原始数据点坐标（像素 → 数据坐标）
 * - 识别局部峰值（含 prominence 计算）
 * - 计算曲线下面积与两条曲线的峰位 / 面积差异
 * - 导出标准 CSV
 */
export interface CurvePoint {
  x: number;
  y: number;
}

export interface CurvePeak {
  index: number;
  x: number;
  y: number;
  prominence: number;
}

export interface PixelBox {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export interface Calibration {
  xMin: number;
  xMax: number;
  yMin: number;
  yMax: number;
}

export interface RGB {
  r: number;
  g: number;
  b: number;
}

export interface ImageLike {
  width: number;
  height: number;
  data: Uint8ClampedArray | Uint8Array;
}

export function gaussian(x: number, mu: number, sigma: number, amp: number): number {
  return amp * Math.exp(-((x - mu) ** 2) / (2 * sigma * sigma));
}

/** 内置示例：两条模拟光谱曲线（A 蓝 / B 橙），用于框中演示与自检。 */
export function demoCurveA(x: number): number {
  return 12 + gaussian(x, 3.2, 0.55, 42) + gaussian(x, 6.6, 0.7, 26) + 0.8 * Math.sin(x * 1.7);
}

export function demoCurveB(x: number): number {
  return 10 + gaussian(x, 3.7, 0.6, 30) + gaussian(x, 7.4, 0.62, 44) + 0.6 * Math.cos(x * 1.4);
}

/** 局部极大值 + prominence（与相邻更高峰之间的最小落差）。 */
export function findPeaks(series: CurvePoint[], minProminenceRatio = 0.08): CurvePeak[] {
  const n = series.length;
  if (n < 3) return [];
  const ys = series.map((p) => p.y);
  const span = Math.max(...ys) - Math.min(...ys);
  const minProm = Math.max(1e-9, span * Math.max(0, Math.min(1, minProminenceRatio)));
  const candidates: number[] = [];
  for (let i = 1; i < n - 1; i += 1) {
    if (ys[i] > ys[i - 1] && ys[i] >= ys[i + 1]) candidates.push(i);
  }
  if (!candidates.length) return [];
  const peaks: CurvePeak[] = [];
  for (const i of candidates) {
    const h = ys[i];
    // 向左找第一个更高的点，记录途中最低点
    let leftMin = h;
    let leftHigher = 0;
    for (let j = i - 1; j >= 0; j -= 1) {
      leftMin = Math.min(leftMin, ys[j]);
      if (ys[j] > h) { leftHigher = ys[j]; break; }
    }
    let rightMin = h;
    for (let j = i + 1; j < n; j += 1) {
      rightMin = Math.min(rightMin, ys[j]);
      if (ys[j] > h) break;
    }
    const prominence = h - Math.max(leftMin, rightMin, leftHigher ? Math.min(leftMin, leftHigher) : leftMin);
    if (prominence >= minProm) {
      peaks.push({ index: i, x: series[i].x, y: h, prominence: Number(prominence.toFixed(4)) });
    }
  }
  return peaks;
}

/** 梯形积分：曲线下面积。 */
export function areaUnderCurve(series: CurvePoint[]): number {
  if (series.length < 2) return 0;
  let area = 0;
  for (let i = 1; i < series.length; i += 1) {
    const dx = series[i].x - series[i - 1].x;
    area += ((series[i].y + series[i - 1].y) / 2) * dx;
  }
  return Number(area.toFixed(4));
}

export interface CurveComparison {
  aPeaks: CurvePeak[];
  bPeaks: CurvePeak[];
  aArea: number;
  bArea: number;
  areaDiff: number;
  areaDiffPct: number | null;
  aHighest: CurvePeak | null;
  bHighest: CurvePeak | null;
  peakShift: number | null;
}

export function compareCurves(a: CurvePoint[], b: CurvePoint[], minProminenceRatio = 0.08): CurveComparison {
  const aPeaks = findPeaks(a, minProminenceRatio);
  const bPeaks = findPeaks(b, minProminenceRatio);
  const aArea = areaUnderCurve(a);
  const bArea = areaUnderCurve(b);
  const highest = (peaks: CurvePeak[]) => peaks.reduce<CurvePeak | null>((best, p) => (!best || p.y > best.y ? p : best), null);
  const aHighest = highest(aPeaks);
  const bHighest = highest(bPeaks);
  return {
    aPeaks,
    bPeaks,
    aArea,
    bArea,
    areaDiff: Number((bArea - aArea).toFixed(4)),
    areaDiffPct: aArea !== 0 ? Number((((bArea - aArea) / Math.abs(aArea)) * 100).toFixed(2)) : null,
    aHighest,
    bHighest,
    peakShift: aHighest && bHighest ? Number((bHighest.x - aHighest.x).toFixed(4)) : null,
  };
}

function colorDistance(data: Uint8ClampedArray | Uint8Array, offset: number, rgb: RGB): number {
  const dr = data[offset] - rgb.r;
  const dg = data[offset + 1] - rgb.g;
  const db = data[offset + 2] - rgb.b;
  return Math.sqrt(dr * dr + dg * dg + db * db);
}

/**
 * 把框选区域内的指定颜色像素回溯为数据点。
 * 每一列取匹配像素的平均行号，再通过标定区间映射到 (x, y) 数据坐标。
 */
export function digitizeColumns(
  image: ImageLike,
  box: PixelBox,
  calibration: Calibration,
  rgb: RGB,
  tolerance = 80,
): CurvePoint[] {
  const x0 = Math.max(0, Math.floor(Math.min(box.x0, box.x1)));
  const x1 = Math.min(image.width - 1, Math.ceil(Math.max(box.x0, box.x1)));
  const y0 = Math.max(0, Math.floor(Math.min(box.y0, box.y1)));
  const y1 = Math.min(image.height - 1, Math.ceil(Math.max(box.y0, box.y1)));
  const points: CurvePoint[] = [];
  if (x1 <= x0 || y1 <= y0) return points;
  const xSpan = calibration.xMax - calibration.xMin;
  const ySpan = calibration.yMax - calibration.yMin;
  for (let col = x0; col <= x1; col += 1) {
    let sumRow = 0;
    let hits = 0;
    for (let row = y0; row <= y1; row += 1) {
      const offset = (row * image.width + col) * 4;
      if ((image.data[offset + 3] ?? 255) < 32) continue;
      if (colorDistance(image.data, offset, rgb) <= tolerance) {
        sumRow += row;
        hits += 1;
      }
    }
    if (!hits) continue;
    const meanRow = sumRow / hits;
    const x = calibration.xMin + ((col - x0) / Math.max(1, x1 - x0)) * xSpan;
    const y = calibration.yMax - ((meanRow - y0) / Math.max(1, y1 - y0)) * ySpan;
    points.push({ x: Number(x.toFixed(4)), y: Number(y.toFixed(4)) });
  }
  return points;
}

export function curvesToCsv(a: CurvePoint[], b: CurvePoint[], labelA = 'curve_a', labelB = 'curve_b'): string {
  const lines = ['x,' + labelA + ',' + labelB];
  const n = Math.max(a.length, b.length);
  for (let i = 0; i < n; i += 1) {
    lines.push(`${a[i]?.x ?? b[i]?.x ?? ''},${a[i]?.y ?? ''},${b[i]?.y ?? ''}`);
  }
  return lines.join('\n') + '\n';
}

export function parseColorHex(hex: string): RGB {
  const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex.trim());
  if (!m) return { r: 56, g: 189, b: 248 };
  return { r: parseInt(m[1], 16), g: parseInt(m[2], 16), b: parseInt(m[3], 16) };
}
