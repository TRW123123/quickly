# Adressprüfung vor dem Versand

Ziel: weniger Bounces. Postfächer werden bei zu vielen unzustellbaren Mails automatisch
pausiert (zuletzt Postfach 5 mit 25 %, 6 mit 10 %, 11 mit 3,4 %). Alles hier ist kostenlos
(nur DNS, keine bezahlten Dienste) und verbindet sich nie mit einem Mailserver.

## 1. Bestandsaufnahme (Stand `8bb790d`, vor diesem PR)

| Prüfung | War schon da | Beleg |
|---|---|---|
| Syntax (RFC-5321-Teilmenge, IDNA) | ja | `app/email_check.py` `is_valid_syntax` |
| MX-Lookup, Fallback A/AAAA, Null-MX, NXDOMAIN → ungültig | ja | `app/email_check.py` `_dns_lookup` |
| DNS-Cache pro Domain mit TTL (6 h, bei Fehler 10 min), Timeout 2/3 s, 20 parallel | ja | `app/email_check.py` Konstanten, `check_domain` |
| DNS-Fehler/Timeout → `unknown`, nie ungültig | ja | `_dns_lookup`, `check_domain` |
| Wegwerf-Domains (Liste) | ja, Import überspringt sie | `app/data/disposable_domains.txt`, `is_disposable_domain` |
| Rollenadressen | ja, nur als Flag `role`, wird importiert | `ROLE_LOCAL_PARTS`, `is_role_address` |
| Sperrliste über alle Kampagnen: harter Bounce → Adresse gesperrt, 3. Soft-Bounce ebenso, Abmeldung und Beschwerde ebenso | ja | `app/bounces.py` `record_bounce`, `app/blocklist.py` |
| Sperrliste beim Import und direkt vor dem Versand | ja | `app/mcp_campaigns.py` (`blocked_emails`), `app/jobs.py` (`is_blocklisted`, beide Sendepfade), `app/send_compliance.py` |
| Import-Wege mit Prüfung | ja: `POST /api/campaigns/{id}/leads` (`add_campaign_leads` ruft das auf) und CSV-Import | `app/routers/campaigns.py` (`run_email_checks`, `apply_email_check`) |
| Bezahlte Verifikation (MailtesterNinja/Custom), optional | ja, aus | `app/email_verification.py`; `invalid/risky/pending` blockiert den Versand (`app/campaign_lead_status.py`) |
| Ergebnis pro Lead gespeichert | teilweise: `valid/invalid/unknown` + Flags, ohne Grund | `app/models.py` `Lead.email_check_*` |

**Lücken:** keine Prüfung direkt vor dem Versand (nur Blocklist), kein Tippfehler-Check, Rollenadressen
nicht als Risiko erkennbar (und `jobs@`/`karriere@` landeten in derselben Liste), Domains nur mit A-Eintrag
galten als gültig, kein Grund/Korrekturvorschlag, kein `risky`/`catch_all`, keine Nachprüfung vorhandener
Leads, nicht-importierte Wege (manuell/CRM/UI) wurden nie geprüft.

## 2. Bewertung der Optionen

| Option | Entscheidung |
|---|---|
| MX/A-Lookup mit Cache | vorhanden; jetzt zusätzlich vor jedem Versand genutzt (Cache fängt Wiederholungen ab) |
| Tippfehler-Domains mit Korrekturvorschlag | **neu**, statische Liste + Damerau-Levenshtein-Distanz ≤ 1 auf Top-DACH-/Global-Provider (`gmail.com`, `gmx.de`, `web.de`, `t-online.de`, `icloud.com`, `outlook.com`, `yahoo.com`, `hotmail.com`, `freenet.de`, `posteo.de`, `proton.me`), mit Schutzliste für echte Nachbar-Domains (`gmx.at`, `gmx.ch`, `email.com`, `poster.de` …); Status **`invalid`** (hart geblockt, auch bei Policy `send`), Vorschlag wird nie automatisch angewendet |
| Wegwerf-Domains | gebündelte Community-Blocklist `disposable-email-domains` (GitHub, >11.000 Domains, Update via `scripts/update_disposable_domains.py`); Status **`invalid`** (hart geblockt bei Import und Versand) |
| Rollenadressen | **neu** dreigeteilt: (1) unzustellbare/Bounce-Fallen (`noreply@`, `no-reply@`, `postmaster@`, `abuse@`, `mailer-daemon@`, `do-not-reply@`, `bounces@`) → Flag `role,blocked_role`, Status **`invalid`** (hart geblockt); (2) normale Geschäfts-Rollen (`info@`, `kontakt@`, `management@`) → Status `risky`; (3) Bewerbungs-Postfächer (`jobs@`, `karriere@`, `bewerbung@`, `hr@`, …) → Flag `role,hiring`, Status **`valid`** |
| Bounce-/Sperrliste | war schon global (alle Kampagnen); unverändert, bleibt vor der neuen Prüfung maßgeblich |
| Catch-all | siehe unten: nur über das Ergebnis der optionalen externen Verifikation |
| SMTP-RCPT-Probe | **bewusst weggelassen**, siehe unten |

### Warum keine SMTP-RCPT-Probe

- GCP sperrt ausgehenden Port 25. Auf der VM ist die Probe technisch nicht möglich; ein Umweg über eine
  andere IP/einen Proxy wäre ein neuer (bezahlter) Dienst.
