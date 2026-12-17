import { useEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { api } from '../../api';
import CommandCenter from './CommandCenter';

const empty = (hours, status) => ({
  crm:{ status, scope:'snapshot', metrics:null },
  lab:{ status, value:null },
  dispatch:{ selectedHours:hours, data:{status} },
});
const sessionEnded = error => error?.status === 401 || error?.message === 'Session expired';
const sourceStatus = error => [403,404].includes(error?.status) ? 'disconnected' : 'error';

export default function ConnectedCommandCenter({ surface }) {
  const [hours,setHours] = useState(6);
  const [data,setData] = useState(() => empty(6,'loading'));
  const epoch = useRef(0);

  useEffect(() => {
    let disposed = false;
    let last = 0;
    let parked = false;
    const visible = () => document.visibilityState === 'visible';
    const connected = () => navigator.onLine !== false;
    function put(key,value,seq) {
      if (!disposed && seq === epoch.current) setData(d => ({...d,[key]:value}));
    }
    function run() {
      if (disposed || !visible() || !connected()) return;
      parked = false;
      last = Date.now();
      const seq = ++epoch.current;
      setData(empty(hours,'loading'));
      const read = (key,path,normalize) => api.getPrivate(path)
        .then(value => put(key,normalize(value),seq))
        .catch(error => {
          if (disposed || seq !== epoch.current) return;
          if (sessionEnded(error)) {
            ++epoch.current;
            parked = true;
            setData(empty(hours,'disconnected'));
            return;
          }
          put(key,normalize({status:sourceStatus(error),value:null,metrics:null,scope:'snapshot'}),seq);
        });
      read('crm','/command-center/crm/snapshot',x=>x);
      read('lab','/command-center/profilfoto/daily',x=>x);
      read('dispatch','/command-center/quickly/dispatches?hours='+hours,x=>({selectedHours:hours,data:x}));
    }
    function hide() {
      ++epoch.current;
      parked = true;
      // Clear private values before a browser history snapshot can be taken.
      flushSync(()=>setData(empty(hours,connected()?'loading':'disconnected')));
    }
    const restore = () => {
      if (!visible() || !connected()) return;
      if (parked || Date.now()-last >= 15000) run();
    };
    const onVisibility = () => visible() ? restore() : hide();
    document.addEventListener('visibilitychange',onVisibility);
    window.addEventListener('pagehide',hide);
    window.addEventListener('pageshow',restore);
    window.addEventListener('focus',restore);
    window.addEventListener('offline',hide);
    window.addEventListener('online',restore);
    if (visible() && connected()) run();
    else {
      parked = true;
      setData(empty(hours,connected()?'loading':'disconnected'));
    }
    return () => {
      disposed = true;
      ++epoch.current;
      document.removeEventListener('visibilitychange',onVisibility);
      window.removeEventListener('pagehide',hide);
      window.removeEventListener('pageshow',restore);
      window.removeEventListener('focus',restore);
      window.removeEventListener('offline',hide);
      window.removeEventListener('online',restore);
    };
  },[hours]);

  return <CommandCenter surface={surface} crm={data.crm} dailyLab={data.lab} dispatch={data.dispatch} onWindowChange={value => {
    if (value !== hours) { ++epoch.current; setData(empty(value,'loading')); setHours(value); }
  }} />;
}
