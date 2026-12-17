import { useEffect, useState } from 'react';
import { api } from '../../api';
import CommandCenter from './CommandCenter';

export default function ConnectedCommandCenter({ surface }) {
  const [dailyLab, setDailyLab] = useState({ status: 'loading', value: null });
  useEffect(() => {
    let current = true;
    api.get('/command-center/profilfoto/daily')
      .then(data => { if (current) setDailyLab(data); })
      .catch(error => {
        if (current) setDailyLab({ status: error.status === 404 ? 'disconnected' : 'error', value: null });
      });
    return () => { current = false; };
  }, []);
  return <CommandCenter surface={surface} dailyLab={dailyLab} />;
}
