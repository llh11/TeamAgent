const platformMap = (() => {
  const byId = id => document.getElementById(id);
  const view = byId('pf-map-view');
  const canvas = byId('pf-map-canvas');
  const context = canvas.getContext('2d');
  const tooltip = byId('pf-map-tooltip');
  const zoomIn = byId('pf-map-in');
  const zoomOut = byId('pf-map-out');
  const reset = byId('pf-map-reset');
  const countrySelect = byId('pf-map-country');
  const colors = ['#e7eef2', '#d4e6fa', '#adcff3', '#79aee8', '#367bc7', '#174d9c'];
  const formatter = new Intl.NumberFormat('zh-CN');
  const cache = new Map();
  const paths = new WeakMap();
  const camera = {zoom: 1, x: 0, y: 0};
  const maxZoom = 5;
  let layer = null;
  let items = [];
  let highlighted = null;
  let drag = null;
  let frame = null;

  function load(code) {
    if (!cache.has(code)) {
      const request = fetch('/s/traffic-map/' + code + '.json?v=2')
        .then(response => {
          if (!response.ok) throw Error('地图边界加载失败');
          return response.json();
        })
        .catch(error => {
          cache.delete(code);
          throw error;
        });
      cache.set(code, request);
    }
    return cache.get(code);
  }

  function matches(area, label) {
    return area.name === label || area.short === label;
  }

  function footprint(area, selected = area) {
    return {layer: {bounds: area.bounds, features: [area]}, visits: [], selected};
  }

  function normalized(value) {
    return value.normalize('NFKD').toLowerCase().replace(/\p{M}/gu, '').replace(/[^\p{L}\p{N}]/gu, '');
  }

  function subdivision(layer, row) {
    const key = row.value.toUpperCase();
    if (!key) return null;
    const coded = layer.features.find(area => area.code === key || area.code === layer.country + '-' + key);
    if (coded) return coded;
    const names = new Set([normalized(row.value), normalized(row.label)]);
    names.delete('');
    const candidates = layer.features.filter(area => area.aliases.some(alias => names.has(normalized(alias))));
    return candidates.length === 1 ? candidates[0] : null;
  }

  async function countryGeometry(scope, visits) {
    const code = scope[0].value;
    if (/^[A-Z]{2}$/.test(code)) {
      const layer = await load('countries/' + code).catch(() => null);
      if (layer) {
        layer.country = code;
        if (scope.length === 1 && layer.features.length) return {layer, visits};
        const province = scope[1] ? subdivision(layer, scope[1]) : null;
        return footprint(province || layer.outline, scope.length === 1 ? layer.outline : scope.length === 2 ? province : null);
      }
    }
    const world = await load('world');
    const area = world.features.find(feature => feature.code === code);
    return area ? footprint(area, scope.length === 1 ? area : null) : {layer: world, visits: []};
  }

  async function geometry(scope, visits) {
    if (!scope.length) return {layer: await load('world'), visits};
    if (scope[0].value !== 'CN') return countryGeometry(scope, visits);
    const china = await load('china');
    if (scope.length === 1) return {layer: china, visits};
    const province = china.features.find(area => matches(area, scope[1].label));
    if (!province) return {layer: china, visits: []};
    const division = await load(province.code);
    if (scope.length === 2) return {layer: division.cities, visits};
    const city = division.cities.features.find(area => matches(area, scope[2].label));
    if (!city) return footprint(province, null);
    const districts = division.districts[city.code];
    if (scope.length === 3 && districts) return {layer: districts, visits};
    const selected = scope.length === 3 ? city : districts?.features.find(area => matches(area, scope[3].label));
    return selected ? footprint(selected) : footprint(city, null);
  }

  function shape(area) {
    if (!paths.has(area)) {
      const path = new Path2D();
      for (const ring of area.rings) {
        path.moveTo(ring[0], ring[1]);
        for (let i = 2; i < ring.length; i += 2) path.lineTo(ring[i], ring[i + 1]);
        path.closePath();
      }
      paths.set(area, path);
    }
    return paths.get(area);
  }

  function fit(bounds, width, height, padding, zoom = 1, shiftX = 0, shiftY = 0) {
    const [left, top, right, bottom] = bounds;
    const scale = Math.min((width - padding * 2) / Math.max(.0001, right - left),
      (height - padding * 2) / Math.max(.0001, bottom - top)) * zoom;
    return {scale, x: width / 2 - (left + right) * scale / 2 + shiftX,
      y: height / 2 - (top + bottom) * scale / 2 + shiftY};
  }

  function paintAreas(areas, projection, thin = false) {
    context.save();
    context.translate(projection.x, projection.y);
    context.scale(projection.scale, projection.scale);
    for (const item of areas) {
      context.fillStyle = colors[item.heat];
      context.fill(shape(item.area), 'evenodd');
    }
    context.lineWidth = (thin ? .35 : .8) / projection.scale;
    context.strokeStyle = thin ? '#8ca8bb' : '#91aec3';
    for (const item of areas) context.stroke(shape(item.area));
    if (highlighted && !thin) {
      context.strokeStyle = '#103d79';
      context.lineWidth = 2 / projection.scale;
      context.stroke(shape(highlighted.area));
    }
    context.restore();
  }

  function paintLabels(width, height, projection) {
    const taken = [];
    const compact = width < 540;
    const fontSize = compact ? 10 : 12;
    const pad = compact ? 4 : 5;
    context.font = '600 ' + fontSize + 'px "Microsoft YaHei UI", "PingFang SC", sans-serif';
    context.textAlign = 'center';
    context.textBaseline = 'middle';
    const ordered = [...items].sort((a, b) => b.views - a.views);
    for (const item of ordered) {
      if (!item.views && ((layer.world && !['GL', 'AQ'].includes(item.area.code)) || (compact && layer.inset))) continue;
      const area = item.area;
      const x = area.label[0] * projection.scale + projection.x;
      const y = area.label[1] * projection.scale + projection.y - (isMarker(item, projection) ? 10 : 0);
      const label = area.short + (item.views ? ' ' + formatter.format(item.views) : '');
      const half = context.measureText(label).width / 2 + pad;
      const box = [x - half, y - fontSize, x + half, y + fontSize];
      if (box[0] < 2 || box[1] < 2 || box[2] > width - 2 || box[3] > height - 2 ||
          taken.some(other => box[0] < other[2] && box[2] > other[0] && box[1] < other[3] && box[3] > other[1])) continue;
      taken.push(box);
      context.lineWidth = 2.4;
      context.strokeStyle = item.heat >= 4 ? '#153d72' : '#f6fbff';
      context.fillStyle = item.heat >= 4 ? '#fff' : '#244b68';
      context.strokeText(label, x, y);
      context.fillText(label, x, y);
    }
  }

  function insetSize(width, height) {
    const compact = width < 500;
    const w = compact ? 61 : 93;
    const h = compact ? 83 : 113;
    return {x: compact ? 9 : width - w - 9, y: height - h - 9, w, h};
  }

  function paintInset(width, height) {
    const {x, y, w, h} = insetSize(width, height);
    const projection = fit(layer.inset.bounds, w, h - 12, 5);
    context.save();
    context.translate(x, y);
    context.beginPath();
    context.rect(0, 0, w, h - 11);
    context.clip();
    context.fillStyle = '#f5faff';
    context.fillRect(0, 0, w, h);
    paintAreas(items, projection, true);
    context.strokeStyle = '#456680';
    context.lineWidth = .8;
    for (const line of layer.inset.lines) {
      context.beginPath();
      context.moveTo(projection.x + line[0] * projection.scale, projection.y + line[1] * projection.scale);
      for (let i = 2; i < line.length; i += 2) {
        context.lineTo(projection.x + line[i] * projection.scale, projection.y + line[i + 1] * projection.scale);
      }
      context.stroke();
    }
    context.restore();
    context.fillStyle = '#f5faff';
    context.fillRect(x, y + h - 11, w, 11);
    context.lineWidth = .75;
    context.strokeStyle = '#9fb8cb';
    context.strokeRect(x + .5, y + .5, w - 1, h - 1);
    context.font = '9px "Microsoft YaHei UI", sans-serif';
    context.fillStyle = '#355870';
    context.textAlign = 'center';
    context.textBaseline = 'middle';
    context.fillText('南海诸岛', x + w / 2, y + h - 5.5);
  }

  function hideTooltip() {
    tooltip.hidden = true;
  }

  function isMarker(item, projection) {
    if (!layer.world || !item.row || (!item.views && camera.zoom < 2)) return false;
    const [left, top, right, bottom] = item.area.bounds;
    return Math.max(right - left, bottom - top) * projection.scale < 10;
  }

  function paintMarkers(projection) {
    for (const item of items) {
      if (!isMarker(item, projection)) continue;
      const [x, y] = item.area.label;
      context.beginPath();
      context.arc(projection.x + x * projection.scale, projection.y + y * projection.scale,
        item === highlighted ? 5 : 3.5, 0, 2 * Math.PI);
      context.fillStyle = colors[item.views ? Math.max(3, item.heat) : 2];
      context.strokeStyle = item === highlighted ? '#103d79' : '#fff';
      context.lineWidth = 1.4;
      context.fill();
      context.stroke();
    }
  }

  function draw() {
    if (!layer || view.hidden) return;
    const width = canvas.clientWidth, height = canvas.clientHeight;
    if (!width || !height) return;
    view.dataset.compact = String(width < 500);
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const pixelsWide = Math.round(width * dpr), pixelsHigh = Math.round(height * dpr);
    if (canvas.width !== pixelsWide || canvas.height !== pixelsHigh) {
      canvas.width = pixelsWide;
      canvas.height = pixelsHigh;
    }
    const projection = fit(layer.bounds, width, height, width < 500 ? 13 : 24, camera.zoom, camera.x, camera.y);
    frame = {width, height, projection};
    context.setTransform(dpr, 0, 0, dpr, 0, 0);
    context.clearRect(0, 0, width, height);
    if (layer.outline) paintAreas([{area: layer.outline, heat: 0}], projection, true);
    paintAreas(items, projection);
    if (layer.world) paintMarkers(projection);
    paintLabels(width, height, projection);
    if (layer.inset && camera.zoom === 1) paintInset(width, height);
  }

  function drawFocus(item) {
    if (highlighted !== item) {
      highlighted = item;
      canvas.dataset.active = item?.row ? 'true' : 'false';
      draw();
    }
  }

  function hit(x, y) {
    if (!frame) return null;
    const {width, height, projection} = frame;
    if (layer.inset && camera.zoom === 1) {
      const inset = insetSize(width, height);
      if (x >= inset.x && x <= inset.x + inset.w && y >= inset.y && y <= inset.y + inset.h) return null;
    }
    const px = (x - projection.x) / projection.scale;
    const py = (y - projection.y) / projection.scale;
    if (layer.world) {
      let nearest = null, radius = 7 / projection.scale;
      for (const item of items) {
        if (!isMarker(item, projection)) continue;
        const distance = Math.hypot(px - item.area.label[0], py - item.area.label[1]);
        if (distance < radius) {
          nearest = item;
          radius = distance;
        }
      }
      if (nearest) return nearest;
    }
    context.save();
    context.resetTransform();
    const item = items.find(({area}) => px >= area.bounds[0] && px <= area.bounds[2] &&
      py >= area.bounds[1] && py <= area.bounds[3] && context.isPointInPath(shape(area), px, py, 'evenodd'));
    context.restore();
    return item || null;
  }

  function showTooltip(item, x, y) {
    tooltip.textContent = (item.row?.label || item.area.name) + ' · ' + formatter.format(item.views) + ' 次浏览';
    tooltip.hidden = false;
    tooltip.style.left = Math.max(6, Math.min(frame.width - tooltip.offsetWidth - 6, x + 12)) + 'px';
    tooltip.style.top = Math.max(6, Math.min(frame.height - tooltip.offsetHeight - 6, y - 32)) + 'px';
  }

  function moveCamera(zoom, x = 0, y = 0) {
    camera.zoom = zoom;
    const limitX = frame ? frame.width * zoom / 2 : 0;
    const limitY = frame ? frame.height * zoom / 2 : 0;
    camera.x = zoom === 1 ? 0 : Math.max(-limitX, Math.min(limitX, x));
    camera.y = zoom === 1 ? 0 : Math.max(-limitY, Math.min(limitY, y));
    canvas.dataset.zoomed = String(zoom > 1);
    zoomIn.disabled = zoom === maxZoom;
    zoomOut.disabled = reset.disabled = zoom === 1;
    hideTooltip();
    highlighted = null;
    canvas.dataset.active = 'false';
    draw();
  }

  function zoom(factor) {
    const next = Math.max(1, Math.min(maxZoom, camera.zoom * factor));
    const ratio = next / camera.zoom;
    moveCamera(next, camera.x * ratio, camera.y * ratio);
  }

  zoomIn.onclick = () => zoom(1.5);
  zoomOut.onclick = () => zoom(1 / 1.5);
  reset.onclick = () => moveCamera(1);
  new ResizeObserver(draw).observe(view);
  canvas.addEventListener('pointermove', event => {
    if (drag) {
      const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
      if (!drag.moved && Math.hypot(dx, dy) < 5) return;
      drag.moved = true;
      moveCamera(camera.zoom, drag.cameraX + dx, drag.cameraY + dy);
      return;
    }
    const item = hit(event.offsetX, event.offsetY);
    drawFocus(item);
    if (item) showTooltip(item, event.offsetX, event.offsetY);
    else hideTooltip();
  });
  canvas.addEventListener('pointerleave', () => {
    if (drag) return;
    drawFocus(null);
    hideTooltip();
  });
  canvas.addEventListener('pointerdown', event => {
    if (camera.zoom === 1 || !event.isPrimary || event.button !== 0) return;
    canvas.setPointerCapture(event.pointerId);
    drag = {x: event.clientX, y: event.clientY, cameraX: camera.x, cameraY: camera.y, moved: false};
  });
  canvas.addEventListener('pointercancel', () => { drag = null; });
  canvas.addEventListener('pointerup', event => {
    const moved = drag?.moved;
    drag = null;
    if (moved || !event.isPrimary || event.button !== 0) return;
    const item = hit(event.offsetX, event.offsetY);
    if (item?.row) item.select(item.row);
    else if (item) showTooltip(item, event.offsetX, event.offsetY);
  });

  function show(data, onSelect, views, scope) {
    layer = data.layer;
    const max = Math.max(1, ...data.visits.map(row => row.views), data.selected ? views : 0);
    const countryRows = new Map(layer.world ? data.visits.map(row => [row.value, row]) : []);
    const regionRows = new Map();
    if (layer.country) {
      for (const row of data.visits) {
        const region = subdivision(layer, row);
        if (region) regionRows.set(region, row);
      }
    }
    items = layer.features.map(area => {
      const sample = layer.world ? countryRows.get(area.code) :
        layer.country ? regionRows.get(area) : data.visits.find(entry => matches(area, entry.label));
      const row = sample || (layer.world && !scope.length && /^[A-Z]{2}$/.test(area.code) ? {value: area.code, label: area.name} : null);
      const total = data.selected ? views : (row?.views || 0);
      const heat = total ? Math.ceil(Math.log1p(total) / Math.log1p(max) * 5) : 0;
      return {area, row, views: total, heat, select: onSelect};
    });
    countrySelect.hidden = !!scope.length;
    if (!countrySelect.hidden) {
      const options = items.filter(item => item.row).sort((a, b) => a.area.name.localeCompare(b.area.name, 'zh'));
      countrySelect.replaceChildren(new Option('选择国家或地区', ''), ...options.map(item => new Option(item.area.name, item.area.code)));
      countrySelect.onchange = () => {
        const item = items.find(entry => entry.area.code === countrySelect.value);
        if (item?.row) onSelect(item.row);
      };
    }
    view.dataset.world = String(!!layer.world);
    canvas.setAttribute('aria-label', (scope.at(-1)?.label || '世界') + '访问热力地图。');
    view.hidden = false;
    moveCamera(1);
  }

  function clear() {
    layer = null;
    frame = null;
    drag = null;
    highlighted = null;
    view.hidden = true;
    countrySelect.hidden = true;
    hideTooltip();
  }

  return {geometry, show, clear};
})();
