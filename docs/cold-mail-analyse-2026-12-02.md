# Cold-Mail-Analyse, 2. Dezember 2026

Nur Lesen. Diese Datei ändert keinen Versand, legt keine Variante an, startet keine Kampagne und verbindet sich mit keiner Datenbank, keinem Host und keinem SMTP. Die Zahlen unten stammen aus der Vorgabe des Owner-Bots (read-only SELECT, Stand 2.12.2026 etwa 11:25 Uhr Berlin). Sie wurden hier nicht erneut abgefragt. Der Code stammt aus diesem Repository, Stand `main` nach `git fetch origin main`.

Kampagne 2 „Initiativbewerbung Meta-Ads DACH“ ist seit der Freigabe von Safak am 30.11.2026, 12:27 Uhr („Ja, mach okay und starte“) aktiv. 449 Erstmails (`sequence_index` 0), etwa 60 pro Tag, 663 Enrollment mit Status `active` übrig, 0 Zeilen in `sequence_variant`. Test T1 (865 noch nicht angeschriebene Leads, eine Variable, nur der Schlusstext) wurde nie gestartet.

## 1. Lebender K2-Text gegen die festen Regeln

Betreff, wie vorgegeben:

> Initiativbewerbung als freier Video-Editor für Ihre Meta-Anzeigen

Text, wie vorgegeben:

> Guten Tag,
>
> ich bin Safak Tepecik aus Schwerte und bewerbe mich bei Ihnen initiativ als freier Video-Editor für Ihre Meta- und TikTok-Anzeigen.
>
> In der Meta-Werbebibliothek habe ich gesehen, dass Sie gerade Anzeigen schalten. Ich schneide neue Hooks für die ersten Sekunden, Reels und KI-gestützte Varianten Ihrer Videos, auf Deutsch und Englisch.
>
> {{referenz_satz}}
>
> Wenn Sie dafür jemanden suchen, genügt eine kurze Antwort. Wenn kein Bedarf ist, reicht ein kurzes Nein, dann melde ich mich nicht mehr.
>
> Viele Grüße
> Safak Tepecik
> +49 1511 0085827

Wörter: Leerzeichen-Trennung, Signatur (Viele Grüße, Name, Telefon) nicht mitgezählt. Der feste Text ohne `{{referenz_satz}}` hat **74 Wörter**. Der Platzhalter zählt darin nicht mit, weil seine Länge hier nicht vorliegt. Ob der versendete Text bei etwa 90 Wörtern bleibt, hängt an diesem Satz. Der Betreff hat 7 Wörter.

| Regel | Befund |
| --- | --- |
| Initiativbewerbung, Sie-Form, Deutsch, Freelancer | Sie-Form und Deutsch stimmen. „freier Video-Editor“ ist die Freelancer-Rolle. |
| Das Wort „Initiativbewerbung“ in Betreff und Text | Im Betreff steht es. Im Text steht nur „initiativ“, das Wort „Initiativbewerbung“ fehlt. |
| Etwa 90 Wörter ohne Signatur | 74 feste Wörter plus der unbekannte `{{referenz_satz}}`. Die Grenze ist damit nicht vollständig geprüft. |
| Kein Preis, kein Link, kein Werbeton, keine Füllfloskeln | Im vorgegebenen Text kein Preis, kein Link, kein Ausrufezeichen, kein Emoji, kein „Mehrwert“, kein „maßgeschneidert“, kein „Ich hoffe, diese Mail erreicht Sie“, kein Superlativ, kein Frage-Betreff. Bindestriche stehen nur in Wörtern (Video-Editor, Meta-, KI-gestützte), nicht als Gedankenstrich zwischen Sätzen. |
| Nur echte Referenzen und Beobachtungen | Der Satz „dass Sie gerade Anzeigen schalten“ ist für jeden Lead derselbe allgemeine Satz. Er ist keine Beobachtung zu diesem einen Lead. Was `{{referenz_satz}}` einsetzt, liegt in dieser Datei nicht vor und wurde nicht aus der Datenbank gelesen. |
| No-oriented Frage und Opt-out | Der lebende Schluss ist keine Nein-Frage. „ein kurzes Nein“ stößt hier nicht mit einer Nein-Frage zusammen. |

Küchen Palast und Speekly kommen in diesem Text nicht vor. Es gibt darin nichts, das fälschlich als organisch bezeichnet wäre.

