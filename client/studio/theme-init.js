(function () {
  try {
    var root = document.documentElement;
    var pref = root.dataset.themePref;
    var saved = pref === 'dark' || pref === 'light' ? pref : localStorage.getItem('teamagent-theme');
    var dark = saved === 'dark' || (saved !== 'light' && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
    if (dark) root.dataset.theme = 'dark'; else delete root.dataset.theme;
    if (pref) localStorage.setItem('teamagent-theme', pref);
  } catch (_) {}
})();
