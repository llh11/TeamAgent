(function () {
  try {
    var saved = localStorage.getItem('teamagent-theme');
    var dark = saved === 'dark' || (saved !== 'light' && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
    if (dark) {
      document.documentElement.dataset.theme = 'dark';
      var meta = document.querySelector('meta[name="theme-color"]');
      if (meta) meta.content = '#0d1117';
    }
  } catch (_) {}
})();
