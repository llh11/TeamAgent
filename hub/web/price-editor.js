/* Structured token pricing used by team settings and the website administration page. */
const PRICE_KINDS = {input: '普通输入', output: '输出', cache_read: '缓存读取', cache_write: '缓存写入'};

function createPricingEditor(root, addButton) {
  const buttonClass = addButton.className;
  const days = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
  const timezones = ['Asia/Shanghai', 'UTC', ...(Intl.supportedValuesOf?.('timeZone') || ['Asia/Hong_Kong', 'Asia/Tokyo', 'Europe/London', 'America/New_York'])];
  const models = document.createElement('datalist');
  models.id = `${root.id}-models`;
  root.after(models);
  const button = (text, attr) => `<button type="button" class="${esc(buttonClass)}" ${attr}>${text}</button>`;
  const fields = (rate, fallback = false) => `<div class="price-fields">${Object.entries(PRICE_KINDS).map(([k, label]) =>
    `<label>${label}<input type="number" data-rate="${k}" min="0" step="any" value="${esc(rate[k] ?? '')}" placeholder="${fallback ? '沿用基础价' : '未设置'}"></label>`).join('')}</div>`;

  function addPeriod(card, p = {}, focus = false) {
    const period = document.createElement('fieldset');
    period.className = 'price-period';
    period.innerHTML = `<legend>分时规则</legend><div class="price-line"><label>时段名称<input data-p="name" maxlength="80" placeholder="例如夜间优惠" value="${esc(p.name ?? '')}"></label>${button('删除时段', 'data-remove')}</div>
      <div class="price-fields"><label>开始时间<input type="time" data-p="start" value="${esc(p.start || '00:00')}"></label><label>结束时间<input type="time" data-p="end" value="${esc(p.end || '00:00')}"></label><label>生效日期<input type="date" data-p="effective_from" value="${esc(p.effective_from ?? '')}"></label><label>截止日期<input type="date" data-p="effective_to" value="${esc(p.effective_to ?? '')}"></label></div>
      <fieldset class="price-days"><legend>适用星期</legend>${days.map((day, i) => `<label><input type="checkbox" data-weekday="${i + 1}" ${!p.weekdays || p.weekdays.includes(i + 1) ? 'checked' : ''}>${day}</label>`).join('')}</fieldset>
      ${fields(p, true)}`;
    period.querySelector('[data-remove]').onclick = () => period.remove();
    card.querySelector('.price-periods').append(period);
    if (focus) period.querySelector('[data-p="name"]').focus();
  }

  function addPrice(model = '', rate = {}, focus = false) {
    const card = document.createElement('fieldset');
    card.className = 'price-card';
    const zones = [...new Set([...timezones, rate.timezone || 'Asia/Shanghai'])];
    card.innerHTML = `<legend>价格设置</legend><div class="price-line"><label>适用范围<select data-scope><option value="model">指定模型</option><option value="all" ${model === '*' ? 'selected' : ''}>通用价格</option></select></label>
      <label data-model-field>模型名或前缀<input data-model list="${esc(models.id)}" placeholder="选择或填写模型名" value="${esc(model === '*' ? '' : model)}"></label>${button('删除价格', 'data-remove')}</div>
      <label class="price-check"><input type="checkbox" data-enabled ${rate.enabled ? 'checked' : ''}>启用计费</label>
      <div class="price-meta"><label>币种<select data-currency><option value="CNY">人民币（CNY）</option><option value="USD" ${rate.currency === 'USD' ? 'selected' : ''}>美元（USD）</option></select></label>
      <label>1 美元折合人民币<input data-fx type="number" min="0" step="any" value="${esc(rate.cny_per_unit ?? 1)}"></label>
      <label>计价时区<select data-zone>${zones.map(z => `<option ${z === (rate.timezone || 'Asia/Shanghai') ? 'selected' : ''}>${esc(z)}</option>`).join('')}</select></label></div>
      ${fields(rate)}<div class="price-periods"></div>${button('添加分时规则', 'data-add-period')}`;
    const scope = card.querySelector('[data-scope]');
    const currency = card.querySelector('[data-currency]');
    const fx = card.querySelector('[data-fx]');
    scope.onchange = () => { card.querySelector('[data-model-field]').hidden = scope.value === 'all'; };
    currency.onchange = () => { fx.disabled = currency.value === 'CNY'; };
    scope.onchange(); currency.onchange();
    card.querySelector('[data-remove]').onclick = () => card.remove();
    card.querySelector('[data-add-period]').onclick = () => addPeriod(card, {}, true);
    root.append(card);
    (rate.periods || []).forEach(p => addPeriod(card, p));
    if (focus) card.querySelector('[data-model]').focus();
  }

  function read() {
    const entries = new Map();
    const rates = el => Object.fromEntries([...el.querySelectorAll(':scope > .price-fields [data-rate]')].map(e => [e.dataset.rate, e.value === '' ? null : e.valueAsNumber]));
    for (const card of root.querySelectorAll('.price-card')) {
      const val = selector => card.querySelector(selector).value;
      const model = val('[data-scope]') === 'all' ? '*' : val('[data-model]').trim();
      const enabled = card.querySelector('[data-enabled]').checked;
      const base = rates(card);
      const rules = [...card.querySelectorAll('.price-period')];
      if ([...card.querySelectorAll('input[type=number]')].some(e => !e.disabled && !e.validity.valid)) throw Error('价格和汇率须为非负数字');
      if (!model && !enabled && !rules.length && Object.values(base).every(v => v === null)) continue;
      if (!model) throw Error('请填写模型名或选择通用价格');
      if (entries.has(model)) throw Error(model === '*' ? '只能设置一项通用价格' : `模型价格重复：${model}`);
      if (enabled && (base.input === null || base.output === null)) throw Error(`请填写${model === '*' ? '通用价格' : model}的普通输入和输出单价`);
      const currency = val('[data-currency]');
      const fx = currency === 'CNY' ? 1 : Number(val('[data-fx]'));
      if (fx <= 0) throw Error('美元换算汇率须大于零');
      const periods = rules.map((el, i) => {
        const weekdays = [...el.querySelectorAll('[data-weekday]:checked')].map(e => Number(e.dataset.weekday));
        if (!weekdays.length) throw Error(`分时规则 ${i + 1} 请至少选择一个星期`);
        const values = Object.fromEntries([...el.querySelectorAll('[data-p]')].map(e => [e.dataset.p, e.value]));
        if (!values.start || !values.end) throw Error(`分时规则 ${i + 1} 请填写开始和结束时间`);
        if (values.effective_from && values.effective_to && values.effective_from > values.effective_to) throw Error('生效日期不能晚于截止日期');
        return {...rates(el), ...values, weekdays};
      });
      entries.set(model, {...base, enabled, currency, cny_per_unit: fx, timezone: val('[data-zone]'), periods});
    }
    return Object.fromEntries(entries);
  }

  function load(prices = {}) {
    root.replaceChildren();
    for (const [model, rate] of Object.entries(prices || {})) {
      addPrice(model, Array.isArray(rate) ? {input: rate[0], output: rate[1], enabled: false} : rate);
    }
    if (!root.childElementCount) addPrice();
  }

  function updateModels(names) {
    models.replaceChildren(...[...new Set(names || [])].map(name => {
      const option = document.createElement('option'); option.value = name; return option;
    }));
  }

  addButton.onclick = () => addPrice('', {}, true);
  return {load, read, updateModels};
}