Harte Bounces unter den Erstmail-Leads: 4/449 = 0,89 %. Beschwerden: 0. Die Default-Schwellen im Code (`app/warmup.py`, `auto_pause_reason`) liegen bei Hard-Bounce über 3 % und Beschwerde über 0,3 %, pro Postfach, Fenster 14 Tage, mindestens 20 Sendungen. Die genannten Kampagnenzahlen liegen unter diesen Defaults. Die Raten je Postfach wurden hier nicht gelesen. Aus den gegebenen Zahlen folgt keine automatische Pause.

Positive Antworten, Handklassifikation des Owners: 4 von 449 = 0,89 % (Anja Staubli, natural elements, Rubino, ETHS/Daniel Stehlik). natural elements wurde später abgelehnt; die Quote 4/449 ist die mitgelieferte Zählung. Unter 20 positiven Fällen bleibt das eine Hypothese. Von 40 gesichteten Antworten: 4 positiv, 6 negativ, 1 Abmeldewunsch, etwa 28 automatisch oder neutral, 1 leeres Snippet (Autohaus Engel) noch offen.

## 2. T1-Power für die übrigen etwa 663 aktiven Leads

Formel, zweiseitiger Zweistichproben-Test auf zwei Anteile, Alpha 0,05, Power 80 %, gleiche Armgröße n:

```text
n = ( Z_{1-a/2} * sqrt(2 * p_bar * (1 - p_bar))
    + Z_{1-b}   * sqrt(p1*(1-p1) + p2*(1-p2)) )^2
    / (p2 - p1)^2
```

`p_bar = (p1 + p2) / 2`. `Z_{1-a/2} = 1,959964` (Quantil 0,975). `Z_{1-b} = 0,841621` (Quantil 0,80). n ist die Zahl pro Arm. Die kleinste Rate `p2` über der Basis, bei der dieses n höchstens 331 ist, wurde per Bisektion auf derselben Formel bestimmt.

663 / 2 = 331,5. Gerechnet ist **n = 331 pro Arm** (abgerundet). 332 statt 331 ändert die zweite Nachkommastelle.

| Basis p1 | Anderer Arm p2 bei 80 % Power | Absoluter Sprung | Vielfaches |
| --- | --- | --- | --- |
| 0,9 % (4/449) | 4,39 % | +3,49 Prozentpunkte | etwa 4,9-fach |
| 1,2 % (alte Planbasis) | 4,95 % | +3,75 Prozentpunkte | etwa 4,1-fach |

Zur Kontrolle der alten Angabe: 865 / 2 = 432,5, also n = 432. Von 1,2 % aus liegt die 80-%-Schwelle bei 4,32 %. Das trifft die genannte alte MDE „1,2 % nach 4,3 %“. Mit 331 pro Arm ist dieselbe Schwelle nicht mehr erreichbar: Power für 1,2 % gegen 4,3 % ist etwa 0,69. Der jetzt erkennbare Sprung ist größer als im ursprünglichen Plan.

Erwartete positive Fälle pro Arm bei der Basis: 0,9 % × 331 ≈ 3,0 und 1,2 % × 331 ≈ 4,0. An der 80-%-Schwelle bei Basis 0,9 % wären es etwa 3 gegen 15, zusammen etwa 18. Das bleibt unter 20. Ein p-Wert unter 0,05 an genau dieser Schwelle wäre nach der 20er-Regel weiter eine Hypothese. Bei Basis 1,2 % gegen 4,95 % läge die Summe bei etwa 20.

Ein Verdoppler (0,9 % nach 1,8 %) braucht nach derselben Formel etwa 2580 pro Arm. Dafür reichen 663 Leads nicht.

Die Normalapproximation ist bei etwa 3 erwarteten Fällen pro Arm dünn. Die Tabelle ist die verlangte Planrechnung, kein Nachweis, dass der Test bei so wenigen Fällen sauber trägt.

Eine Variante jetzt teilt nur die übrigen Leads. Die 449 schon versendeten Erstmails haben nur den heutigen Text bekommen und können nicht mehr in T1.

## 3. Optionen für Safak

Nichts davon ist umgesetzt. Keine Pause, kein Start, keine Variante.

