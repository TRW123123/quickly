# Zero-SMTP Deliverability (feat/zero-smtp-deliverability)

Nothing here sends mail or probes port 25.

| Baustein | Datei | Schalter (Default) |
|---|---|---|
| Pausenregel: SPRT + Wilson, Hard (5.1.x) und Policy (5.7.x) getrennt | `app/pause_rule.py`, `app/warmup.py` | `QUICKLY_PAUSE_RULE=sprt` (`legacy` = alte Regel `rate > 3 %` ab 20 Sends) |
| Policy-Bounces getrennt zählen, Adresse nicht sperren | `app/bounces.py` (`classify_bounce_detail`, `BounceEvent.kind='policy'`) | `QUICKLY_SPLIT_POLICY_BOUNCES=1` |
| Pre-Send-Adapter für `mail-deliverability-lab` (`cold_b2b`), nur `DROP` überspringt, fail-safe | `app/deliverability_lab.py`, `app/send_precheck.py` | `QUICKLY_LAB_PRECHECK=0` (aus), `QUICKLY_LAB_DIR=<Lab-Ordner>` |
| Grenzen | `QUICKLY_MAX_BOUNCE_RATE=0.03`, `QUICKLY_MAX_POLICY_RATE=0.05`, `QUICKLY_HEALTH_MIN_SENDS=20` | |

Regel: Ein Strom pausiert das Postfach, wenn (a) SPRT bei >= 50 Sends die Grenze überschreitet
(p0/p1 = 3/9 % Hard, 5/15 % Policy, alpha 2,5 % je Strom) oder (b) die untere 95-%-Wilson-Grenze ab
`min_sends` über dem Limit liegt. Ein Hard-Bounce in 20 Sends (5 %) pausiert nicht mehr, 9 in 41 (22 %) schon.
Fenster ist rollierend (14 Tage), nicht kumulativ wie im Lab: das Fehlerband des Labs gilt daher nur näherungsweise.

## Tracking / sslip.io
`app/outbound_guard.py` (PR #14) blockt jede URL mit `sslip.io` oder der `BASE_URL` in ausgehenden Mails,
Open-/Click-Tracking und Abmeldelink sind hart aus. Keine weitere Änderung nötig.

## Lab einhängen (Live, manuell)
1. Lab-Ordner auf der VM ablegen, `QUICKLY_LAB_DIR` setzen, `QUICKLY_LAB_PRECHECK=1`.
2. Ohne DNS-Snapshot liefert das Lab für Quickly meist `QUARANTINE (dns_unknown)`: das blockiert nie, nur `DROP` tut es.
