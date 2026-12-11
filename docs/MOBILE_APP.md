# Quickly als Handy-App

Quickly läuft auf dem Handy als installierbare App (PWA). Neue Antworten auf Kaltmails kommen als Push,
du liest den ganzen Verlauf und antwortest direkt. Es geht nie automatisch eine Mail raus: gesendet wird
nur nach Tippen auf „Senden…“ und dann „Ja, senden“.

## Was drin ist

| Teil | Wo |
|---|---|
| Handy-Oberfläche `/m/replies`, `/m/replies/:id`, `/m/settings` | `frontend/src/pages/mobile/` |
| Manifest, Service Worker, Icons | `frontend/public/` |
| Push-Versand (pywebpush), Telegram-Fallback, Auslöser | `app/push.py` |
| API (nur mit Login) | `app/routers/mobile.py`, Pfad `/api/mobile/*` |
| Android-APK-Vorlage (optional) | `android/twa-manifest.json` |
| Down-Migration | `scripts/migrations/mobile_push_down.sql` |

Auslöser: Alle 2 Minuten läuft derselbe Antwort-Abgleich wie bisher (nur lesend), danach geht für jede neue
echte Antwort genau eine Push raus. Keine Push für Unzustellbar-Meldungen, Abwesenheitsnotizen und
automatische Antworten (in der App einschaltbar). Push-Text: Name, Kampagne, erste Zeile. Tippen öffnet den Verlauf.

Beim ersten Start nach dem Update werden alle bereits vorhandenen Antworten als „schon gemeldet“ markiert,
du bekommst also keine Flut alter Pushes.

## 1. Einmalig auf der VM: Schlüssel erzeugen

Auf der VM, im Ordner mit der `docker-compose.yml` (`/opt/quickly`):

```bash
sudo docker compose exec -T quickly python scripts/generate_vapid_keys.py
```

(Der Dienstname kann anders heißen, `sudo docker compose ps` zeigt ihn. Läuft das neue Image noch nicht,
den Befehl erst nach Schritt 3 ausführen.)

Es erscheinen drei Zeilen. Trage sie in `/opt/quickly/.env` ein (Datei hat chmod 600), die dritte mit deiner Mail:

```
VAPID_PUBLIC_KEY=...
VAPID_PRIVATE_KEY=...
VAPID_SUBJECT=mailto:deine-adresse@beispiel.de
QUICKLY_REFRESH_DAYS=90
```

Den privaten Schlüssel nirgends sonst hinkopieren. Wechselst du die Schlüssel später, müssen alle Geräte
„Push einschalten“ neu tippen.

Optional Telegram als Zweitweg: `TELEGRAM_BOT_TOKEN` und `TELEGRAM_CHAT_ID` ebenfalls in die `.env`,
dann in der App unter Einstellungen „Zusätzlich per Telegram“ einschalten.

## 2. Sicherung vor dem Update

Auf der VM läuft schon die wöchentliche Sicherung (`crontab -l` zeigt das Skript). Mach vorher eine frische:
dasselbe Skript von Hand starten, und prüfen, dass in `/opt/quickly/backups` eine neue Datei mit heutigem Datum liegt.
Ohne frische Sicherung nicht weitermachen. Dazu den aktuellen Stand notieren:

```bash
cd /opt/quickly/src && git rev-parse HEAD
```

## 3. Update einspielen

Erst, wenn der PR gemergt ist (Branch `safak-hosting`):

```bash
cd /opt/quickly/src && git pull && cd .. && sudo docker compose up -d --build
sudo docker compose logs --tail=50 quickly
```

Beim Start legt Quickly selbst die neue Tabelle `push_subscription` und zwei zusätzliche Spalten in
`reply_inbox` an (`push_notified_at`, `note`). Das ist rückwärtskompatibel: alter Code ignoriert beides.

## 4. Rollback

Der Code-Rollback reicht, die Datenbank muss nicht zurück:

```bash
cd /opt/quickly/src && git checkout <notierter-Stand> && cd .. && sudo docker compose up -d --build
```

Willst du die neuen Spalten und die Tabelle auch entfernen (optional), erst Sicherung, dann
`scripts/migrations/mobile_push_down.sql` ausführen (Anleitung in der Datei). Beim Supabase-Schema `quickly`
musst du dafür die Verbindung nutzen, die auch die App benutzt.

## 5. Installieren und Push einschalten

### Android (Chrome)

1. Chrome öffnen, `https://quickly.136.92.29.163.sslip.io/m` aufrufen, mit deinem Quickly-Konto anmelden.
2. Menü (drei Punkte) → „App installieren“ (oder „Zum Startbildschirm hinzufügen“). Chrome legt eine echte App mit Quickly-Symbol an.
3. App vom Startbildschirm öffnen → unten „Einstellungen“ → „Push einschalten“ → Benachrichtigungen erlauben.
4. „Test senden“ tippen. Die Test-Push muss in wenigen Sekunden kommen.
5. Android-Einstellungen → Apps → Quickly → Akku: „Nicht optimieren“ wählen, sonst kommen Pushes bei Doze verspätet.

Die Anmeldung bleibt dauerhaft (`QUICKLY_REFRESH_DAYS`); jedes Öffnen verlängert sie.

### Eigene APK statt Chrome-Installation (optional)

Wenn du eine „echte“ APK-Datei willst (wird nie veröffentlicht, nur auf deinem Handy): `android/twa-manifest.json`
ist die Vorlage für Bubblewrap (Google-Werkzeug, das die Web-App als Android-App verpackt). Auf dem PC mit Node.js:

```bash
npm i -g @bubblewrap/cli
cd android
bubblewrap init --manifest=https://quickly.136.92.29.163.sslip.io/manifest.webmanifest
bubblewrap build
```

