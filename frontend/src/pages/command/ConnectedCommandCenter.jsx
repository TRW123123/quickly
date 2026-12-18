import { useEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { api } from '../../api';
import CommandCenter from './CommandCenter';
import { nextBerlinDayStart } from './labDailySeries.mjs';

const empty = (hours, status) => ({
  crm:{ status, scope:'snapshot', metrics:null },
  lab:{ status, value:null },
  dispatch:{ selectedHours:hours, data:{status} },
});
const sessionEnded = error => error?.status === 401 || error?.message === 'Session expired';
const sourceStatus = error => [403,404].includes(error?.status) ? 'disconnected' : 'error';

export default function ConnectedCommandCenter({ surface }) {
  const selectedHours = useRef(6);
  const changeRange = useRef(null);
  const retryLab = useRef(null);
  const [data,setData] = useState(() => empty(6,'loading'));
  const epoch = useRef(0);

  useEffect(() => {
    let disposed = false;
    let last = 0;
    let dispatchEpoch = 0;
    let parked = false;
    let labRetryEpoch = null;
    let labEpoch = 0;
    let labTimer;
    const visible = () => document.visibilityState === 'visible';
    const connected = () => navigator.onLine !== false;
    const current=(seq,dispatchSeq,labSeq)=>!disposed&&seq===epoch.current&&(dispatchSeq==null||dispatchSeq===dispatchEpoch)&&(labSeq==null||labSeq===labEpoch);
    function read(key,path,normalize,seq,dispatchSeq,labSeq) {
      const put=value=>{if(current(seq,dispatchSeq,labSeq))setData(d=>({...d,[key]:normalize(value)}));};
      return api.getPrivate(path).then(put).catch(error=>{
        if(!current(seq,dispatchSeq,labSeq))return;
        if(sessionEnded(error)){
          ++epoch.current;
          parked=true;
          setData(empty(selectedHours.current,'disconnected'));
        }else put({status:sourceStatus(error),value:null,metrics:null,scope:'snapshot'});
      });
    }
    function refreshDispatch(seq) {
      const hours = selectedHours.current;
      const dispatchSeq = ++dispatchEpoch;
      read('dispatch','/command-center/quickly/dispatches?hours='+hours,x=>({selectedHours:hours,data:x}),seq,dispatchSeq);
    }
    changeRange.current = value=>{
      if(![4,6].includes(value)||value===selectedHours.current)return;
      selectedHours.current=value;
      const ready=!parked&&visible()&&connected();
      setData(d=>({...d,dispatch:{selectedHours:value,data:{status:ready?'loading':'disconnected'}}}));
      if(ready)refreshDispatch(epoch.current);
    };
    function refreshLab(seq) {
      return read('lab','/command-center/profilfoto/daily',x=>x,seq,undefined,++labEpoch);
    }
    function scheduleLabRollover() {
      const now=Date.now();
      labTimer=setTimeout(()=>{
        if(disposed)return;
        if(!parked&&visible()&&connected()){
          setData(d=>({...d,lab:{status:'loading',value:null}}));
          refreshLab(epoch.current);
        }
        scheduleLabRollover();
      },Math.max(1,nextBerlinDayStart(now)-now));
    }
    retryLab.current = () => {
      const seq = epoch.current;
      if (disposed || parked || !visible() || !connected() || labRetryEpoch === seq) return;
      labRetryEpoch = seq;
      setData(d=>({...d,lab:{status:'loading',value:null}}));
      refreshLab(seq).finally(()=>{
        if (labRetryEpoch === seq) labRetryEpoch = null;
      });
    };
    function run() {
      if (disposed || !visible() || !connected()) return;
      parked = false;
      last = Date.now();
      const seq = ++epoch.current;
      setData(empty(selectedHours.current,'loading'));
      read('crm','/command-center/crm/snapshot',x=>x,seq);
      refreshLab(seq);
      refreshDispatch(seq);
    }
    function hide() {
      ++epoch.current;
      parked = true;
      // Clear private values before a browser history snapshot can be taken.
      flushSync(()=>setData(empty(selectedHours.current,connected()?'loading':'disconnected')));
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
    scheduleLabRollover();
    if (visible() && connected()) run();
    else {
      parked = true;
      setData(empty(selectedHours.current,connected()?'loading':'disconnected'));
    }
    return () => {
      disposed = true;
      clearTimeout(labTimer);
      changeRange.current=null;
      retryLab.current=null;
      ++epoch.current;
      document.removeEventListener('visibilitychange',onVisibility);
      window.removeEventListener('pagehide',hide);
      window.removeEventListener('pageshow',restore);
      window.removeEventListener('focus',restore);
      window.removeEventListener('offline',hide);
      window.removeEventListener('online',restore);
    };
  },[]);

  return <CommandCenter surface={surface} crm={data.crm} dailyLab={data.lab} dispatch={data.dispatch} onWindowChange={value=>changeRange.current?.(value)} onLabRetry={data.lab.status === 'error' ? ()=>retryLab.current?.() : undefined} />;
}
