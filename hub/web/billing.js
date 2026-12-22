/* User editable rates and a ledger that distinguishes actual, historical and pending charges. */
const BILL_STATUS = {actual: '按实际用量计费', legacy: '历史估算', missing_usage: '缺少 usage，待核对', unpriced: '未启用或缺少价格', tokendance: '按 TokenPay 实际扣费'};
const money6 = v => Number(v || 0).toFixed(6);
const tokenNum = v => Number(v || 0).toLocaleString('zh-CN');
const rateText = (v, r) => v == null ? '未设置' : `${r.currency === 'USD' ? '$' : '¥'}${v}`;

let _lastBillingSig = '';
function renderBilling(b) {
  const sig = JSON.stringify([b.total, b.left, b.personal_spent, b.gift_cny, b.statuses, b.current_rates, b.by_model, (b.ledger || []).slice(0, 20).map(u => [u.id, u.ts, u.cost, u.billing_status])]);
  if (sig === _lastBillingSig) return;
  _lastBillingSig = sig;
  const statuses = Object.fromEntries((b.statuses || []).map(s => [s.billing_status, s]));
  const pending = (statuses.missing_usage?.calls || 0) + (statuses.unpriced?.calls || 0);
  const gift = Number(b.gift_cny || 0), actual = Number(b.actual_budget ?? b.total ?? 0), eff = Number(b.total || 0);
  $('billingnote').textContent = `团队可用总额 ¥${eff.toFixed(2)}（赠送 ¥${gift.toFixed(2)} + 实际预算 ¥${actual.toFixed(2)}）· 剩余 ¥${Number(b.left || 0).toFixed(2)} · 成员个人额度支付 ¥${Number(b.personal_spent || 0).toFixed(2)}（不占团队预算） · 按用量计费 ¥${money6(statuses.actual?.cost)} · 待核对 / 定价 ${pending} 次`;
  $('rateview').innerHTML = Object.entries(b.current_rates || {}).map(([model, r]) => `<tr><td>${esc(model)}</td><td>${esc(r.period)}<br><small>${esc(r.timezone || '')}</small></td>${Object.keys(PRICE_KINDS).map(k => `<td>${esc(rateText(r[k], r))}</td>`).join('')}<td>${r.enabled ? '已启用' : '未启用'}${r.currency === 'USD' ? `<br><small>1 USD = ${esc(r.cny_per_unit)} CNY</small>` : ''}</td></tr>`).join('') || '<tr><td colspan="7">尚未设置模型价格，请管理员在“设置”中添加。</td></tr>';
  $('modelusage').innerHTML = (b.by_model || []).map(m => `<tr><td>${esc(m.model)}</td><td>${tokenNum(m.calls)}</td><td>${tokenNum(m.in_tok)}</td><td>${tokenNum(m.out_tok)}</td><td>${tokenNum(m.cache_read_tok)}</td><td>${tokenNum(m.cache_write_tok)}</td><td>¥${money6(m.cost)}</td></tr>`).join('') || '<tr><td colspan="7">还没有调用记录</td></tr>';
  $('usageledger').innerHTML = (b.ledger || []).slice(0, 20).map(u => {
    const r = u.price_snapshot, breakdown = u.breakdown || {};
    const tok = {input: u.ordinary_in_tok, output: u.out_tok, cache_read: u.cache_read_tok, cache_write: u.cache_write_tok};
    const detail = r ? `<details><summary>${esc(r.period)} · 输入 ${tokenNum(u.in_tok)} / 输出 ${tokenNum(u.out_tok)}</summary>${Object.entries(PRICE_KINDS).map(([k, title]) => `<div>${title}：${tokenNum(tok[k])} token × ${esc(rateText(r[k], r))} / 百万 = ¥${money6(breakdown[k])}</div>`).join('')}<div>${esc(r.timezone || '')} · ${esc(r.currency)}${r.currency === 'USD' ? ' · 汇率 ' + esc(r.cny_per_unit) : ''}</div></details>` : '旧记录无完整价格快照';
    return `<tr><td>${esc(new Date(u.ts * 1000).toLocaleString('zh-CN'))}<br>${esc(u.member_name || '')}${u.path === '/brief' ? ' · 简报' : u.path === '/rework-advice' ? ' · 退回修改建议' : u.path === '/daily-report' ? ' · 日报' : u.path === '/advisor' ? ' · 参谋' : u.path === '/twin' ? ' · 分身' : u.path === '/memory' ? ' · 记忆' : ''}</td><td>${esc(u.model)}</td><td>${detail}</td><td>¥${money6(u.cost)}</td><td>${esc(BILL_STATUS[u.billing_status] || u.billing_status)}${u.payer ? `<br><small>${u.payer.startsWith('credit:') ? '个人赠送额度' : '个人 TokenPay'}</small>` : ''}</td></tr>`;
  }).join('') || '<tr><td colspan="5">还没有调用记录</td></tr>';
}

const teamPricing = createPricingEditor($('priceeditor'), $('priceadd'));
function loadPricingEditor(prices, models) { teamPricing.updateModels(models); teamPricing.load(prices); }
function readPricingEditor() { return teamPricing.read(); }
document.getElementById('usageclose').onclick=()=>hubManage('usage',false);
$('billreconcile').onclick = e => withBtn(e.currentTarget, async () => {
  const r = await api('/api/budget/reconcile', {});
  if (!r.ok) return toast(r.error || '结算失败', 'bad');
  const td = r.tokendance_settled ? `（其中 TokenPay 实际扣费 ${r.tokendance_settled} 次）` : '';
  toast(`已结算 ${r.settled} 次，共 ¥${money6(r.cost)}${td}${r.tokendance_error ? '。' + r.tokendance_error : ''}`, r.tokendance_error ? 'bad' : 'ok'); refresh();
});