**(a) Standard weiter senden, T1 streichen oder verschieben.** Das passt zu den Zahlen. Die übrigen 663 Leads erkennen nur einen Sprung von etwa 0,9 % auf 4,4 % oder von 1,2 % auf 5,0 %. Der ursprüngliche Plan war schon schwach (1,2 % auf 4,3 %) und ist mit der halben Stichprobe schwächer. Unter 20 positiven Fällen bleibt jedes Ergebnis eine Hypothese. T1 kann auf eine neue Kohorte warten, bei der Stichprobe, Ende und Gewinnerregel vor der ersten Mail feststehen. Ein Verdoppler braucht etwa 2580 pro Arm.

**(b) Pausieren, bis T1 freigegeben ist und eine Variante existiert.** Die gegebenen Bounce- und Beschwerdezahlen lösen die Default-Stoppregel nicht aus. Eine Pause erzeugt keine zusätzliche Power. Dieselben 663 Leads bleiben für einen kleinen CTA-Unterschied zu klein. Sinnvoll nur, wenn diese 663 ausdrücklich für einen späteren, größeren Plan zurückgehalten werden sollen.

**(c) T1-B jetzt nur auf die übrigen Leads, mit neuer schriftlicher Regel.** Auch das ist hier nicht angelegt. Wenn Safak es später will, müsste die Regel vor dem Anlegen der Variante feststehen:

- Kohorte: die zu diesem Zeitpunkt noch `enrollment_status = active` Leads in Kampagne 2, nur `sequence_index` 0. Die Vorgabe nennt 663. Schon geloggte Erstmails bleiben draußen. Bei einer späteren Freigabe wäre neu zu zählen.
- Eine Variable: nur der Schluss. Betreff und der übrige Text bleiben Arm A. Kein Follow-up, solange dieser Test läuft. Ob Kampagne 2 heute einen zweiten Schritt hat, steht nicht im Repository und wurde nicht abgefragt.
- Ende: sobald jeder Lead dieser Start-Kohorte einen `email_log`-Eintrag mit `sequence_index` 0 hat oder nicht mehr sendefähig ist. Bei den genannten etwa 60 Mails pro Tag sind 663 Mails etwa 11 Sendetage. Das ist eine Rechnung aus der Vorgabe, kein gesetztes Datum. Kein Zwischenauswerten.
- Gewinner nur bei p < 0,05 im zweiseitigen Zweistichproben-Test und mindestens 20 positiven Fällen in beiden Armen zusammen. Darunter bleibt es eine Hypothese, und der Standardtext bleibt.
- Arm B: `subject` leer im Sinn von NULL, nicht als leerer String. Ein leerer String wird beim Senden als Antwort im selben Thread behandelt (`app/jobs.py`, leerer Betreff). Der Text von B steht in Abschnitt 4.

Abschnitt 6 zeigt, warum (c) auf dem heutigen Code kein sauberes 50/50 bleibt, sobald eine globale Neuberechnung der Queue läuft. Zusammen mit der schwachen Power ist (a) die Option, die zu den Zahlen passt.

## 4. Textvorschläge

Vorschläge, nicht angelegt und nicht gesendet. Eine Variable pro Test.

### T1-B, einzige Änderung ist der Schluss

Betreff unverändert: „Initiativbewerbung als freier Video-Editor für Ihre Meta-Anzeigen“.

> Guten Tag,
>
> ich bin Safak Tepecik aus Schwerte und bewerbe mich bei Ihnen initiativ als freier Video-Editor für Ihre Meta- und TikTok-Anzeigen.
>
> In der Meta-Werbebibliothek habe ich gesehen, dass Sie gerade Anzeigen schalten. Ich schneide neue Hooks für die ersten Sekunden, Reels und KI-gestützte Varianten Ihrer Videos, auf Deutsch und Englisch.
>
> {{referenz_satz}}
>
> Spricht etwas dagegen, wenn ich Ihnen dazu kurz mehr schreibe? Passt es nicht, antworten Sie einfach mit „kein Bedarf“, dann melde ich mich nicht mehr.
>
> Viele Grüße
> Safak Tepecik
> +49 1511 0085827

76 feste Wörter ohne Signatur und ohne `{{referenz_satz}}` (Arm A: 74). Der Schluss allein hat 25 Wörter, der lebende Schluss 23.

