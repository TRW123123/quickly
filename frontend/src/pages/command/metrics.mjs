import { matchesLabDailyWindow } from './labDailySeries.mjs';
import { overviewWindow } from '../mobile/overviewWindow.mjs';

const definitions = [
  ['crm','CRM','Pipeline und Aktivitäten',[
    ['open','Offene Chancen','Anzahl','Bestand offener Chancen am Ende des Zeitfensters.'],
    ['won','Gewonnene Chancen','Anzahl','Chancen mit dokumentiertem Gewinnzeitpunkt im Zeitfenster.'],
    ['due','Fällige Nachfassaktionen','Anzahl','Noch offene, fällige Aufgaben am Ende des Zeitfensters.'],
  ]],
  ['quickly','Quickly','Mail-Kampagnen und Eingänge',[
    ['sent','Erfasste Kampagnenversände','Anzahl','Protokollierte Kampagnenversände mit Anbieter-ID. Keine Zustellbestätigung.'],
    ['replies','Menschliche Antworten','Anzahl','Neue menschliche Antworten nach Nachrichtenzeitpunkt, ohne automatische Meldungen.'],
    ['interested','Positive Rückmeldungen','Anzahl','Im Zeitfenster eingegangene, als interessiert bestätigte Antworten.'],
  ]],
  ['profilfoto','Profilfoto-Lab','Klicks, Umsatz und Instagram',[
    ['clicks','UTM-Klicks','Anzahl','Nur Klicks mit Kampagnenkennzeichnung; Referrer allein zählen nicht.'],
    ['orders','Bezahlte Bestellungen','Anzahl','Bezahlte Bestellungen ohne Testkonten.'],
    ['revenue','Umsatz','EUR','Bezahlte Bestellungen in EUR; keine Gleichsetzung mit Nettoauszahlung.'],
    ['videos','Instagram-Videos veröffentlicht','Anzahl','Veröffentlichungszeitpunkt eigener Videos.'],
    ['comments','Instagram-Kommentare eingegangen','Anzahl','Neue Kommentare auf eigenen Beiträgen nach Ereigniszeit.'],
    ['outreach','Antworten auf Kontaktaufnahmen','Anzahl','Verläufe mit einer ersten menschlichen Antwort; keine automatische Kontaktaufnahme.'],
  ]],
];
const samples = {4:[[12,2,3],[24,4,1],[49,3,118.5,2,12,3]],6:[[12,3,3],[36,6,2],[77,5,189.5,3,19,4]]};

/** Preview fixtures are never used as production or as stale live data. */
export function assembleAreas({ hours, mode }) {
  if (![4,6].includes(hours) || !['sample','connected'].includes(mode)) throw new RangeError('Ungültiger Ansichtsmodus');
  return definitions.map(([id,title,description,metrics],i) => ({
    id,title,description,status:mode==='sample'?'sample':'disconnected',
    metrics:metrics.map(([mid,label,unit,definition],j) => ({
      id:mid,label,unit,definition,
      status:mode==='sample'?'sample':'disconnected',
      value:mode==='sample'?samples[hours][i][j]:null,
    })),
  }));
}

export function withLabDaily(areas, mode, daily, now=Date.now()) {
  if (mode !== 'connected' || !daily) return areas;
  const validDate = (d) => typeof d === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(d);
  const known = ['loading','disconnected','error','partial','fresh'];
  const hasRange = validDate(daily.start) && validDate(daily.end);
  const hasValue = daily.status === 'fresh' && matchesLabDailyWindow(daily,now) && daily.covered_days === 7 &&
    Number.isSafeInteger(daily.value) && daily.value >= 0;
  const status = ['fresh','partial'].includes(daily.status) && hasRange && !matchesLabDailyWindow(daily,now) ? 'stale' :
    daily.status === 'fresh' && !hasValue ? 'error' :
    (known.includes(daily.status) ? daily.status : 'error');
  return areas.map(area => area.id !== 'profilfoto' ? area : {
    ...area,
    status: hasValue ? 'partial' : area.status,
    metrics: [
      ...area.metrics,
      {
        id:'utm_closed_days', label:'UTM-Klicks · 7 abgeschlossene Tage', unit:'Anzahl',
        value:hasValue ? daily.value : null, status,
        definition:hasRange
          ? `${daily.start} bis ${daily.end} · Berlin. Separater Tagesbericht, kein 4-/6-Stunden-Wert.`
          : 'Separater Tagesbericht, kein 4-/6-Stunden-Wert.',
      },
    ],
  });
}

