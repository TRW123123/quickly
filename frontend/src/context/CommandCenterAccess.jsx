import { createContext, useContext, useEffect, useState } from 'react';
import { getAccessToken, useAuth } from './AuthContext';

const Access = createContext('denied');

export function CommandCenterAccessProvider({ children }) {
  const { user } = useAuth();
  const [checked, setChecked] = useState(null);

  useEffect(() => {
    if (!user) {
      setChecked(null);
      return;
    }
    const controller = new AbortController();
    const token = getAccessToken();
    if (!token) {
      setChecked({ user, status: 'denied' });
      return;
    }
    // This optional capability must never trigger global login/recovery or
    // use ambient cookies. The server independently verifies this bearer.
    fetch('/api/command-center/access', {
      headers: { Authorization: 'Bearer ' + token },
      credentials: 'omit',
      cache: 'no-store',
      mode: 'same-origin',
      redirect: 'error',
      signal: controller.signal,
    })
      .then(async response => response.ok && (await response.json())?.allowed === true)
      .then(allowed => {
        if (!controller.signal.aborted) setChecked({ user, status: allowed ? 'allowed' : 'denied' });
      })
      .catch(() => {
        if (!controller.signal.aborted) setChecked({ user, status: 'denied' });
      });
    return () => controller.abort();
  }, [user]);

  const status = !user ? 'denied' : checked?.user === user ? checked.status : 'loading';
  return <Access.Provider value={status}>{children}</Access.Provider>;
}

export function useCommandCenterAccess() {
  return useContext(Access);
}