Prüfung auf KI-Füllsel, Arm B: kein „Ich hoffe, diese Mail erreicht Sie“, kein Gedankenstrich als Verbindung, kein „Mehrwert“, kein „maßgeschneidert“, kein Superlativ, kein Ausrufezeichen, kein Emoji. Der Betreff ist keine Frage. Die Frage steht im Text und ist die eine Testvariable. Der Opt-out ist „kein Bedarf“, nicht „ein kurzes Nein“.

Das Wort „Initiativbewerbung“ fehlt in Arm A und in Arm B im Text. Es in nur einem Arm zu ergänzen, wäre eine zweite Variable. Eine Ergänzung müsste vor einem Test in beiden Armen gleich sein und wäre dann keine Testvariable. Ein solcher Ersatz, nur als Vorschlag für den einen lebenden Text, außerhalb eines Tests: „und sende Ihnen diese Initiativbewerbung als freier Video-Editor“ statt „und bewerbe mich bei Ihnen initiativ als freier Video-Editor“. Das sind 73 feste Wörter ohne den Platzhalter. Nicht eingesetzt.

### Späterer Test, nur wenn T1 gestrichen oder fertig ist

Nächste Variable nach dem CTA: der Beobachtungssatz. Arm A behält „In der Meta-Werbebibliothek habe ich gesehen, dass Sie gerade Anzeigen schalten.“ Arm B ersetzt nur diesen Satz durch einen Satz, der für diesen Lead schon vorliegt. Hier steht kein erfundener Satz, kein Firmenname und keine Zahl.

Feste Wörter von Arm B ohne diesen einen Satz, ohne Signatur und ohne `{{referenz_satz}}`: 63. Dazu kommt die echte Beobachtung und der Platzhalter.

> Guten Tag,
>
> ich bin Safak Tepecik aus Schwerte und bewerbe mich bei Ihnen initiativ als freier Video-Editor für Ihre Meta- und TikTok-Anzeigen.
>
> [Ein Satz, der zu diesem Lead schon gespeichert ist. Kein allgemeiner Satz und nichts, das hier erfunden wird.] Ich schneide neue Hooks für die ersten Sekunden, Reels und KI-gestützte Varianten Ihrer Videos, auf Deutsch und Englisch.
>
> {{referenz_satz}}
>
> Wenn Sie dafür jemanden suchen, genügt eine kurze Antwort. Wenn kein Bedarf ist, reicht ein kurzes Nein, dann melde ich mich nicht mehr.
>
> Viele Grüße
> Safak Tepecik
> +49 1511 0085827

Dieselbe Füllsel-Prüfung wie beim lebenden Text: die verbotenen Muster kommen nicht vor. `render_body` in `app/sender.py` lässt unbekannte `{{...}}`-Platzhalter stehen. Ein neuer Platzhalter darf nur verwendet werden, wenn bei jedem Lead dieses Arms ein echter Satz in den Lead-Daten steht. Sonst ginge der Roh-Token mit hinaus. Stichprobe, Ende und Gewinnerregel müssten vor dem ersten Versand dieses Tests neu feststehen. Während so eines Tests kein Follow-up.

## 5. Kampagne 4 und YouTube (Kampagne 5)

Texte und Hinweise sind Vorschläge. Nichts wurde gestartet, kein Flag wurde geändert.

### Kampagne 4 „Lokale B2B-Leads Schwerte/Ruhrgebiet“

Pausiert, 800 Leads, 0 Sequenzschritte, Abmelde-Header noch an, kein Text. Vor einem Start fehlt der ganze Schritt 0 (Betreff und Text), und der Abmelde-Header müsste aus sein. Safak hat am 30.11. gesagt, Bewerbungen sollen keinen Abmeldelink haben. Im Code hängt der Link im Footer und der `List-Unsubscribe`-Header an `add_unsubscribe_header` (`app/jobs.py`, `apply_footer_to_body`). Es gibt keine Beobachtung zu diesen Leads in der Vorgabe. Ein Starttext darf deshalb keinen Satz der Art „ich habe gesehen, dass Sie …“ enthalten.

Vorschlag für einen einzelnen Text, ohne Test und ohne erfundene Beobachtung. Angebot wie in K2, ohne die Behauptung, dieser Lead schalte gerade Anzeigen. 59 Wörter ohne Signatur. Betreff 4 Wörter. „Initiativbewerbung“ steht in Betreff und Text.

