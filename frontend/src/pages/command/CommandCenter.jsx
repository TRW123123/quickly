import { useState } from 'react';
import { overviewWindow } from '../mobile/overviewWindow.mjs';
import { assembleAreas, withLabDaily } from './metrics.mjs';
import CommandCenterView from './CommandCenterView';

const fixtureTime = Date.parse('2026-12-17T12:51:00Z');

export default function CommandCenter({ surface = 'desktop', mode = 'connected', dailyLab }) {
  const [hours, setHours] = useState(6);
  const [asOf, setAsOf] = useState(() => Date.now());
  const range = overviewWindow(hours, mode==='sample'?fixtureTime:asOf);
  return <CommandCenterView
    mode={mode}
    surface={surface}
    hours={hours}
    rangeLabel={range.label}
    areas={withLabDaily(assembleAreas({ hours, mode }), mode, dailyLab)}
    onHoursChange={(value) => {
      const hour = Number(value);
      if ([4,6].includes(hour)) {
        setHours(hour);
        setAsOf(Date.now());
      }
    }}
  />;
}
