# Häufige Fragen (technisch)

Fragen zu den Funktionen, die seit dem Release 0.10.2 dazugekommen sind (Versionen 0.10.3 und 0.11.0, noch unveröffentlicht), mit kurzer und genauer Antwort.
Die Gründe und Einzelheiten stehen in der [Anleitung](ANLEITUNG.md), die Liste der Änderungen im [Änderungsprotokoll](../CHANGELOG.md).
*English: [FAQ.md](FAQ.md)*

So liest du es: **Direkt** heißt die Betriebsart *Direkt* des Autos (Plugwhen schaltet die Wallbox selbst). Was mit
*Annahme, am Auto zu prüfen* markiert ist, ist an einer echten Wallbox nicht geprüft; die Anleitung sagt dasselbe.

## Zuerst: Betriebsarten und Schalter

**Welche Betriebsart tut was?**
Nur *Direkt* und *Über evcc* schalten etwas; *Über evcc* schreibt nur in evcc. In *Lernen* und *Aus* schaltet Plugwhen nichts und gibt zurück, was es selbst
gesetzt hat. Plan und Anzeige werden in jeder Betriebsart mit denselben Regeln gerechnet, mit zwei Ausnahmen: Eine Start/Stopp- oder Schalter-Wallbox plant nur in *Direkt*
keine Sonne, und die Schalt-Zeilen (Mischbetrieb, Sicherheitsnetz, Startvorhalt) werden nur in *Direkt* angezeigt.
Siehe [Anleitung, Überblick](ANLEITUNG.md#die-neuen-funktionen-seit-0102-im-überblick-wann-jede-wirkt-und-wie-man-sie-abschaltet).

**Welche neuen Funktionen haben einen Schalter, welche nicht?**

| Funktion | So schaltest du sie ab |
|---|---|
| Ladestrom zur Planung | Schalter *Ladestrom zur Planung* (standardmäßig aus) |
| Mischbetrieb | Schalter *Mischbetrieb* (standardmäßig an) |
| Mit dem längsten Tag planen | Schalter *Mit dem längsten Tag planen* (standardmäßig an; aus = der übliche Tag) |
| Sonne plus Mindeststrom | Auswahl *Sonnenladen* auf *Nur Sonne* (Standard) |
| Meldung: Ladung fertig | Schalter (standardmäßig aus) |
| Pause und ihre Kopplung mit dem Wächter | Auswahl *Pause* auf *Aus*; Schalter *Pause mit Wächter koppeln* (standardmäßig an) |
| Kosten in € | *Strompreis je kWh* leer lassen |
| Generische Wallbox | *Direkt* nicht wählen, oder die Felder *Wallbox-Schalter* / *Ladestrom* des Autos leeren |
| Startvorhalt | kein eigener Schalter: entfällt, wenn der Wächter nicht gewählt, nicht *aktiv* oder pausiert ist oder sein *Vorausschauend drosseln* aus ist |
| Wochenend-Frist, Frist des Volladens | kein Schalter (ohne Solarprognose tun sie nichts); die Frist des Volladens und der Sonnenbonus verschwinden mit dem Schalter *Einmal pro Woche voll laden* aus |
| Sicherheitsnetz bei Moduswechsel, Start/Stopp, Schalter | kein Schalter |
| Sonne zählt nur, wenn nutzbar (B), Auffüllen bei einer Fahrt (C), Plan folgt der Steckgewohnheit (L1) | **kein Schalter** |

Für B, C und L1 gibt es ehrlich gesagt keinen Schalter: Es sind Korrekturen der Planung. Der einzige Hebel ist *Für so viele Tage auf einmal laden* = 1: Dann gibt es
keinen Plan für mehrere Tage, B und C haben nichts, worauf sie wirken (L1 bleibt).

**Muss ich das Dashboard neu erstellen?**
Ja, nach dem Update (*Dashboard erstellen*): Die neuen Karten und Zeilen (Pause, Jetzt laden, Zeilen des Mischbetriebs, Sonnenladeplan, Kosten, Hinweise in *Plan für evcc*) kommen aus dem Dashboard.
Die Texte aus 0.10.3 (Auto unterwegs) kommen vom Sensor und brauchen nichts.

## Ladestrom zur Planung

**Was macht *Ladestrom zur Planung*?**
Es stellt den Ladestrom der Wallbox auf die Leistung, die Plugwhen für die Viertelstunde geplant hat, damit die Wallbox nicht mit voller Leistung lädt und der
Wächter sie nicht zurückholen muss. Schalter je Auto, **standardmäßig aus**.

**Wann wirkt es, wann nicht?**
Nur in *Direkt*, nur mit dem Schalter an und nur, solange Plugwhen die Wallbox selbst aus dem Netz laden lässt: *Moduswechsel* in den Netz-Viertelstunden, *nur Start/Stopp* und ein
Schalter zwischen Start und Stopp (zuerst der Strom, dann an; aus, dann der Strom zurück), eine Wallbox mit Abfahrtsmodus (Wattpilot) nur in den Netz-Viertelstunden des Mischbetriebs
(Default). **Nie** im Sonnenmodus (Eco) und nie im Abfahrtsmodus, nie in *Über evcc*, *Lernen*, *Aus*, in einer Pause und nie an einer Wallbox, die zwei Autos nutzen.

**Wie wird der Strom gerechnet?**
A = geplante kW · 1000 / (230 V · Phasen), abgerundet, mindestens 6 A, höchstens das Maximum. Bis 0,5 kW unter der vollen Leistung zählt als voll: Es wird
nichts geschrieben. Beispiel dreiphasig: 7,4 kW ergeben 10 A (6,9 kW). Die Phasen kommen vom Phasen-Sensor der Wallbox, sonst aus der Leistung des Autos und dem Maximum der
Wallbox. Bei einer Liste („6 A“, „8 A“, ...) gilt der nächstkleinere Eintrag.

**Hebt es den Strom je an?**
Nein, es senkt nur. Es beginnt nie, wenn der Strom schon unter dem Maximum liegt (dieser Wert ist der des Wächters oder deiner), und es hebt nie einen Wert an, den jemand anders gesenkt hat.
Der eigene Wert darf innerhalb eines Fensters wieder steigen, nie über das Original.

**Was, wenn ich (oder der Wächter) den Strom von Hand ändere?**
Ein Wert, der vom geschriebenen abweicht, gilt als fremd, sobald er nach den 120 Sekunden sichtbar ist, die ein geschriebener Wert zum Erscheinen brauchen darf (oder wenn der
geschriebene Wert vorher schon gesehen wurde): Ab dann lässt Plugwhen die Finger davon bis zum Fensterende. Dein Wert bleibt.

**Wer hat das letzte Wort, Plugwhen oder der Wächter?**
Der Wächter. Plugwhen hebt nie an, was der Wächter gesenkt hat. Endet das Fenster und der Strom ist noch niedriger, weil der Wächter drosselt, **wartet Plugwhen bis zu 6 Stunden**, bis der
Wächter freigibt; der Wächter gibt dann auf Plugwhens Wert zurück, und Plugwhen stellt sein eigenes Original wieder her. Ohne dieses Warten würde der Wächter Plugwhens gesenkten Wert für sein Original
halten, und die Wallbox bliebe dauerhaft bei z. B. 10 A (der Anlass für diese Regel ist ein Review-Fund vom 01.12.2026). Hebt jemand den Strom in der Zeit an, bleibt dieser Wert.

**Wann wird das Original zurückgegeben?**
Am Fensterende, bei einer Pause, bei *Lernen*, *Aus*, *Über evcc*, beim Abstecken und bei *Jetzt laden* (zuerst der Strom, dann volle Leistung), und nur solange der Wert noch der von
Plugwhen ist. Nach einem Neustart nur mit dem gespeicherten Eintrag.

**Welche Entität gilt bei mehreren Strom-Einstellungen?**
Zuerst die, die der Viertelstunden-Wächter regelt, sonst die am Gerät der Wallbox gefundene; das Feld *Ladestrom* des Autos gewinnt vor beiden. Bei **mehreren Kandidaten und ohne Wächter schreibt Plugwhen
nichts**; *Bereit zum Schalten?* zeigt sie an. Solange der Schalter aus ist, zeigt Plugwhen nur an, was es gefunden hat.

**Ist es an einer echten Wallbox geprüft?**
Nein. *Annahme, am Auto zu prüfen:* ob die Phasen der Wallbox bei kleinen Strömen automatisch umschalten (die Leistung ist dann niedriger als geplant; der nächste Lauf plant den Rest neu) und wie sich der Wächter
verhält, wenn Plugwhen vor seinem ersten Eingriff senkt.

## Mischbetrieb

**Was ist der Mischbetrieb?**
Für eine Wallbox mit Abfahrtsmodus (Wattpilot), in *Direkt*: Statt die ganze Zeit Next Trip folgt Plugwhen seinem Plan Viertelstunde für Viertelstunde: Sonnen-Viertelstunden im Sonnenmodus (Eco), Netz-Viertelstunden
im Netzmodus (Default), dazwischen und als Sicherheitsnetz ab dem spätesten Start der Abfahrtsmodus (20 Minuten vor der Zeit, die die Energie bei voller Leistung vor der geschriebenen Abfahrt braucht, oder vor dem
gelernten Start der Wallbox, wenn der früher liegt). Uhrzeit und Energie werden wie bisher sofort geschrieben. Schalter *Mischbetrieb* je Auto, standardmäßig an.

**Ist es eine Einbahnstraße?**
Einmal im Abfahrtsmodus für eine Abfahrt (spätester Start, ein Plan, der es nicht schafft, oder die Wallbox lädt von selbst in Next Trip), bleibt er bis zur Abfahrt oder zum Abstecken. Eine Ladung mit dem Sonnenüberschuss in
Plugwhens eigener Grundstellung (eine Lücke zwischen Sonnenfenstern) zählt nicht. Nach der Abfahrt wird ein noch angestecktes Auto wieder Viertelstunde für Viertelstunde geplant.

**Wie oft schaltet es?**
Mindestens 10 Minuten zwischen zwei Umschaltungen; von Netz zurück auf Sonne 30 Minuten (Wolken). Ein laufendes Fenster endet an seinem Ende, aber eine Netz-Viertelstunde beendet ein Sonnenfenster sofort, und ein Netzfenster endet, sobald
die geplante Energie geladen ist (Zähler der Wallbox, sonst Ladestand). Plugwhen läuft direkt nach jeder Viertelstundengrenze einmal mehr.

**Nutzt die Wallbox in Eco und in Next Trip die Sonne von selbst?**
*Annahme, am Auto zu prüfen.* Die Anleitung sagt, der Abfahrtsmodus „nutzt weiterhin zuerst die Sonne“; das ist das dokumentierte Verhalten der Wallbox, von Plugwhen nicht gemessen. Ebenfalls zu prüfen:
ob der Wattpilot die Next-Trip-Energie nach einem Teil der Ladung in Default weiterzählt und ob das Umschalten Eco, Next Trip, Eco die Sitzung neu beginnt. Plugwhens Sicherheitsnetz hängt davon nicht ab.

**Was tut der Mischbetrieb nicht?**
Er wirkt nicht in *Lernen*, *Aus*, *Über evcc*, in einer Pause und nicht an einer Wallbox für zwei Autos (sie bleibt dort in Next Trip). Für *Moduswechsel* und *nur Start/Stopp* gibt es ihn nicht als Schalter; sie bekommen
denselben ruhigen Schaltkern ohne Schalter (siehe unten).

## Startvorhalt

**Was ist der Startvorhalt?**
Ein Wattpilot plant seinen Start mit voller Leistung. Hält der Wächter die Leistung niedriger (prognostizierte Spitze), käme das Auto zu spät. In *Direkt* schreibt Plugwhen die Abfahrt um einen Vorhalt früher: die Mehrzeit bei der erwarteten mittleren Leistung
plus 10 %, höchstens 3 Stunden. Der Fall vom 01.12.2026: 32 statt 39 kWh, weil der Wächter von 02:15 bis 04:30 auf etwa 5,5 kW drosselte.

**Wann gilt er, wann nicht?**
Nur mit gewähltem Wächter, *aktiv*, nicht pausiert, mit seinem Schalter *Vorausschauend drosseln* an, und nur wenn der Plan Netzstrom braucht. Sonst wird die echte Abfahrt geschrieben. Nur solange das Auto noch nicht in Next Trip lädt (eine
laufende Ladung behält ihre Uhrzeit); eine vorgezogene Uhrzeit liegt nie in der Vergangenheit. Bei *Moduswechsel*, Start/Stopp und Schalter verschiebt er den spätesten Start des Sicherheitsnetzes genauso.

**Woher kommen die Werte?**
Ein Wächter mit eigenem Reserve-Plan (`reserve_plan`) liefert Ziel und Reserve je Viertelstunde (`throttle_source` = `plan`); ein leerer Plan heißt: keine Drosselung erwartet, Vorhalt 0. Ein älterer Wächter oder ein Plan, der älter als eine Stunde ist: eine
Schätzung (`estimate`). Angezeigt im Dashboard („Start 75 min früher ...“) und als Attribute `throttle_lead_min`, `p_eff_kw`, `throttle_reason`, `throttle_source` des *Ladeplans*. Keine Meldung. *Über evcc* bleibt unverändert.

**Warum war das Auto zur Next-Trip-Zeit nicht ganz voll? (Fall vom 03.12.2026)**
Die Uhrzeit an der Wallbox (06:47) liegt vor der echten Abfahrt (07:30). Der Startvorhalt hat gewirkt: Die Ladung begann um 04:14. Der Wächter hielt sie dann aber von etwa 04:15 bis 06:15 auf 7 bis 8 A (rund 6 kW) und hob danach nur in kleinen Schritten an (13 A, 11 A, ab 06:41 wieder 16 A); dazu war die Wattpilot um 06:36 kurz nicht erreichbar. Zur Next-Trip-Zeit stand das Auto bei 97 % statt 100 % (1,7 kWh fehlten), zur echten Abfahrt war es voll. Der Vorhalt ist eine Schätzung mit 10 % Zuschlag: Drosselt der Wächter länger oder stärker als erwartet, fehlt zur Uhrzeit der Wallbox ein Rest, zur echten Abfahrt in der Regel nicht. Der Schalter *Ladestrom zur Planung* spielt hier keine Rolle: Er wirkt nie im Abfahrtsmodus (Next Trip).

## Wochenende und Volladen

**Was ist die Wochenend-Frist?**
Mit Solarprognose wird der Plan zur ersten Abfahrt nach Sonntag 24 Uhr (Montag; nach einem Feiertag der Tag, an dem sie wirklich liegt) zweimal gerechnet: wie immer und mit dem Netz nicht vor *Abfahrt − Netzenergie / bevorzugte Leistung − 1 Stunde*. Davor wird
nur Sonne eingeplant. Ein sonniges Wochenende füllt das Auto ohne Netz, ein trübes holt das Netz erst in der Nacht zum Montag (Beispiel: 13,3 kWh, Abfahrt 07:00 ergibt Netz ab 02:40). Der späteste Netzstart hält auch Zeit für 30 % der eingeplanten Sonne frei (eine Prognose ist kein Versprechen).

**Was tut sie nicht?**
Keine neue Einstellung. Eine Fahrt am Wochenende geht vor. Kommt der späte Plan nicht ans Ziel, bleibt der normale. Ohne Prognose ändert sich nichts. Ausgeführt in *Direkt* (Mischbetrieb: Samstag Eco, Sonntag Eco und Next Trip, Default erst in der Nacht); evcc bekommt Ziel und Abfahrt wie bisher.
Bekannte Abweichung: Der Sonnenladeplan der Ansicht *Woche* zeigt seinen Netzanteil je Tag ohne die Frist.

**Was ist beim wöchentlichen Volladen neu?**
Es ist bis zur ersten bekannten Abfahrt nach dem letzten angetippten Tag fällig (Sa, So angetippt: Montag 07:00; ohne Abfahrt 20 Uhr an diesem Tag), behält sein Ziel bis dahin (auch über einen Neustart; eine frühere Abfahrt behält es, eine spätere gibt es auf) und wird wie das Wochenende geplant
(Netz so spät wie möglich; der normale Plan, wenn das nicht ans Ziel kommt). Dieselbe Abfahrt wie das Wochenende: das Volladen geht vor. Ohne bekannte Abfahrt beginnt es erst am Vorabend (18:00) des ersten angetippten Tages, nicht schon am Montag für einen Samstag.

**Was ist der Sonnenbonus?**
Im Mischbetrieb: An einem angetippten Tag vor der Frist schaltet Plugwhen auch in Sonnen-Viertelstunden, die der Plan nicht eingeplant hat, in den Sonnenmodus, wenn eine Ladegewohnheit gelernt ist, heute mindestens 4 kWh nutzbare Sonne kommen, gerade mindestens 1 kW da ist und der Akku unter dem Ziel liegt.
Er zählt nie als Bedarf oder Next-Trip-Energie. Die Karte *Einstellungen* und das Attribut `deadline` zeigen ihn.

## Sonne und mehrere Tage

**Warum zählt die Sonne nur, wenn das Auto sie nutzen kann?**
Der Plan für mehrere Tage überlässt der Sonne nur, was kommt, während das Auto zu Hause (nicht auf einer Fahrt) und an diesem Wochentag zu dieser Stunde üblicherweise angesteckt ist (gelernte Steckzeiten). Bis 14 Tage Steckzeiten aufgezeichnet sind, zählt gar keine Sonne
(`sun_basis: none`; vorher zählte die ganze Zeit zu Hause, auch bei einem Auto, das tagsüber nie angesteckt ist). Sonne, die trotzdem kommt, nutzt der Sonnenmodus der Wallbox weiterhin.

**Folgt auch der Plan bis zur nächsten Abfahrt der Gewohnheit?**
Ja (L1): Die Sonne zählt nur in Stunden, in denen das Auto üblicherweise angesteckt ist; die laufende Steckzeit bleibt voll (auch bei unbekanntem Steckzustand); ein nicht angestecktes Auto bekommt die Sonne ab jetzt gewichtet; ohne gelernte Gewohnheit zählt nur die Sonne von heute.
An einem Tag, an dem das Auto tagsüber weg ist, wird mehr Netz geplant. Eine fehlerhafte Gewohnheit zählt als keine Gewohnheit.

**Was ist beim Auffüllen bei einer Fahrt neu?**
Mit *Für so viele Tage auf einmal laden* über 1 und nur einer Fahrt in diesen Tagen füllt eine Ladung, die ohnehin beginnt (Akku unter dem Bedarf der Fahrt), jetzt bis zur *Grenze für mehrere Tage* auf (vorher erst ab zwei Fahrten). Die Sonne bis zur Abfahrt wird vom Ziel nicht mehr abgezogen (der Plan
lädt sie ohnehin zuerst; vorher zählte sie doppelt und das Auto kam um die Sonne zu kurz an). Die nächste Fahrt bleibt Pflicht, ohne Fahrt kein Auffüllen, das Auffüllen endet kurz vor der Grenze oder beim Abstecken. Keine neue Einstellung.

**Warum lädt Plugwhen die nächsten Tage nicht mehr bis zur nächsten Abfahrt aus dem Netz?**
Mit Solarprognose wird bis zur nächsten Abfahrt nur geladen, was die nächste Fahrt braucht, wenn nötig aus dem Netz. Der Teil für die
Tage danach kommt zuerst von der Sonne; sein Netzanteil kommt erst so spät wie sinnvoll vor der Fahrt, die ihn wirklich braucht (0.11.0,
Fall eines Freitags: vorher kamen bis Samstagmittag etwa 30 kWh aus dem Netz, obwohl 4 kWh nötig waren und das Wochenende sonnig war).
Reicht die Sonne nicht, bleibt dieser Teil zum Teil ungeladen; die nächste Fahrt wird immer geladen.

## Sonnenladen

**Was ist der Unterschied zwischen *Nur Sonne* und *Sonne plus Mindeststrom*?**
Auswahl *Sonnenladen* je Auto, Standard *Nur Sonne*. *Sonne plus Mindeststrom* (*Direkt*, nur mit einer Strom-Einstellung an der Wallbox oder mit evcc) lässt die Wallbox in den Sonnenviertelstunden im Netzmodus mit dem Mindeststrom laden (gut für Autos, die bei jeder Pause abbrechen; unter einer Wolke
nimmt sie Netzstrom). Bei Next Trip und Moduswechsel in den geplanten Sonnenviertelstunden, bei Start/Stopp und Schalter bei Sonne zwischen den Fenstern, solange etwas zu laden ist. Nicht, wo die Prognose gerade unter 1 kW liegt, nicht, wenn du den Modus der Wallbox selbst hältst, nicht an einer Wallbox für zwei Autos.

**Braucht es den Schalter *Ladestrom zur Planung*?**
Nein, die Auswahl ist die Zustimmung. Der Strom geht danach zurück. Plugwhen schaltet nur in den Netzmodus, solange der Mindeststrom wirklich an der Wallbox steht; bei einem anderen Wert unter dem Maximum (von Hand oder vom Wächter) schreibt es nichts und bleibt wie bei *Nur Sonne* im Sonnenmodus.

**Und mit evcc?**
Nur ein Hinweis in *Plan für evcc* (Ladepunkt auf Min+PV oder zurück auf PV stellen). Plugwhen ändert den Ladepunkt nicht.

**Was zeigt die Grafik des Sonnenladeplans?**
Die Ansicht *Woche* zeigt die nächsten 3 bis 7 Tage als Balken: Sonne eingeplant, Sonne ungenutzt, Netz, den Akkustand zur Abfahrt und eine orange Markierung für einen Tag mit viel Sonne, die das Auto nicht erreicht (meist weg, dann nicht angesteckt oder noch keine Steckzeiten). Nur mit Solarprognose, nur Anzeige, keine
Meldung. Attribute `sun_plan`, `sun_plan_chart`, `sun_plan_alt` des *Ladeplans* (nicht im Recorder). Bei *Über evcc* sagt eine Zeile, dass evcc nach seinem eigenen Plan lädt.

## Wallboxen

**Welche Wallbox-Varianten kennt Plugwhen?**
Abfahrtsmodus (Wattpilot), Moduswechsel (Sonnen- und Netzmodus), nur Start/Stopp und (0.11.0) eine generische Wallbox mit Schalter an/aus sowie (experimentell) eine Wallbox mit Dienst-Steuerung.

**Wie findet es den Schalter einer generischen Wallbox?**
Ein Schalter am Gerät der Wallbox mit einem Namen wie *laden*, *charging*, *allow*, *Freigabe* oder *enable* (nie Sperre, Phase, Licht oder LED), nach Abfahrtsmodus, Moduswechsel und Start/Stopp. Oder von Hand wählen: Die optionalen Felder *Wallbox-Schalter* (switch, input_boolean) und *Ladestrom* (number,
input_number, Liste in A) je Auto gewinnen vor dem Gefundenen, auch für eine Wallbox ohne Gerät. *Bereit zum Schalten?* zeigt den Schalter: Prüfe ihn, bevor du *Direkt* wählst. An in Netz-Viertelstunden und im Sicherheitsnetz, sonst aus; zurückgegeben wird nur, was Plugwhen gesetzt hat, eine Handänderung bleibt, ein nicht erreichbarer Schalter bleibt in Ruhe.
Stoppen mit 0 A gibt es nur bei der Wallbox mit Dienst-Steuerung.

**Meine Wallbox hat keine Ladestrom-Entität, nur Aktionen (z. B. KEBA). Geht das? (0.11.0, experimentell)**
Ja, als Wallbox mit Dienst-Steuerung: beim Auto die Aktion für den Strom (z. B. `keba.set_current`, Feld `current`), optional Start und Stopp (`keba.enable`, `keba.disable`) und den Sensor *eingestellter Strom* eintragen, bei einer Box mit Failsafe auch *erneut senden alle* (kürzer als die Failsafe-Zeit, bei KEBA standardmäßig 30 s, also z. B. 15) und den Rückfallstrom. Plugwhen prüft jeden Befehl am Sensor, nicht an der Antwort; nimmt die Box einen nicht an, kommt nach einem zweiten Versuch eine Meldung. Was der Wächter drosselt oder anhält, hebt Plugwhen nie auf. KEBA, nicht geprüft: ob der Sensor *eingestellter Strom* den gesendeten Strom zeigt, ist nicht bestätigt; meldet Plugwhen Befehle als nicht angenommen, obwohl die Box lädt, den Sensor leer lassen (dann nur Start und Stopp). Mit dem Wächter an derselben KEBA in Plugwhen `keba.enable`/`keba.disable` eintragen statt 0 A als Stopp (sonst wechselt die Box zwischen 0 A und dem Wert des Wächters). An keiner echten Wallbox getestet; Details in der Anleitung.

**Warum plant eine Start/Stopp-Wallbox keine Sonne?**
Ohne Sonnenmodus kann sie nicht gezielt mit der Sonne laden; Plugwhen drückt Start nur in Netz-Viertelstunden. In *Direkt* ist der Plan deshalb nur Netz, und der Sonnenladeplan sagt es. Dasselbe gilt für einen Schalter. Wallboxen mit Moduswechsel oder Abfahrtsmodus wie bisher.

**Was ist bei Moduswechsel und Start/Stopp sonst neu?**
Sie haben den Kern des Mischbetriebs ohne Schalter bekommen: 10 Minuten zwischen zwei Wechseln, ein Netzfenster endet an seinem Ende oder wenn seine geplante Energie geladen ist, ein Lauf mehr nach jeder Viertelstundengrenze und ein Sicherheitsnetz: ab dem spätesten Start (die Energie der nächsten Abfahrt bei voller Leistung vor der
echten Abfahrt, weniger 20 Minuten, mit dem Startvorhalt, wenn der Wächter drosseln wird) oder wenn der Plan es nicht schafft, lädt die Wallbox aus dem Netz, bis die Energie geladen oder die Abfahrt erreicht ist. Dafür muss Home Assistant laufen (diese Wallboxen haben keinen Abfahrtsmodus) und der Ladestand bekannt sein (ohne ihn kein Sicherheitsnetz). Nur an einer Wallbox, die ein Auto nutzt.

## evcc

**Was sind die evcc-Hinweise?**
Die Karte *Plan für evcc* warnt (nur gelesen), wenn der Ladepunkt des Autos in evcc auf *Aus* steht oder eine Ladegrenze in evcc oder im Auto unter dem Ziel liegt, und zeigt evccs geplanten Start neben Plugwhens spätestem Netzstart. Geschrieben wird nichts.

**Was tut Plugwhen mit evcc nicht?**
Es schreibt keinen Ladestrom, keine Wahl Sonne plus Mindeststrom, keinen Mischbetrieb, keinen Startvorhalt (evcc plant selbst) und liest keine Sitzungskosten. In einer Pause schreibt es nichts in evcc und gibt seinen Plan und Ladepunkt-Modus zurück; danach schreibt es den Plan wieder. Die Fristen für Wochenende und Volladen kommen als Ziel und Abfahrt
wie bisher bei evcc an.

## Pause, Jetzt laden, Meldungen, Kosten

**Wie pausiere ich Plugwhen für Gäste?**
Auswahl *Pause* (aus, 1, 2, 4, 8, 24 Stunden). Es wird nichts geschaltet, Plugwhen gibt zurück, was es gesetzt hat (auch evcc-Plan und -Modus, wenn eingerichtet), die Sicherheitsprüfung und die Erinnerungen ruhen, Planen und Dashboard laufen weiter, die Betriebsart bleibt. Die Pause endet von selbst (eine Meldung dort, wo sie eingegeben wurde)
und übersteht einen Neustart. Mit dem Wächter und *Pause mit Wächter koppeln* an (Standard) gewinnt die zuletzt gesetzte; die andere Seite folgt lesend über die Attribute `pause_until`, `pause_set_at`, `pause_source`. Reicht eine Pause über den spätesten Ladestart einer Abfahrt, die noch Energie braucht, kommt einmal eine Meldung mit Abfahrt und fehlender Energie.

**Was macht *Jetzt laden*?**
Der Knopf je Auto lädt sofort mit voller Leistung bis zum Ziel (mindestens die Grenze für mehrere Tage, Standard 80 %, oder das höhere Ziel des Plans) oder bis zum Abstecken, danach wieder nach Plan. Nur in *Direkt* und *Über evcc* (evcc-Modus `now`); in *Lernen* und *Aus* nur ein Hinweis; in einer Pause tut er nichts außer einem Hinweis.
Der Wächter begrenzt weiter die Spitze.

**Was passiert, wenn die Wallbox kurz vor der Abfahrt nicht erreichbar ist?**
Ist der Stecker gerade nicht lesbar (Wallbox kurz weg, evcc ohne das Auto), legt die Sicherheitsprüfung keine neue Zusage an: kein Alarm für ein Auto, das unterwegs ist. Eine Zusage aus der Zeit mit angestecktem Auto bleibt und kann weiter auf *Jetzt laden* schalten. Lässt sich die Wallbox dabei nicht lesen, heißt die Meldung „Wallbox nicht erreichbar“. Ohne Stecker-Sensor und ohne evcc wie bisher.

**Wann bekomme ich die Meldung *Ladung fertig*?**
Schalter *Meldung: Ladung fertig* je Auto (standardmäßig aus): eine Meldung je beendeter Ladung über die Meldedienste des Autos, zum Beispiel „Ladung fertig: 18,4 kWh, 62 % Sonne, Auto-Akku 85 %“ (Sonne nur wenn gemessen, Akku nur wenn bekannt). Ohne Meldedienste keine; in einer Pause entfällt sie. Eine Ladung, die durch Abstecken vor ihrem Ziel endet, ist kein *Ladung fertig*: Sie erscheint in den *Letzten Hinweisen* als Warnung (orange), „Laden unterbrochen: Auto abgesteckt, 71 % statt Ziel 90 %“, ohne Nachricht ans Handy und auch bei ausgeschaltetem Schalter (0.11.0). Als unterbrochen gilt sie nur, wenn der Stecker innerhalb einer Minute nach dem Ende des Ladens gezogen wurde und der Akku dann mehr als 1 % unter dem Ziel dieser Ladung lag; Plugwhen beurteilt das mit dem Zustand beim Ende der Ladung, nicht beim Abschluss der Ladung 15 Minuten später. Hat die Wallbox bei angestecktem Auto selbst aufgehört (Ziel erreicht oder die eigene Grenze des Autos darunter) oder sind Akku oder Ziel unbekannt, heißt es *Ladung fertig*.

**Wie werden die Kosten gerechnet?**
Einstellungen in den Verbindungen: *Strompreis je kWh* und *Einspeisevergütung je kWh* (leerer Preis: keine Kostenanzeige). Eine Rechnung für alle Betriebsarten aus dem lokalen Ladeprotokoll: Netz-kWh mal Preis plus Sonnen-kWh mal entgangene Einspeisevergütung; eine Ladung ohne Sonnenmessung zählt als Netz. Balken der letzten 8 Wochen
in *Ladeplan und Wallbox*, Attribut `costs` des Sensors *Sonnenanteil Laden*. evccs Sitzungskosten werden nicht gelesen.

**Was ist die Karte *Neuigkeiten* und was sendet sie?**
Kurze Hinweise des Autors (höchstens 3, nur Text, DE/EN), nur wenn es einen gibt. Schalter *Nachrichten* (standardmäßig an, unabhängig von *Anonyme Daten teilen*):
ein einfacher GET einer festen Datei höchstens alle 12 Stunden, ohne Parameter, ohne Kennung, ohne Werte; der Webserver sieht wie bei jedem Aufruf die IP-Adresse.
Welche Hinweise passen (Produkt, Version, Tage, Wallbox/evcc/Hausakku/PV), entscheidet dein Home Assistant. Fehler heißen: keine Hinweise, sonst nichts. Aus: kein Abruf, sofort weg.

## Mit dem längsten Tag planen

**Was macht der Schalter *Mit dem längsten Tag planen*?**
An (Standard): Ein gelernter Wochentag wird mit seinem hohen Wert geplant, dem längsten üblichen Tag (wie bisher). Aus: mit seinen
üblichen Kilometern, an Tagen, die nur manchmal lang sind, wird also weniger Energie geplant; ein längerer Tag kann dann eine Ladung
zwischendurch brauchen. Er wirkt in jeder Betriebsart auf den Plan (auch auf das Ziel für evcc) und nur, wenn *Kilometer je Wochentag
lernen* an ist. Schalter je Auto, in den Einstellungen des Dashboards.

**Ändert er eine Fahrt aus dem Kalender?**
Nein. Eine Kalenderfahrt mit Kilometern zählt immer mit ihrer Reichweite (Kilometer plus 15 %, mindestens die Reserve), egal ob der
Schalter an oder aus ist.

## Vorklimatisieren vor der Abfahrt (experimentell)

**Welche Autos?** Nur Autos, bei denen Home Assistant eine Start-Aktion anbietet (Taste, Schalter, climate-Entität, Skript oder eine
Aktion `domain.service`). An keinem echten Auto getestet. Liest die Integration des Autos nur Werte, geht es nicht.

**Wann startet es?** Die eingestellten Minuten vor einer Abfahrt aus der Abfahrts-Entität oder dem Kalender (Standard 30), nur mit
Schalter *Vorklimatisieren* an, Auto zu Hause und Stecker steckt, höchstens einmal je Abfahrt, nie danach. Jeder Temperatur oder nur
bei Kälte wählst du im Dashboard (*Vorklimatisieren bei*); eine ältere Einstellung „Aus“ im Auto-Formular gilt weiter, bis du dort wählst. *Nur bei Kälte*: nur wenn
die Außentemperatur (Außensensor oder Wetter, auch die des Wächters) unter der Schwelle liegt (Standard 0 °C); unbekannte Temperatur:
kein Start, das Dashboard zeigt „Temperatur unbekannt“. Plugwhen in Pause: kein Start (das Dashboard zeigt „Pause“). Ist für das Auto
ein Ort gesetzt, zählt ein unbekannter Ort (Tracker nicht verfügbar) als nicht zu Hause. Zwei Abfahrten weniger als 90 Minuten
auseinander zählen als eine, außer das Auto war dazwischen weg (abgesteckt oder nicht zu Hause): dann bekommt die spätere einen eigenen Start.

**Und wenn es scheitert?** Eine Meldung aufs Handy (und in *Letzte Meldungen* und im Logbuch), kein zweiter Versuch für diese Abfahrt.
Antwortet die Cloud des Autos nicht innerhalb von 30 Sekunden, zählt das als Fehler. Ist die Aktion nur kurz nicht verfügbar, wird es
in jedem Lauf bis zur Abfahrt erneut versucht; fehlt sie nach 10 Minuten noch, kommt eine Meldung, höchstens eine je Abfahrt.

**Wann läuft die Stopp-Aktion?** Einmal und nur, solange das Auto seit dem Start nicht weg war: wenn es 15 Minuten nach der Abfahrt
noch am Stecker ist, wenn die Abfahrt deutlich verschoben wurde (in zwei Läufen gesehen; eine kurz fehlende Abfahrt stoppt nicht) oder
wenn der Schalter ausgeschaltet wird; nie später als 30 Minuten nach der Abfahrt. Eine climate-Entität ohne Ein/Aus bekommt
stattdessen ihre Betriebsart gesetzt (heat_cool, auto, heat oder cool; off).

## Zurück auf 0.10.2 oder Plugwhen entfernen

**Was mache ich vor dem Zurückgehen auf 0.10.2 oder dem Entfernen?**
Bei jedem Auto die Betriebsart *Lernen* wählen und einen Lauf (5 Minuten) warten: Das gibt alles zurück, was Plugwhen gestellt hat
(Modus der Wallbox, Start/Stopp, Schalter, Ladestrom; drosselt der Wächter noch, den Ladestrom erst, wenn er loslässt, also an der
Wallbox prüfen). Dann im Marketplace 0.10.2 installieren oder die Integration entfernen. Nach dem Zurückgehen **das Dashboard neu
erstellen**. Warum: 0.10.2 kennt den Ladestrom von *Ladestrom zur Planung* nicht und würde einen gesenkten Wert (z. B. 6 A) an der
Wallbox stehen lassen.

**Gibt das Entfernen den Strom von selbst zurück?**
Einmal, und nur, wo es sicher ist: Die Wallbox zeigt noch Plugwhens eigenen Wert, und der Wächter drosselt sie nicht. Neuladen,
Neustart oder Update schalten dafür nie etwas. Das Zurückgehen auf 0.10.2 ist kein Entfernen: Dort hilft nur der Schritt oben.

## Lernen und Aus

**In Lernen oder Aus wird nichts geschaltet. Sehe ich die neuen Regeln trotzdem?**
Ja beim Plan: Sonne nur wenn nutzbar, Plan folgt der Gewohnheit, Auffüllen bei einer Fahrt, Wochenend- und Volladen-Frist, Sonnenladeplan, Kosten. Nein bei allem, was Schalten braucht (Zeilen des Mischbetriebs, Startvorhalt, Strom, Sicherheitsnetz) und bei der Keine-Sonne-Regel der Start/Stopp-Wallboxen: Sie gehören zu *Direkt*. In *Lernen* zeigen
der Sensor *Würde schalten* und die Karte *Lernmodus*, was Plugwhen entscheiden würde.