> Betreff: Initiativbewerbung als freier Video-Editor
>
> Guten Tag,
>
> ich bin Safak Tepecik aus Schwerte und sende Ihnen diese Initiativbewerbung als freier Video-Editor für Meta- und TikTok-Anzeigen.
>
> Ich schneide neue Hooks für die ersten Sekunden, Reels und KI-gestützte Varianten, auf Deutsch und Englisch.
>
> Wenn Sie dafür jemanden suchen, genügt eine kurze Antwort. Wenn kein Bedarf ist, reicht ein kurzes Nein, dann melde ich mich nicht mehr.
>
> Viele Grüße
> Safak Tepecik
> +49 1511 0085827

Füllsel-Prüfung: keines der verbotenen Muster. Kein Preis, kein Link, Sie-Form, kein Werbeslogan aus der Sperrliste. Ob das Meta-/TikTok-Angebot zu lokalen B2B-Leads passt, ist eine Entscheidung von Safak. Der Text ist nicht startbereit, solange der Abmelde-Header an ist und solange kein Entschluss zum Angebot vorliegt.

### Kampagne 5, YouTube-Creator DACH

Pausiert, 355 Leads, 2 Schritte. Betreff Schritt 0: „Initiativbewerbung als freier Mitarbeiter für Schnitt und Reels“. Der mitgelieferte Anfang lautet „Hallo {{anrede}}“ und dann „bewerbe mich bei Ihnen initiativ als freier Mitarbeiter …“. In diesen mitgelieferten Sätzen fehlt das Wort „Initiativbewerbung“ im Text. Der vollständige Body lag hier nicht vor, deshalb wird er nicht nachgebaut.

Vor einem Start:

- `add_unsubscribe_header` und `add_one_click_unsubscribe` stehen auf true. One-Click wird nur gesetzt, wenn der Header an ist (`app/jobs.py`). Beides müsste vor einem Start aus sein, passend zur Aussage vom 30.11. Hier nicht geändert.
- Die Schreibregel „höchstens ein Follow-up“ ist im Code keine Grenze. `reserve_slots_for_lead` plant jeden Schritt mit Index über dem letzten geloggten Schritt (`app/queue_logic.py`). Kampagne 5 hat genau einen Follow-up (Schritt 1 nach 4 Tagen, leerer Betreff). Das erfüllt die Schreibregel „höchstens einer“. Ein leerer Betreff wird als Antwort im selben Thread gesendet. Während eines Tests darf dieser Follow-up nicht mitlaufen, weil T1 für die Testdauer keinen Follow-up vorsieht. Als normaler Versand ohne Test bleibt der eine Follow-up innerhalb der Schreibregel.
- Küchen Palast Krefeld bleibt Paid Ads (Meta). Yoga by Linda Dortmund ist in der Vorgabe als Reels genannt, ohne die Bezeichnung organisch oder bezahlt. Speekly steht in dem mitgelieferten YouTube-Text nicht und wird hier nicht ergänzt.
- `{{beobachtung}}` und `{{anrede}}` müssen echte Lead-Daten sein. Ein unbekannter Platzhalter bleibt wörtlich stehen.
- In der YouTube-Signatur ist keine Telefonnummer. Das ist der mitgelieferte Stand. Die Regeln verlangen keine Telefonnummer.

Vorschlag nur für den ersten Satz, Rest des Owner-Texts unverändert, nicht eingesetzt: „ich bin Safak Tepecik aus Schwerte und sende Ihnen diese Initiativbewerbung als freier Mitarbeiter für Videoschnitt, Reels und 3D-Videos.“ Damit stünde das verlangte Wort im Text. Ob es im nicht mitgelieferten Rest schon steht, ist hier offen.

Schritt 1, wie vorgegeben, Vorschlag ohne Änderung: „falls Sie für Schnitt, Reels oder 3D-Videos jemanden suchen, bin ich weiter als freier Mitarbeiter ansprechbar.“ plus der vorhandene Nein-Ausweg. Während eines Tests würde dieser Schritt ausbleiben müssen.

## 6. Code: Was eine einzelne Variante an einer laufenden Kampagne tut

Die Ziehung ist gleichverteilt über den Standardtext und jede aktivierte Variante. Eine aktivierte Variante ergibt zwei Lose, also 50/50 in diesem einen Zug.

`SequenceVariant` in `app/models.py`:

```text
When a step has one or more enabled variants, the sender picks one at
random (uniform distribution) instead of the step's default content.
Both the default content AND named variants participate equally in the
random draw (i.e., default + N variants → N+1 options).
```

