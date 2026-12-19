import test from 'node:test';
import assert from 'node:assert/strict';
import {
  areaUnderCurve,
  compareCurves,
  demoCurveA,
  demoCurveB,
  digitizeColumns,
  findPeaks,
  parseColorHex,
} from '../src/lib/curveLab.ts';

function sample(fn, n = 200, x0 = 0, x1 = 10) {
  const pts = [];
  for (let i = 0; i <= n; i += 1) {
    const x = x0 + ((x1 - x0) * i) / n;
    pts.push({ x, y: fn(x) });
  }
  return pts;
}

test('demo curves: peaks and area comparison are deterministic', () => {
  const a = sample(demoCurveA);
  const b = sample(demoCurveB);
  const peaksA = findPeaks(a, 0.08);
  const peaksB = findPeaks(b, 0.08);
  assert.equal(peaksA.length, 2);
  assert.equal(peaksB.length, 2);
  assert.ok(Math.abs(peaksA[0].x - 3.2) < 0.15, `A 主峰 x=${peaksA[0].x}`);
  assert.ok(Math.abs(peaksB[1].x - 7.4) < 0.15, `B 主峰 x=${peaksB[1].x}`);
  const cmp = compareCurves(a, b, 0.08);
  assert.ok(cmp.aArea > 0 && cmp.bArea > 0);
  assert.ok(cmp.peakShift > 3);
  assert.ok(cmp.areaDiffPct !== null);
});

test('area under a constant line equals width * height', () => {
  const pts = [{ x: 0, y: 5 }, { x: 2, y: 5 }, { x: 4, y: 5 }];
  assert.equal(areaUnderCurve(pts), 20);
});

test('digitizeColumns maps colored pixels back to calibrated data coordinates', () => {
  // 21x11 白色背景图，在每列中间行画一条蓝色水平线（第 5 行 = y 中值）
  const width = 21, height = 11;
  const data = new Uint8ClampedArray(width * height * 4).fill(255);
  for (let col = 0; col < width; col += 1) {
    const row = 5;
    const off = (row * width + col) * 4;
    data[off] = 56; data[off + 1] = 189; data[off + 2] = 248; data[off + 3] = 255;
  }
  const pts = digitizeColumns(
    { width, height, data },
    { x0: 0, y0: 0, x1: 20, y1: 10 },
    { xMin: 0, xMax: 10, yMin: 0, yMax: 10 },
    parseColorHex('#38bdf8'),
    60,
  );
  assert.equal(pts.length, 21);
  assert.ok(Math.abs(pts[0].x - 0) < 1e-6 && Math.abs(pts[20].x - 10) < 1e-6);
  assert.ok(Math.abs(pts[10].y - 5) < 1e-6, `mid y=${pts[10].y}`);
  for (const p of pts) assert.ok(Math.abs(p.y - 5) < 1e-6);
});
