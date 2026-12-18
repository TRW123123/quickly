import { useEffect, useState } from 'react';
import { overviewWindow } from '../mobile/overviewWindow.mjs';
import { assembleAreas, withCrmSnapshot, withLabDaily, withQuicklyDispatch } from './metrics.mjs';
import { normalizeLabDaily } from './labDailySeries.mjs';
import { dispatchEnvelope, normalizeDispatchHourly } from './dispatchHourly.mjs';
import CommandCenterView from './CommandCenterView';

const fixtureTime = Date.parse('2026-12-17T12:51:00Z');

export default function CommandCenter({ surface = 'desktop', mode = 'connected', crm, dailyLab, dispatch, onWindowChange, onLabRetry }) {
  const [, expireHourly] = useState(0);
  const [hours, setHours] = useState(6);
  const [asOf, setAsOf] = useState(() => Date.now());
  const now=Date.now();
  const scope=mode==='connected'?dispatchEnvelope(dispatch,hours,now):null;
  const range=overviewWindow(hours, mode==='sample'?fixtureTime:scope?.stale?now:scope?.endMs??asOf);
  const dispatchHourly=mode==='connected'?normalizeDispatchHourly(dispatch,hours,now):null;
  const until=scope&&!scope.stale?scope.expires:null;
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
    areas={withQuicklyDispatch(withLabDaily(withCrmSnapshot(assembleAreas({ hours, mode }), mode, crm), mode, dailyLab, now), mode, hours, dispatch, now)}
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
