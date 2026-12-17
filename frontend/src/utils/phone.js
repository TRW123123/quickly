// Phone detection for the installed app (TWA / PWA) and small touch screens.
const KEY = 'quickly_desktop_view';

export function isPhoneApp() {
  try {
    if (window.matchMedia('(display-mode: standalone)').matches) return true;
    if (window.navigator.standalone === true) return true;
    if ((document.referrer || '').startsWith('android-app://')) return true;
    return window.matchMedia('(max-width: 767px) and (pointer: coarse)').matches;
  } catch {
    return false;
  }
}

export function wantsDesktopView() {
  try { return sessionStorage.getItem(KEY) === '1'; } catch { return false; }
}

export function setDesktopView(on) {
  try {
    if (on) sessionStorage.setItem(KEY, '1');
    else sessionStorage.removeItem(KEY);
  } catch { /* ignore */ }
}