Stolpersteine beim Bau (Windows): Bubblewrap 1.x verlangt Build-Tools 36.1.0 und im SDK-Ordner einen Ordner `tools`
(leer anlegen genügt). Fehlt `splashScreenFadeOutDuration` im Manifest, bricht Gradle ab (ist in der Vorlage gesetzt).
Danach `gradlew assembleRelease`, mit `zipalign` ausrichten und mit `apksigner` signieren.

Beim ersten Lauf fragt Bubblewrap nach JDK/Android-SDK. Den Schlüsselspeicher (`*.keystore`,
bleibt auf deinem PC, nie ins Repo) und sein Passwort sicher aufbewahren. Dann den Fingerabdruck holen:

```bash
keytool -list -v -keystore quickly-release.keystore -alias quickly
```

`SHA256: AA:BB:...` und den Paketnamen (`de.quickly.app`, falls geändert den neuen) auf der VM in `.env`:

```
ANDROID_PACKAGE_NAME=de.quickly.app
ANDROID_CERT_SHA256=AA:BB:...
```

Container neu starten (`sudo docker compose up -d`). Die `app-release-signed.apk` aufs Handy kopieren, „Installation
aus unbekannten Quellen“ für den Dateimanager erlauben, antippen. Ohne die zwei Werte öffnet die App mit einer
Adressleiste, sonst vollbildig. Push funktioniert über Chrome, die Einrichtung in der App ist dieselbe wie oben.
Diese APK-Vorlage ist nicht von mir gebaut oder getestet worden.

### iPhone (nur falls je nötig)

Push geht erst ab iOS 16.4 und nur, wenn die App auf dem Home-Bildschirm liegt: Safari → Teilen → „Zum
Home-Bildschirm“, App von dort öffnen, dann „Push einschalten“. Die App erklärt das auch selbst.

## Was getestet wurde

Automatisch (`tests/test_mobile_push.py`, 25 Tests, kein Netz, kein echter Versand):
Abo anlegen/doppelt/abmelden, Abo ohne VAPID abgelehnt, nur der öffentliche Schlüssel wird ausgeliefert, jede
Mobile-Route verlangt Login (401 ohne), Push bei neuer Antwort mit Name/Kampagne/erster Zeile und Link zum
Verlauf, genau einmal pro Antwort, keine Push für Bounce/Abwesenheit/Auto (und per Schalter doch),
Push abschaltbar, alte Antworten werden nie gemeldet, Sammelmeldung ab 6 neuen, tote Abos (410) werden gelöscht,
Telegram nur wenn eingeschaltet, Push-Modul importiert den Versandweg nicht, Liste „unbeantwortet“,
Verlauf mit allen Mails, Senden ohne `confirm` sendet nichts, Vorschau sendet nichts, bestätigtes Senden
nutzt dasselbe Postfach und denselben Thread und steht im Protokoll, Fehler beim Senden wird gemeldet,
erledigt und Notiz, Manifest/Service Worker/Icons/assetlinks. Der echte pywebpush-Signaturweg mit einem
frisch erzeugten Schlüssel wurde ohne Netz geprüft. Das Frontend baut fehlerfrei (`npm run build`).

Die bestehende Testsuite: 740 bestanden. 6 Tests schlagen fehl (`test_mcp_setup_api`,
`test_pause_inbox_and_bulk_duplicates`, `test_queue_logic::test_list_and_get_include_counts`,
zwei in `test_schedule_api`, `test_settings_api`); dieselben 6 schlagen auch auf dem unveränderten `safak-hosting` fehl.

## Nach dem Deploy selbst prüfen

1. `https://quickly.136.92.29.163.sslip.io/health` meldet `ok`, Kampagnen und Unibox laufen wie vorher.
2. `/manifest.webmanifest` und `/sw.js` öffnen sich im Browser (keine Anmeldeseite).
3. App installieren, anmelden, „Push einschalten“, „Test senden“: Push kommt an.
4. Sperrbildschirm: Push-Tipp öffnet die App direkt im richtigen Verlauf.
5. Echte neue Antwort abwarten (bis ca. 12 Minuten, 10 Min Unibox-Abgleich plus 2 Min): kommt genau eine Push?
6. Unter „Unbeantwortet“ erscheint sie; „Senden…“ zeigt Von/An/Betreff, „Abbrechen“ sendet nichts.
7. Eine echte Antwort an dich selbst schicken (Testkampagne oder eigenes Postfach), „Ja, senden“ tippen:
   kommt sie im selben Thread an, vom selben Postfach? Folgemails an den Lead bleiben gestoppt?
8. Eine Abwesenheitsnotiz oder Unzustellbar-Meldung erzeugen: keine Push.
9. Nach App-Neustart und einem Tag: noch angemeldet?
10. Versandverhalten unverändert: Postfach-Limits und Tagesversand wie zuvor (diese Änderung fasst sie nicht an).

## Bekannte Grenzen

- Die Oberfläche wurde gebaut und kompiliert, aber nicht von mir im Browser durchgeklickt (kein lokaler Testserver
  mit Beispieldaten). Bitte beim ersten Durchlauf aufmerksam sein.
- Push kommt nach dem Abgleich (bis ca. 12 Minuten, meist früher), nicht in der Sekunde der Mail.
- Antwortentext im Verlauf ist reiner Text (keine Bilder, kein HTML), das ist Absicht.

Die Fingerabdruck-Zeile für die erste, bereits gebaute APK (Schlüssel liegt nur auf Safaks PC):
`ANDROID_CERT_SHA256=8E:E0:6A:FF:5D:48:16:26:59:DC:F3:1C:94:22:A6:D1:A5:67:EE:5E:8E:C5:9B:48:FB:62:49:AE:52:5B:86:E4`
