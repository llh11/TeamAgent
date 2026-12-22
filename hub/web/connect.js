(() => {
  const $$ = s => [...document.querySelectorAll(s)];
  const ua = navigator.userAgent, touchMac = /Macintosh/.test(ua) && navigator.maxTouchPoints > 1;
  const guess = /Android|iPhone|iPad|Mobile/.test(ua) || touchMac ? 'phone' : /Mac/.test(ua) ? 'mac' : /Linux|X11/.test(ua) ? 'linux' : 'windows';
  const pick = os => {
    $$('[data-os]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.os === os)));
    $$('[data-panel]').forEach(p => { p.hidden = p.dataset.panel !== os; });
    $$('[data-desktop]').forEach(p => { p.hidden = os === 'phone'; });
  };
  $$('[data-os]').forEach(b => { b.onclick = () => pick(b.dataset.os); });
  pick(guess);
  $$('[data-cmd=sh]').forEach(c => { c.textContent = `curl -fsSL ${location.origin}/install/teamctl.sh | sh`; });
  $$('[data-cmd=ps1]').forEach(c => { c.textContent = `irm ${location.origin}/install/teamctl.ps1 | iex`; });
  $$('.cn-cmd button').forEach(b => {
    b.onclick = async () => {
      const code = b.previousElementSibling;
      try { await navigator.clipboard.writeText(code.textContent); b.textContent = '已复制'; }
      catch { getSelection().selectAllChildren(code); b.textContent = '已选中，请按复制键'; }
      setTimeout(() => { b.textContent = '复制'; }, 1800);
    };
  });
  fetch('/download/teamagent/windows/info').then(r => r.json()).then(d => {
    if (d.available) document.querySelector('[data-exe]').textContent = `版本 ${d.version} · ${(d.size / 1048576).toFixed(0)} MB`;
  }).catch(() => {});
  const rules = document.querySelector('#rules details');
  rules.addEventListener('toggle', async () => {
    const box = document.getElementById('cn-rules');
    if (!rules.open || box.childElementCount) return;
    try { box.innerHTML = (await (await fetch('/api/public/skill')).json()).html; }
    catch { box.textContent = '暂时读取不到，请点「查看原文」。'; }
  });
  if (location.hash === '#rules') rules.open = true;
})();