export function withQuicklyDispatch(areas, mode, hours, request) {
  if (mode !== 'connected') return areas;
  const data = request?.selectedHours === hours ? request.data : { status:'loading' };
  const end = typeof data?.end === 'string' && data.end.endsWith('Z') ? Date.parse(data.end) : NaN;
  const start = typeof data?.start === 'string' && data.start.endsWith('Z') ? Date.parse(data.start) : NaN;
  const hasValue = data?.status === 'fresh' && data.hours === hours && Number.isFinite(end) &&
    end - start === hours * 3600000 && Number.isSafeInteger(data.value) && data.value >= 0;
  const allowed = ['loading','disconnected','error','partial'];
  const status = hasValue ? 'fresh' : (allowed.includes(data?.status) ? data.status : 'error');
  return areas.map(area => area.id !== 'quickly' ? area : {
    ...area,
    status: hasValue ? 'partial' : status,
    metrics: area.metrics.map(metric => metric.id !== 'sent' ? metric : {
      ...metric, status, value: hasValue ? data.value : null,
      definition: hasValue
        ? metric.definition + ' Protokollzeit: ' + overviewWindow(hours,end).label
        : metric.definition,
    }),
  });
}

const crmLabels = {
  open: ['Offene Chancen · aktueller Bestand', 'Derzeit offene Chancen im CRM. Kein 4-/6-Stunden-Wert.'],
  won: ['Chancen im Status „gewonnen“ · aktueller Bestand', 'Derzeit im CRM als gewonnen markierte Chancen. Kein Gewinnzeitpunkt und kein 4-/6-Stunden-Wert.'],
  due: ['Fällige Nachfassaktionen', 'Für fällige Aufgaben ist noch keine verifizierte CRM-Quelle verbunden.'],
};

export function withCrmSnapshot(areas, mode, snapshot) {
  if (mode !== 'connected') return areas;
  const known = ['loading','disconnected','error'];
  const utc = typeof snapshot?.read_at === 'string' &&
    /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|\+00:00)$/.test(snapshot.read_at)
    ? Date.parse(snapshot.read_at) : NaN;
  const iso = Number.isFinite(utc) ? new Date(utc).toISOString() : null;
  const count = (n) => Number.isSafeInteger(n) && n >= 0 && n <= 2147483647;
  const hasValue = snapshot?.status === 'fresh' && snapshot.scope === 'snapshot' && iso !== null && iso.slice(0,19) === snapshot.read_at.slice(0,19) &&
    count(snapshot.metrics?.open_count) && count(snapshot.metrics?.won_count);
  const status = hasValue ? 'fresh' : (known.includes(snapshot?.status) ? snapshot.status : snapshot == null ? 'disconnected' : 'error');
  const stamp = hasValue ? iso.slice(0,19).replace('T',' ') + ' UTC' : null;
  return areas.map(area => area.id !== 'crm' ? area : {
    ...area,
    status: hasValue ? 'partial' : status,
    ...(stamp ? { dataThrough: 'Bestand abgerufen: ' + stamp } : {}),
    metrics: area.metrics.map(metric => {
      const [label,definition] = crmLabels[metric.id];
      if (metric.id === 'due') return { ...metric,label,definition };
      return { ...metric,label,definition,status,value:hasValue ? snapshot.metrics[metric.id + '_count'] : null };
    }),
  });
}
