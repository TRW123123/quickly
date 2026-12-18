import { useEffect, useState } from 'react';
import { overviewWindow } from '../mobile/overviewWindow.mjs';
import { assembleAreas, withCrmSnapshot, withLabDaily, withQuicklyDispatch } from './metrics.mjs';
import { normalizeLabDaily } from './labDailySeries.mjs';
import { normalizeDispatchHourly } from './dispatchHourly.mjs';
import CommandCenterView from './CommandCenterView';

const fixtureTime = Date.parse('2026-12-17T12:51:00Z');

export default function CommandCenter({ surface = 'desktop', mode = 'connected', crm, dailyLab, dispatch, onWindowChange, onLabRetry }) {
  const [, expireHourly] = useState(0);
  const [hours, setHours] = useState(6);
  const [asOf, setAsOf] = useState(() => Date.now());
  const now=Date.now();
  const response = dispatch?.selectedHours === hours ? dispatch.data : null;
  const end = typeof response?.end === 'string' && response.end.endsWith('Z') ? Date.parse(response.end) : NaN;
  const start = typeof response?.start === 'string' && response.start.endsWith('Z') ? Date.parse(response.start) : NaN;
  const verifiedPeriod = response?.status === 'fresh' && response.hours === hours &&
    Number.isSafeInteger(response.value) && response.value >= 0 && end - start === hours * 3600000;
  const range = overviewWindow(hours, mode==='sample' ? fixtureTime : verifiedPeriod ? end : asOf);
  const dispatchHourly=mode==='connected'?normalizeDispatchHourly(dispatch,hours):null;
  const until=dispatchHourly?end+300001:null;
  useEffect(()=>{
    if(until===null)return;
    const timer=setTimeout(()=>expireHourly(n=>n+1),Math.max(1,until-Date.now()));
    return ()=>clearTimeout(timer);
  },[until]);
  return <CommandCenterView
    mode={mode}
    onLabRetry={onLabRetry}
    dispatchHourly={dispatchHourly}
    labDailySeries={mode==='connected'?normalizeLabDaily(dailyLab,now):null}
    surface={surface}
    hours={hours}
    rangeLabel={range.label}
    areas={withQuicklyDispatch(withLabDaily(withCrmSnapshot(assembleAreas({ hours, mode }), mode, crm), mode, dailyLab, now), mode, hours, dispatch)}
    onHoursChange={(value) => {
      const hour = Number(value);
      if ([4,6].includes(hour)) {
        setHours(hour);
        setAsOf(Date.now());
        onWindowChange?.(hour);
      }
    }}
  />;
}
