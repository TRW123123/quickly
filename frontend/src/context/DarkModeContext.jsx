import { createContext, useState, useEffect, useContext, useCallback } from 'react';
import { useLocation } from 'react-router-dom';
import { enable, disable } from 'darkreader';

const STORAGE_KEY = 'darkreader';

// central configuration for dark mode appearance
const DARKREADER_SETTINGS = { brightness: 150, contrast: 100, sepia: 0 };

/** @returns {'system' | 'dark' | 'light'} */
function readDarkThemePreference() {
  try {
    const s = localStorage.getItem(STORAGE_KEY);
    if (s === 'on' || s === 'dark') return 'dark';
    if (s === 'off' || s === 'light') return 'light';
    return 'system';
  } catch {
    return 'system';
  }
}

function systemPrefersDark() {
  return window.matchMedia('(prefers-color-scheme: dark)').matches;
}

/** Effective dark state for a stored preference. */
function effectiveDarkForPreference(pref) {
  if (pref === 'dark') return true;
  if (pref === 'light') return false;
  return systemPrefersDark();
}

function isMobilePath(pathname) {
  return pathname === '/m' || pathname.startsWith('/m/');
}

function forceDisableAllDarkReader() {
  try {
    disable();
  } catch {
    /* ignore */
  }
  try {
    if (typeof window !== 'undefined' && window.DarkReader && typeof window.DarkReader.disable === 'function') {
      window.DarkReader.disable();
    }
  } catch {
    /* ignore */
  }
  if (typeof document !== 'undefined') {
    const root = document.documentElement;
    root.classList.remove('dark', 'darkreader-init');
    document.querySelectorAll('style.darkreader, link.darkreader').forEach((el) => {
      el.remove();
    });
  }
}

const DarkModeContext = createContext({
  darkMode: false,
  themePreference: 'system',
  setThemePreference: () => {}
});

export function DarkModeProvider({ children }) {
  const location = useLocation();
  const mobileRoute = isMobilePath(location.pathname);

  const [themePreference, setThemePreferenceState] = useState(readDarkThemePreference);
  const [darkMode, setDarkMode] = useState(() => {
    if (typeof window === 'undefined') return false;
    if (isMobilePath(window.location.pathname)) return false;
    return effectiveDarkForPreference(readDarkThemePreference());
  });

  const applyRootClass = on => {
    const root = document.documentElement;
    if (on) root.classList.add('dark');
    else root.classList.remove('dark', 'darkreader-init');
  };

  const applyEffectiveDark = useCallback((on, forceLight = false) => {
    if (forceLight || !on) {
      forceDisableAllDarkReader();
      setDarkMode(false);
    } else {
      enable(DARKREADER_SETTINGS);
      applyRootClass(true);
      setDarkMode(true);
    }
  }, []);

  const setThemePreference = useCallback(pref => {
    if (pref !== 'system' && pref !== 'dark' && pref !== 'light') return;
    setThemePreferenceState(pref);
    localStorage.setItem(
      STORAGE_KEY,
      pref === 'dark' ? 'dark' : pref === 'light' ? 'light' : 'system'
    );
  }, []);

  useEffect(() => {
    const themeMeta = document.querySelector('meta[name="theme-color"]');

    if (mobileRoute) {
      applyEffectiveDark(false, true);
      if (themeMeta) themeMeta.setAttribute('content', '#F8FAFC');

      // Guard against async CDN darkreader.min.js from public/darkmode-init.js finishing late
      const observer = new MutationObserver(() => {
        if (
          document.documentElement.classList.contains('darkreader-init') ||
          document.querySelector('style.darkreader')
        ) {
          forceDisableAllDarkReader();
        }
      });
      observer.observe(document.head, { childList: true });
      return () => observer.disconnect();
    }

    if (themeMeta) themeMeta.setAttribute('content', '#14b8a6');

    const on = effectiveDarkForPreference(themePreference);
    applyEffectiveDark(on, false);

    if (themePreference !== 'system') return undefined;

    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = () => {
      applyEffectiveDark(mq.matches, false);
    };
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, [themePreference, mobileRoute, applyEffectiveDark]);

  return (
    <DarkModeContext.Provider value={{ darkMode, themePreference, setThemePreference }}>
      {children}
    </DarkModeContext.Provider>
  );
}

export function useDarkMode() {
  return useContext(DarkModeContext);
}
