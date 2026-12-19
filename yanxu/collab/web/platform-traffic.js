const platformTraffic = (() => {
  const byId = id => document.getElementById(id);
  const levels = ['country', 'region', 'city', 'district'];
  const levelNames = ['国家或地区', '省级地区', '城市', '区县'];
  const unknown = ['归属地未知', '未细分省州', '未细分城市', '未细分区县'];
  const days = byId('pf-traffic-days');
  const from = byId('pf-date-from');
  const to = byId('pf-date-to');
  const order = byId('pf-visit-order');
  const range = byId('pf-date-range');
  const dateError = byId('pf-date-error');
  const map = byId('pf-map');
  const full = byId('pf-map-full');
  const path = byId('pf-traffic-path');
  const status = byId('pf-traffic-status');
  const visitRows = byId('pf-visit-rows');
  const visitStatus = byId('pf-visit-status');
  const count = new Intl.NumberFormat('zh-CN');
  const time = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
  });
  let scope = [];
  let page = 1;
  let areaRequest = 0;
  let visitRequest = 0;
  let snapshot = null;
  let period = {days: days.value};
  let username = '';

  function params() {
    const query = new URLSearchParams(period);
    scope.forEach((area, index) => query.set(levels[index], area.value));
    if (username) query.set('username', username);
    return query;
  }

  function changeScope(next) {
    scope = next;
    exitFullscreenIfNeeded();
    refresh();
    path.lastElementChild.focus();
  }

  function renderPath() {
    path.replaceChildren();
    const names = ['全部地区', ...scope.map(area => area.label)];
    names.forEach((name, index) => {
      if (index) {
        const separator = document.createElement('span');
        separator.textContent = '›';
        separator.setAttribute('aria-hidden', 'true');
        path.append(separator);
      }
      const active = index === names.length - 1;
      const item = document.createElement(active ? 'strong' : 'button');
      item.textContent = name;
      if (active) {
        item.tabIndex = -1;
        item.setAttribute('aria-current', 'location');
      } else {
        item.type = 'button';
        item.onclick = () => changeScope(scope.slice(0, index));
      }
      path.append(item);
    });
    byId('pf-visits-scope').textContent = scope.map(area => area.label).join(' · ') || '全部地区';
  }

  function selectArea(row) {
    changeScope([...scope, {value: row.value, label: row.label || unknown[scope.length]}]);
  }

  function areaButton(row, max) {
    const button = document.createElement('button');
    const label = document.createElement('span');
    const views = document.createElement('strong');
    button.type = 'button';
    label.textContent = row.label || unknown[scope.length];
    views.textContent = count.format(row.views);
    button.append(label, views);
    button.setAttribute('aria-label', label.textContent + '，' + views.textContent + ' 次浏览');
    button.style.setProperty('--share', (row.views / max * 100) + '%');
    button.onclick = () => selectArea(row);
    return button;
  }

  function showAreaStatus(message) {
    status.hidden = !message;
    status.textContent = message;
  }

  async function loadAreas() {
    const current = ++areaRequest;
    const depth = scope.length;
    const group = byId('pf-traffic-group');
    const metric = byId('pf-traffic-count');
    const rank = byId('pf-traffic-rank');
    const empty = byId('pf-rank-empty');
    const body = byId('pf-map-body');
    const meta = byId('pf-map-meta');
    const leaf = depth === levels.length || scope.some(area => !area.value);
    group.textContent = leaf ? '当前地区' : '有访问的' + levelNames[depth];
    const hint = byId('pf-map-hint');
    hint.textContent = '点击地图上的地区查看下一级与访问明细';
    byId('pf-traffic-views').textContent = byId('pf-traffic-details').textContent = metric.textContent = '—';
    platformMap.clear();
    rank.replaceChildren();
    body.hidden = true;
    body.classList.remove('has-map');
    byId('pf-map-legend').hidden = true;
    byId('pf-map-world-source').hidden = true;
    byId('pf-map-regional-source').hidden = true;
    meta.textContent = '';
    showAreaStatus('正在读取地区统计…');
    try {
      const data = await api('/api/platform/traffic/areas?' + params());
      if (current !== areaRequest) return;
      byId('pf-traffic-views').textContent = count.format(data.views);
      byId('pf-traffic-details').textContent = count.format(data.detail_views);
      metric.textContent = leaf ? scope.at(-1).label : count.format(data.rows.filter(row => row.value).length);
      for (const row of data.rows) {
        const item = document.createElement('li');
        item.append(areaButton(row, Math.max(1, data.rows[0]?.views || 0)));
        rank.append(item);
      }
      byId('pf-rank-title').textContent = leaf ? '当前地区' : '浏览量排行';
      empty.hidden = data.rows.length > 0;
      empty.textContent = leaf ? scope.at(-1).label + ' · ' + count.format(data.views) + ' 次浏览' :
        '当前范围暂无下一级访问数据';
      showAreaStatus('正在读取地图边界…');
      const historical = Math.max(0, data.views - data.detail_views);
      meta.textContent = (data.from_day ? data.from_day + ' 至 ' + data.to_day : '截至 ' + data.to_day) + ' · 归属地为估算' +
        (historical ? ' · ' + count.format(historical) + ' 次只有历史汇总' : '') +
        (data.detail_from_day && period.days === 'all' ? ' · 明细最早 ' + data.detail_from_day : '');
      try {
        const geography = await platformMap.geometry(scope, data.rows);
        if (current !== areaRequest) return;
        body.hidden = false;
        body.classList.add('has-map');
        byId('pf-map-legend').hidden = !!geography.selected;
        byId('pf-map-world-source').hidden = scope[0]?.value === 'CN';
        byId('pf-map-regional-source').hidden = scope[0]?.value === 'CN';
        platformMap.show(geography, selectArea, data.views, scope);
        showAreaStatus('');
        if (leaf || geography?.selected) hint.textContent = '当前地区的访问记录见下方';
      } catch (error) {
        if (current !== areaRequest) return;
        body.hidden = !data.rows.length;
        showAreaStatus('地图边界加载失败，可刷新重试。');
      }
    } catch (error) {
      if (current === areaRequest) showAreaStatus('地区统计加载失败。' + error.message);
    }
  }

  async function loadVisits() {
    const current = ++visitRequest;
    const pagination = byId('pf-visit-pagination');
    pagination.hidden = true;
    visitRows.replaceChildren();
    visitStatus.textContent = '正在读取访问明细…';
    try {
      const query = params();
      query.set('page', page);
      query.set('order', order.value);
      if (snapshot) {
        query.set('anchor', snapshot.anchor);
        query.set('days', 'custom');
        query.set('from', snapshot.from_day || '');
        query.set('to', snapshot.to_day);
      }
      const data = await api('/api/platform/traffic/visits?' + query);
      if (current !== visitRequest) return;
      for (const visit of data.rows) {
        const row = visitRows.insertRow();
        const values = [time.format(visit.ts * 1000), visit.ip, visit.location.join(' · ') || '未知',
          visit.username || '', visit.interface];
        for (const value of values) row.insertCell().textContent = value;
      }
      visitStatus.textContent = data.total ? '共 ' + count.format(data.total) + ' 条' : '所选条件下暂无访问明细。';
      page = data.page;
      snapshot = data;
      pagination.hidden = data.pages <= 1;
      byId('pf-visit-page').textContent = data.page + ' / ' + data.pages;
      byId('pf-visit-prev').disabled = data.page <= 1;
      byId('pf-visit-next').disabled = data.page >= data.pages;
    } catch (error) {
      if (current === visitRequest) visitStatus.textContent = '访问明细加载失败。' + error.message;
    }
  }

  function refresh() {
    page = 1;
    snapshot = null;
    renderPath();
    loadAreas();
    loadVisits();
  }

  function applyPeriod() {
    dateError.textContent = '';
    if (days.value === 'custom' && (!from.value && !to.value || from.value && to.value && from.value > to.value)) {
      dateError.textContent = '请选择有效的起止日期';
      return;
    }
    period = days.value === 'custom' ? {days: 'custom', from: from.value, to: to.value} : {days: days.value};
    refresh();
  }

  function setAccount(account) {
    username = account;
    byId('pf-traffic-account').hidden = !username;
    byId('pf-traffic-username').textContent = username;
  }

  function exitFullscreenIfNeeded() {
    if (document.fullscreenElement === map && (scope.length === levels.length || scope.some(area => !area.value))) {
      document.exitFullscreen().catch(() => {});
    }
  }

  full.hidden = !document.fullscreenEnabled;
  full.onclick = async () => {
    try {
      if (document.fullscreenElement === map) await document.exitFullscreen();
      else await map.requestFullscreen();
    } catch (error) {
      toast('当前浏览器无法切换全屏', true);
    }
  };
  map.addEventListener('fullscreenchange', () => {
    full.textContent = document.fullscreenElement === map ? '退出全屏' : '全屏';
  });
  days.onchange = () => {
    range.hidden = days.value !== 'custom';
    dateError.textContent = '';
    if (range.hidden || from.value || to.value) applyPeriod();
  };
  byId('pf-date-apply').onclick = applyPeriod;
  byId('pf-traffic-refresh').onclick = applyPeriod;
  byId('pf-traffic-clear-account').onclick = () => { setAccount(''); refresh(); };
  order.onchange = () => { page = 1; snapshot = null; loadVisits(); };
  byId('pf-visit-prev').onclick = () => { page--; loadVisits(); };
  byId('pf-visit-next').onclick = () => { page++; loadVisits(); };
  return {
    open: refresh,
    forAccount(account) {
      setAccount(account);
      scope = [];
      days.value = 'all';
      range.hidden = true;
      period = {days: 'all'};
    }
  };
})();