`_assign_variants_to_slots` in `app/routers/schedule.py` schreibt das Los auf `queue_slot.variant_id`. NULL bedeutet dort Standardtext:

```python
# options: None = default content, or any enabled variant
chosen = random.choice([None] + enabled_variants)
```

Diese Funktion läuft am Ende von `recalculate_all_campaigns`. Sie würfelt jeden noch vorhandenen Slot neu, auch wenn dort schon eine `variant_id` steht. `create_variant` und `update_variant` in `app/routers/campaigns.py` rufen diese Neuberechnung nicht auf. Eine neue Variante lässt bestehende Slots auf NULL.

Beim Senden (`run_send_job` und `send_slot_job` in `app/jobs.py`) gilt ein gesetztes `slot.variant_id` nur, wenn die Variante noch aktiv ist. Ist `variant_id` NULL, würfelt der Sender noch einmal:

```python
# Fallback: random selection (legacy slots without pre-assignment)
if chosen is None:
    options = [None] + enabled_variants
    chosen = random.choice(options)
```

NULL ist damit zwei Dinge zugleich: „Standard wurde gezogen“ und „noch nichts zugewiesen“. Nach einer Neuberechnung bleiben die Slots mit Varianten-ID bei der Variante. Die Slots mit NULL werden beim Senden erneut gezogen. Von den Mails, die nach so einer Neuberechnung hinausgehen, erwarten etwa drei Viertel die Variante und ein Viertel den Standardtext. Solange keine Neuberechnung gelaufen ist und die Slots NULL bleiben, ist jeder Send 50/50.

Wann die nächste Neuberechnung auf dem laufenden Host kommt, wurde nicht beobachtet. Der Code plant sie beim Start (`app/main.py`), im Send-Job nach einem Rate-Limit und nach vielen anderen Änderungen (Leads, Sequenzen, Postfächer, Einstellungen). `create_variant` allein stößt sie nicht an.

Schon versendete Leads bekommen dieselbe Erstmail nicht noch einmal.

- `reserve_slots_for_lead` plant nur Schritte mit Index größer als der höchste schon in `email_log` stehende Index. Ist alles schon gesendet, legt die Funktion keinen Slot an.
- `delete_slots_for_logged_steps` löscht Slots, deren Schritt schon einen `email_log` hat.
- `_step_already_logged` bricht einen veralteten Slot ab, statt ihn zu senden. Der Log-Eintrag wird vor dem Netzwerk-Send geschrieben und ist die Markierung, dass der Schritt vergeben ist.
- `email_log.variant_id` wird in demselben Schritt gesetzt wie der Log (`variant_id=chosen_variant_id`). `_assign_variants_to_slots` ändert nur `queue_slot`, nicht alte Logs. NULL im Log heißt: es wurde der Standardtext gesendet.

`enrollment_status` wechselt in `_update_enrollment_after_send` von `active` auf `contacted`, sobald gesendet wurde. Die 663 mit Status `active` sind damit im Code die noch nicht angeschriebenen Enrollments. Die Queue nimmt zusätzlich `contacted` auf, damit Follow-ups einen Slot bekommen. Filter (Prüfung `invalid` / `risky` / `pending`, `sending_paused`, Interesse, `stop_on_reply`) können die 663 noch verkleinern. Diese Filter wurden nicht neu gezählt.

Varianten gelten nur für `sequence_type != "personalized"`. Für eine personalisierte Sequenz lehnt `create_variant` mit HTTP 400 ab. Der lebende K2-Text wurde als ein gemeinsamer Schritt beschrieben. Der `sequence_type` dieses Schritts wurde nicht aus der Datenbank gelesen. Wäre er `personalized`, gäbe es keine A/B-Ziehung.

Ein gelöschter Varianten-Datensatz setzt `variant_id` per Foreign Key auf NULL (`ondelete="SET NULL"`). Das betrifft auch alte `email_log`-Zeilen. Für eine spätere Auswertung müsste die Variante stehen bleiben.

Kurz: Eine aktivierte Variante würfelt die noch nicht geloggten Slots. Die 449 schon geloggten Erstmails werden davon nicht erneut gesendet. Ein sauberes, stehenbleibendes 50/50 über die ganze restliche Queue liefert der Code nicht, sobald `recalculate_all_campaigns` gelaufen ist.
