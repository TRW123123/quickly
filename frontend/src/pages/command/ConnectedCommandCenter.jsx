import { useEffect, useState } from 'react';
import { api } from '../../api';
import CommandCenter from './CommandCenter';

export default function ConnectedCommandCenter({ surface }) {
  const [hours, setHours] = useState(6);
  const [dispatch, setDispatch] = useState(null);
  const [crm, setCrm] = useState({ status: 'loading', scope: 'snapshot', metrics: null });
  const [dailyLab, setDailyLab] = useState({ status: 'loading', value: null });
  useEffect(() => {
    let current = true;
    api.getPrivate('/command-center/crm/snapshot')
      .then(data => { if (current) setCrm(data); })
      .catch(error => {
        if (current) setCrm({ scope: 'snapshot', status: [403,404].includes(error.status) ? 'disconnected' : 'error', metrics: null });
      });
    return () => { current = false; };
  }, []);
  useEffect(() => {
    let current = true;
    api.get('/command-center/profilfoto/daily')
      .then(data => { if (current) setDailyLab(data); })
      .catch(error => {
        if (current) setDailyLab({ status: error.status === 404 ? 'disconnected' : 'error', value: null });
      });
    return () => { current = false; };
  }, []);
  useEffect(() => {
    let current = true;
    api.get(`/command-center/quickly/dispatches?hours=${hours}`)
      .then(data => { if (current) setDispatch({ selectedHours: hours, data }); })
      .catch(error => { if (current) setDispatch({ selectedHours: hours, data: { status: error.status === 404 ? "disconnected" : "error" } }); });
    return () => { current = false; };
  }, [hours]);
  return <CommandCenter surface={surface} crm={crm} dailyLab={dailyLab} dispatch={dispatch} onWindowChange={(value) => {
    if (value !== hours) { setDispatch(null); setHours(value); }
  }} />;
}
