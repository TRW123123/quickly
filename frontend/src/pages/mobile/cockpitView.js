import { createContext, useContext } from 'react';

/**
 * Tells the shared cockpit pages (Heute, Antworten, CRM, Zahlen, Gehirn) whether they
 * are rendered inside the wide desktop shell (/cockpit/*) or the phone shell (/m/*).
 * Default = phone, so /m/* behaves exactly as before.
 */
export const CockpitViewContext = createContext({ desktop: false });

export function useCockpitView() {
  return useContext(CockpitViewContext);
}

/** Map a phone path (/m/replies/3?x=1) to the current shell's path. */
export function toShellPath(path, desktop) {
  if (!desktop) return path;
  return path.replace(/^\/m\/replies/, '/cockpit/antworten').replace(/^\/m(?=\/|$|\?)/, '/cockpit');
}

export function useShellPath() {
  const { desktop } = useContext(CockpitViewContext);
  return (path) => toShellPath(path, desktop);
}
