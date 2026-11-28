(function () {
  try {
    var pref = localStorage.getItem('darkreader');
    var wantDark = false;
    if (pref === 'on' || pref === 'dark') {
      wantDark = true;
    } else if (pref === 'off' || pref === 'light') {
      wantDark = false;
    } else {
      // 'system', unknown, or unset — follow OS (default)
      wantDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
    }
    if (wantDark) {
      // Paint a dark background before React boots. Dark Reader itself is the
      // bundled npm package (frontend/src/context/DarkModeContext.jsx), not a
      // third-party script host.
      document.documentElement.classList.add('darkreader-init');
    }
  } catch (e) {}
})();