- Probe-IPs landen schnell auf Blacklists (viele Server werten Verbindungen ohne Mailversand als
  Verzeichnis-Harvesting). Ein gelisteter IP-Bereich könnte auch den Versand der Postfächer treffen.
- Microsoft 365 und Gmail antworten oft nicht eindeutig (nehmen jede Adresse an und bouncen später,
  Greylisting, Tarpit). Das Ergebnis wäre bei den wichtigsten Anbietern unzuverlässig.
- Die Probe dürfte nie über die Sende-Postfächer oder deren Domains laufen (Ruf der Sende-Domains).
  Eine sichere, getrennte Infrastruktur gibt es nicht kostenlos.

Ergebnis: Das Risiko überwiegt den Nutzen. Wer Catch-all/Postfach-Existenz wirklich prüfen will, nutzt die
bereits vorhandene optionale externe Verifikation (Einstellungen → E-Mail-Verifikation).

### Catch-all

Ohne SMTP-Probe nicht erkennbar. Der Status `catch_all` wird gesetzt, wenn die externe Verifikation
`catch_all` gemeldet hat (`Lead.email_verification_status`); beim Nachprüfen/Versand wird das übernommen
(`send_precheck.overlay_known_catch_all`). Ohne externe Verifikation tritt `catch_all` nicht auf.

## 3. Umsetzung

**Status pro Lead** (`Lead.email_check_status`, dazu `email_check_flags`, neu `email_check_reason`,
`email_check_suggestion`, `email_checked_at`):

| Status | Bedeutung |
|---|---|
| `invalid` | Syntax/IDN/Punycode falsch, Domain nimmt keine Mail an (NXDOMAIN, Null-MX RFC 7505 `MX 0 .`, Sinkhole-MX, weder MX noch A/AAAA), Wegwerf-Domain, Tippfehler-Domain oder hart geblockte System-/No-Reply-Rolle (`noreply@`, `postmaster@`, `abuse@`, `mailer-daemon@`) |
| `risky` | Geschäfts-Rollenadresse (`info@`, `kontakt@`, außer Bewerbungs-Postfächer) oder kein MX (nur A/AAAA-Fallback) |
| `catch_all` | nur aus externer Verifikation (s. o.) |
| `unknown` | DNS-Fehler/Timeout. Nie ungültig, wird immer gesendet |
| `valid` | nichts davon |

**Wann geprüft wird**
- Beim Import (unverändert: `invalid` und Wegwerf-Domains werden übersprungen, alles andere importiert), Ergebnis inkl. Grund gespeichert.
- **Neu:** direkt vor jedem Versand, beide Sendepfade (`run_send_job`, `send_slot_job` in `app/jobs.py`) nach der Blocklist-Prüfung, in `app/send_precheck.py`. DNS kommt aus dem Cache; geschrieben wird nur bei Änderung oder älter als 24 h.
- **Neu:** MCP-Tool `recheck_campaign_leads` für vorhandene Leads.

**Was passiert bei einem Treffer**
- `invalid`: wird nicht gesendet. Die Einschreibung (`CampaignLead`) bekommt `sending_paused = true` (das bestehende „nicht senden“-Flag, das Planung und Sender schon beachten), ihre Queue-Slots werden entfernt. Lead, Mails, Historie bleiben, `enrollment_status` bleibt unverändert. Der Grund steht am Lead.
- `risky`/`catch_all`: Einstellung `email_precheck_risky_policy` = `send` (Default, Verhalten unverändert) oder `skip` (wie `invalid`). `GET/PUT /api/settings/email-precheck`.
- `unknown` und jeder Fehler in der Prüfung selbst: gesendet (fail open).
- Wer eine übersprungene Einschreibung in der UI wieder freigibt, wird beim nächsten Versand erneut geprüft; `invalid` bleibt übersprungen.

**MCP `recheck_campaign_leads(campaign_id, approved_by_safak, dry_run=true)`**: prüft offene Einschreibungen
(`active`/`contacted`) der Kampagne. `approved_by_safak` muss `true` sein (auch für den Probelauf), jeder
Aufruf steht in `campaign_start_log` (Aktion `recheck_campaign_leads`). Probelauf liefert Zähler und
Beispiele mit Grund/Vorschlag. Mit `dry_run=false`: speichert das Ergebnis, pausiert nach obiger Regel,
löscht nichts, stößt eine Neuberechnung der Queue an. Versendet nichts.

**Migration:** zwei nullable Spalten (`lead.email_check_reason`, `lead.email_check_suggestion`), idempotent
in `app/database.py`. Rückweg: `scripts/migrations/email_precheck_down.sql` (optional; alter Code ignoriert die Spalten).
Versandlimits (20 je Postfach, 60 je Domain/Tag) und Zeitplanung sind unverändert.

## 4. Bekannte Grenzen / Nacharbeit

- Die Prüfung erkennt nur Domain-Probleme. Postfächer, die es nicht gibt (`max@echte-firma.de`), kann sie ohne SMTP-Probe nicht finden; die Blocklist verhindert wenigstens den zweiten Versuch.
- Rollenadressen als `risky` heißt für Kaltakquise: Default `send`. Auf `skip` stellen verwirft auch `info@`/`kontakt@`, die oft zustellbar sind. Erst Probelauf auf Kampagne 5 ansehen.
- Frontend zeigt Grund/Vorschlag noch nicht an (nur in der API: `email_check_reason`, `email_check_suggestion`).
- Denkbar, nicht umgesetzt: Domain-weite Bounce-Statistik (Domain mit ≥ 2 harten Bounces und 0 Erfolgen → risky).
