const definitions = [
  ['crm','CRM','Pipeline und Aktivitäten',[
    ['open','Offene Chancen','Anzahl','Bestand offener Chancen am Ende des Zeitfensters.'],
    ['won','Gewonnene Chancen','Anzahl','Chancen mit dokumentiertem Gewinnzeitpunkt im Zeitfenster.'],
    ['due','Fällige Nachfassaktionen','Anzahl','Noch offene, fällige Aufgaben am Ende des Zeitfensters.'],
  ]],
  ['quickly','Quickly','Mail-Kampagnen und Eingänge',[
    ['sent','Gesendete E-Mails','Anzahl','Ausgänge nach tatsächlichem Versandzeitpunkt.'],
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

export function withLabDaily(areas, mode, daily) {
  if (mode !== 'connected' || !daily) return areas;
  const validDate = (d) => typeof d === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(d);
  const known = ['loading','disconnected','error','partial','fresh'];
  const hasRange = validDate(daily.start) && validDate(daily.end);
  const hasValue = daily.status === 'fresh' && hasRange && daily.covered_days === 7 &&
    Number.isSafeInteger(daily.value) && daily.value >= 0;
  const status = daily.status === 'fresh' && !hasValue ? 'error' :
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
