# Plugwhen – Anleitung (Deutsch)

Stand: Version 0.9.0. Plugwhen **plant und zeigt an**. Steuern tut es erst, wenn du es willst: in der Betriebsart „Über evcc“ (Plan in evcc) oder „Direkt“ (Plugwhen schaltet die Wallbox selbst, erst nach bestandenem Lernmodus). Standard ist „Lernen“: Plugwhen schaltet nichts und schreibt nur auf, was es tun würde.

## Wofür?

Plugwhen sorgt dafür, dass das E-Auto **zur Abfahrt bereit** ist, mit möglichst wenig Netzstrom und **ohne Lastspitzen**. Es lernt aus
dem Auto selbst: wie viele Kilometer es je Wochentag fährt, wann es losfährt und wo es geladen wird (zu Hause oder unterwegs). Daraus plant
es das Laden bis zur nächsten Abfahrt.

- **Für wen:** alle mit E-Auto und Home Assistant, mit oder ohne Photovoltaik, mit jeder Wallbox und jedem Auto, das Home Assistant lesen kann.
- **Was es nicht ist:** kein Ersatz für evcc, keine Treiber für Wallboxen oder Autos (es liest nur Entitäten), kein Tarifvergleich, keine
  Planung von Schnellladen unterwegs.

## Was es braucht

| Entität | nötig | wofür |
|---|---|---|
| Kilometerstand (mit Langzeitstatistik) | ja | Fahrten je Wochentag, Abfahrtszeiten |
| Ladestand (%) | ja | was noch fehlt |
| Stecker-Sensor (Auto angesteckt) | empfohlen | Warnung „Bitte anstecken“, Steckzeiten |
| Energiezähler der Wallbox | empfohlen | zu Hause oder unterwegs geladen, Potenzialrechner |
| „Lädt gerade“-Sensor | optional | beim Laden gilt ein Ladestand, der älter als 90 Minuten ist, als unbekannt |
| Abfahrt (Zeit- oder Datum/Zeit-Entität) | optional | ersetzt die gelernte Abfahrt |
| Benachrichtigungsdienste (durch Komma getrennt) | optional | die Warnung, z. B. an zwei Handys |

Je Auto stellst du Akkugröße, Reserve (km), Verbrauch (bis der echte Wert gelernt ist) und die **Wallbox-Leistung** ein (höchste und kleinste,
z. B. 11 oder 22 kW und 1,4 kW für einphasig 6 A). Eine bestimmte Marke wird nirgends vorausgesetzt.

## Einrichten

1. Integration hinzufügen: Einstellungen → Geräte & Dienste → Integration hinzufügen → **Plugwhen**. Ein Assistent führt in zwei
   Schritten durch:
   1. **Was ist da?** Plugwhen zeigt, was es gefunden hat: den Viertelstunden-Wächter (wird gleich verbunden) und evcc (Adresse vom
      Wächter oder auf diesem Rechner gefunden). Nur wenn evcc woanders läuft und nicht gefunden wurde, trag die Adresse ein.
   2. **Deine Autos:** **Auto hinzufügen**. Das Formular ist aus dem Wächter und evcc vorbefüllt, soweit es geht; nötig sind je Auto
      Kilometerstand und Ladestand. Mehrere Autos nacheinander, dann **Einrichtung abschließen**.
2. Weitere Autos später auf der Integrationsseite: **Fahrzeug hinzufügen**.
3. Optional über das Zahnrad: den **Viertelstunden-Wächter** wählen (wird vorgeschlagen, wenn er installiert ist), Solarprognose an/aus und Abzug,
   Verfügbarkeits-Sensor, Energiezähler Netzbezug und Leistungspreise für den Potenzialrechner.
4. Dashboard erstellen (siehe unten).

## Wie geplant wird

1. **Bedarf:** die Fahrt des Tages (der gelernte hohe Wert des Wochentags, mit *Kilometer je Wochentag lernen*) **plus die Reserve**: Die
   Reserve bleibt nach der Fahrt übrig (Standard ab 0.10). Wer es wie früher will, wählt beim Auto *Mindestreichweite bei der Abfahrt*: dann
   ist die Reserve die Untergrenze, in der die Fahrt schon enthalten ist. Daraus folgen Ziel-Ladestand und Energie (mit Ladeverlusten).
   **Mit dem längsten Tag planen (ab 0.11.0, Schalter je Auto, standardmäßig an):** An, ein gelernter Wochentag zählt mit seinem hohen
   Wert (dem längsten üblichen Tag, wie bisher); aus, mit seinen üblichen Kilometern, an Tagen, die nur manchmal lang sind, wird also
   weniger geladen (ein längerer Tag kann dann eine Ladung zwischendurch brauchen). Er wirkt in jeder Betriebsart auf den Plan (auch auf
   das Ziel für evcc) und nur, wenn *Kilometer je Wochentag lernen* an ist. Eine Fahrt aus dem Kalender mit Kilometern zählt immer mit
   ihrer Reichweite (Kilometer plus 15 %, mindestens die Reserve); daran ändert der Schalter nichts.
   **Vorklimatisieren vor der Abfahrt (ab 0.11.0, experimentell, Schalter je Auto, standardmäßig aus):** an keinem echten Auto
   getestet; nur für Autos, bei denen Home Assistant eine Start-Aktion anbietet. In den Einstellungen des Autos die Start-Aktion wählen
   (eine Taste wird gedrückt, ein Schalter, climate oder input_boolean eingeschaltet, ein Skript ausgeführt, oder eine Aktion
   `domain.service` mit Ziel-Entität), wahlweise eine Stopp-Aktion, die Minuten vor der Abfahrt (Standard 30) und *wann*: immer
   (Standard) oder nur bei Kälte (Außentemperatur unter der Schwelle, Standard 0 °C; ohne bekannte Temperatur wird nicht gestartet).
   Der Schalter *Vorklimatisieren* schaltet es jederzeit ein und aus, die Auswahl *Vorklimatisieren bei* (jeder Temperatur /
   nur bei Kälte, Startwert aus den Einstellungen, danach deine Wahl) steht direkt darunter, die Zahl *Vorklimatisieren Schwelle* (nur
   bei *nur bei Kälte* sichtbar) ändert die Schwelle. Gestartet
   wird nur vor einer Abfahrt aus der Abfahrts-Entität oder dem Kalender (eine gelernte nur mit eigener Option), wenn das Auto zu Hause
   ist und der Stecker steckt, höchstens einmal je Abfahrt und nie danach; ein Fehler (auch keine Antwort binnen 30 s) wird einmal gemeldet,
   ohne zweiten Versuch; eine kurz nicht verfügbare Aktion wird bis zur Abfahrt erneut versucht. Die Stopp-Aktion läuft höchstens bis
   30 Minuten nach der Abfahrt und nie, nachdem das Auto weg war. Das
   Heizen am Stecker ist normale Last; der Wächter darf die Wallbox trotzdem drosseln.
   **Für mehrere Tage auf einmal (ab 0.10):** Geladen wird erst, wenn der Akku unter dem Bedarf der nächsten Fahrt liegt, dann aber gleich
   für die Fahrten der nächsten Tage (Einstellung *Für so viele Tage auf einmal laden*, Standard 3; 1 = jeder Tag für sich), höchstens bis
   zur *Obergrenze im Alltag* (Standard 80 %; eine lange Fahrt oder das wöchentliche Volladen gehen darüber). Das gibt weniger und größere
   Ladungen, und niemand muss täglich anstecken: Warnung, Zusage und Sicherheitsprüfung gelten nur der nächsten Fahrt. **Mit Solaranlage
   kommt zuerst die Sonne:** Was die Prognose für die Zeit verspricht, in der das Auto zwischen den nächsten Fahrten zu Hause steht **und
   üblicherweise angesteckt ist** (gelernt aus den mitgeschriebenen Steckzeiten, nach etwa zwei Wochen), bleibt der Sonne überlassen; nur
   der Rest kommt aus dem Netz. Gerechnet wird nur mit dem, was planbar ist. Die nächste Fahrt wird immer rechtzeitig geladen. Sonnenstrom,
   der kommt, während das Auto angesteckt ist, wird immer genutzt, mit oder ohne Plan: Der Sonnenmodus der Wallbox bleibt zuständig,
   Plugwhen begrenzt ihn nie. Passt die Ladung für mehrere Tage nicht mehr vor die Abfahrt, wird sie auf das gekürzt, was passt; die
   nächste Fahrt geht immer vor.
   **Sonne zählt nur, wenn das Auto sie nutzen kann (0.11.0):** nur solange das Auto zu Hause steht (nicht auf einer Fahrt) und zu
   diesem Wochentag und dieser Stunde üblicherweise angesteckt ist. Bis etwa zwei Wochen Steckzeiten mitgeschrieben sind (14 Tage),
   zählt gar keine Sonne: Geplant wird, als gäbe es keine (Attribut `sun_basis` der Vorschau: `none`; mit gelernter Gewohnheit
   `plug_times`). Sonne, die trotzdem kommt, nutzt der Sonnenmodus der Wallbox weiterhin.
   **Der Plan bis zur nächsten Abfahrt folgt derselben Gewohnheit (0.11.0):** Der Ladeplan (Fenster, spätester Start, Netzanteil) zählt
   die Prognose-Sonne nur in Stunden, in denen das Auto üblicherweise angesteckt ist. Die laufende Steckzeit bleibt voll (das Auto steht
   jetzt da), auch wenn der Steckzustand nicht bekannt ist; ist das Auto nicht angesteckt, zählt die Sonne ab jetzt nur so oft, wie das
   Auto an diesem Wochentag und dieser Stunde üblicherweise angesteckt ist. Ohne gelernte Gewohnheit zählt nur die Sonne von heute. An
   einem Tag, an dem das Auto tagsüber weg ist, nimmt der Plan so mehr aus dem Netz; Sonne, die trotzdem kommt, nutzt der Sonnenmodus der
   Wallbox weiterhin. Ein Fehler bei der Gewohnheit stoppt den Plan nie (dann wie ohne Gewohnheit). Eine Wallbox nur mit Start/Stopp plant
   wie bisher nur Netz.
   **Nur eine Fahrt vor dem Auto (0.11.0):** Steht *Für so viele Tage auf einmal laden* über 1 und liegt in diesen Tagen nur eine Fahrt,
   füllt eine Ladung, die ohnehin beginnt (Akku unter dem Bedarf dieser Fahrt), jetzt bis zur *Grenze für mehrere Tage* auf. Die Sonne
   bis zu dieser Abfahrt zieht Plugwhen davon nicht mehr ab: Der Plan zu dieser Abfahrt lädt sie ohnehin zuerst (vorher zählte sie
   doppelt, und das Auto kam um die Sonne zu kurz an). Die nächste Fahrt bleibt Pflicht; ohne Fahrt wird nichts
   aufgefüllt; das Auffüllen endet kurz vor der Grenze oder beim Abstecken, wie bei mehreren Fahrten. Keine neue Einstellung.
   **Komfort zuerst mit Sonne (0.11.0):** Nur was die nächste Fahrt braucht (Pflicht), hat die Frist der nächsten Abfahrt und darf
   aus dem Netz kommen. Der Teil darüber (Komfort, für die Tage danach) gehört zu der Fahrt, die ihn wirklich braucht: Sein
   Netzanteil kommt so spät wie sinnvoll vor dieser Fahrt (zurückgerechnet in der Zeit, in der das Auto zu Hause ist, mit der
   bevorzugten Leistung, plus 1 Stunde), davor wird für ihn nur Sonne eingeplant. Mit nur einer Fahrt in diesen Tagen braucht ihn keine
   Fahrt: nur Sonne. Reicht die Sonne nicht, bleibt der Komfort zum Teil ungeladen, nie unter der Pflicht. Die Next-Trip-Energie der
   Wallbox und evcc bekommen die Pflicht (plus einen Komfort-Netzanteil, sobald er fällig ist). Ohne Solarprognose oder an einer
   Start/Stopp-Wallbox ändert sich nichts. Attribute in `ahead`: `deadline`, `grid_from`, `sun_first`, `wish_soc`.
   **Sonnenladeplan (0.11.0):** Die Ansicht *Woche* zeigt eine Grafik für die nächsten 3 bis 7 Tage (so viele wie *Tage auf einmal*,
   mindestens 3): je Tag die nutzbare Sonne (eingeplant und ungenutzt), den Rest aus dem Netz und den Akkustand zur Abfahrt; ein
   oranges „!“ markiert einen Tag mit viel Sonne, die das Auto nicht erreicht, darunter der Grund (Auto meist weg, zu Hause aber dann
   meist nicht angesteckt, noch keine Ansteckzeiten gelernt, oder eine Wallbox nur mit Start/Stopp ohne Sonnenmodus: dann plant Plugwhen
   dort nur Netz). Mit der Betriebsart „Über evcc“ sagt eine Zeile, dass evcc nach seinem eigenen Plan lädt und die Balken Plugwhens
   Erwartung zeigen. Nur Anzeige, keine Meldung, keine Tabelle; ohne Solarprognose gibt
   es keine Karte. Der Ladeplan-Sensor trägt ihn als `sun_plan`, `sun_plan_chart` und `sun_plan_alt` (nicht im Recorder). Dashboard
   neu erstellen.
2. **Zuerst die Sonne:** Solange das Auto zu Hause steht, wird zuerst der erwartete Sonnenüberschuss genutzt. Er kommt aus der **Solarprognose des
   Energie-Dashboards** (jede dort eingerichtete: Forecast.Solar, Solcast, Open-Meteo …) minus einem Abzug für Haus und Hausakku (Standard 0,5 kW).
   Die Last-Prognose des Wächters wird dafür bewusst nicht abgezogen: Sie ist Netzbezug, tagsüber steckt die Sonne schon darin.
   Ein *Verfügbarkeits*-Sensor (z. B. Energiegemeinschaft oder Tarifsignal) kann dazukommen; je Viertelstunde zählt der größere Wert.
3. **Der Rest wird verteilt:** Was die Sonne nicht schafft, wird über die Standzeit mit dem **niedrigsten gleichmäßigen Netzbezug** verteilt: Haus und
   Auto werden auf einen gemeinsamen Pegel aufgefüllt, ruhige Viertelstunden bekommen mehr, belebte weniger oder nichts, nie über dem Spitzenziel.
   Viertelstunden unter dem Wallbox-Minimum fallen weg. Ohne Photovoltaik bleibt nur dieser Schritt.
4. **Ehrlich:** Reicht die Zeit bis zur Abfahrt nicht, sagt der Plan, wie viel fehlt.

Warum verteilen: Eine Wallbox mit „fertig bis“ und vollem Strom lädt spät und kräftig (z. B. 10 kW von 4 bis 6 Uhr) und bestimmt damit die
Monatsspitze. Über die Nacht verteilt braucht dieselbe Energie 2–3 kW.

**Einmal pro Woche voll laden (ab 0.9.2).** Viele Hersteller empfehlen, den Akku ab und zu ganz voll zu laden (z. B. damit die Anzeige des
Ladestands stimmt). Je Auto gibt es dafür den Schalter *Einmal pro Woche voll laden* (Standard aus), die Tage als Leiste
*Mo Di Mi Do Fr Sa So* zum Antippen (ein Schalter je Wochentag, Standard Samstag und Sonntag; kein Tag angetippt heißt kein Volladen) und das *Ziel beim wöchentlichen Volladen* (Standard 100 %). Mit Solarprognose nimmt Plugwhen
von den erlaubten Tagen, die in dieser Woche noch kommen, den mit der meisten Sonne, ohne Photovoltaik den ersten. Für einen Plan, der
diesen Tag enthält, gilt das höhere Ziel: zuerst mit Sonne, der Rest aus dem Netz, damit das Auto sicher voll wird. Wie immer verteilt
der Plan den Netzanteil in die ruhigen Stunden vor der Abfahrt, so steht der Akku nicht lange voll. Ohne Abfahrt an dem Tag ist das Auto
bis 20 Uhr voll. Einmal je Woche (Montag bis Sonntag): ist das Ziel erreicht, gilt bis zur nächsten Woche wieder das normale Ziel.
Ändern sich nach einer Vollladung die Tage, öffnet das die Woche erneut, wenn ein Tag dazu angehakt oder der Tag der Vollladung
abgewählt wird (ab 0.10.2); eine schon vor dem Update auf 0.10.2 als erledigt gespeicherte Woche zählt weiter als erledigt, den
Schalter aus- und wieder einschalten öffnet sie. Die Karte *Einstellungen* zeigt, für welchen Tag das Volladen geplant ist.

**Wochenende: Netz so spät wie möglich (ab 0.11.0).** Mit Solarprognose gilt für den Plan zur ersten Abfahrt nach Sonntag 24 Uhr
(meist Montag früh, nach einem Feiertag der Tag, an dem sie wirklich liegt) eine Frist: Plugwhen rechnet den Plan erst wie immer und
dann noch einmal so, dass der Netzanteil frühestens *Abfahrt − Netzenergie / bevorzugte Leistung − 1 Stunde* beginnt (die kleinere von
bevorzugter Leistung des Autos und Planungsleistung, 4 kW im Standard). Davor nimmt der Plan nur Sonne. Ein sonniges Wochenende füllt
das Auto so ohne Netz, ein trübes holt das Netz erst in der Nacht zum Montag (Beispiel: 13,3 kWh, Abfahrt 07:00 → Netz ab 02:40). Eine
Fahrt am Wochenende geht vor: der Plan zu ihr ist der normale, danach gilt die Frist wieder. Kommt der späte Plan nicht ans Ziel, bleibt
der normale; ohne Prognose, ohne bekannte Abfahrt in 7 Tagen oder nach der Abfahrt am Montag ist alles wie bisher. Es gibt keine neue
Einstellung; die Frist ist reine Planung und wird in der Betriebsart *Direkt* ausgeführt (mit dem Mischbetrieb: Samstag Eco, Sonntag
Eco und die Grundstellung Next Trip, Netz in Default erst in der Nacht). evcc bekommt Ziel und Abfahrt wie bisher. Das Attribut
`deadline` am Ladeplan zeigt Frist und spätesten Netzbeginn (`grid_from`): die Frist weniger Netzenergie plus 30 % der eingeplanten
Sonne (sie kann ausbleiben) bei der bevorzugten Leistung, weniger eine Stunde. Eine Abfahrt aus einer Entität gewinnt auch hier: Eine
gelernte Abfahrt davor zählt nicht. Ohne bekannte Abfahrt beginnt das Volladen am Vorabend (18:00) des ersten angetippten Tages.
Bekannte Abweichung: der Sonnenladeplan der Ansicht *Woche*
rechnet seinen Netzanteil je Tag weiter ohne die Frist und kann am Samstag „Netz“ zeigen, obwohl der Plan es auf die Nacht zum Montag
gelegt hat.

**Volladen mit Frist und Sonnenbonus (ab 0.11.0).** Das wöchentliche Volladen hat jetzt eine Frist: die erste bekannte Abfahrt nach
dem letzten angetippten Tag (Beispiel Sa und So angetippt: Montag 07:00), ohne Abfahrt 20 Uhr an diesem Tag. Bis dahin gilt das Ziel
beim Volladen, auch über einen Neustart; eine frühere Abfahrt (etwa Sonntag) behält es, erst eine spätere gibt es auf. Der Plan zur
Frist wird wie beim Wochenende zweimal gerechnet: der Netzanteil frühestens *Frist − Netzenergie / bevorzugte Leistung − 1 Stunde*,
davor nur Sonne; kommt der späte Plan nicht ans Ziel, bleibt der normale. Fallen Wochenende und Volladen auf dieselbe Abfahrt, zählt
das Volladen. Im Mischbetrieb gibt es dazu den Sonnenbonus: an einem angetippten Tag vor der Frist schaltet Plugwhen auch in nicht
eingeplanten Sonnen-Viertelstunden auf den Sonnenmodus (z. B. Eco), wenn eine Ladegewohnheit gelernt ist, heute mindestens 4 kWh
nutzbare Sonne kommen, gerade mindestens 1 kW Sonne da ist und der Akku noch unter dem Ziel liegt. Der Bonus zählt nie zum Bedarf und
nie zur Next-Trip-Energie, er nimmt nur, was die Sonne ohnehin bringt. Keine neue Einstellung. Die Karte *Einstellungen* zeigt
„Volladen bis Montag 07:00: zuerst mit der Sonne der angekreuzten Tage, das Netz so spät wie möglich.“, das Attribut `deadline` am
Schalter *Einmal pro Woche voll laden* und am Ladeplan (Art `weekly_full`) zeigt die Frist, der Fehlerbericht „bis Mo (Sa, So)“. Die
bekannte Abweichung des Sonnenladeplans (oben) gilt hier genauso.

**Sonnenladen: nur Sonne oder Sonne plus Mindeststrom (ab 0.11.0).** Die Auswahl *Sonnenladen* je Auto hat *Nur Sonne* (Standard,
wie bisher) und *Sonne plus Mindeststrom*. Die zweite gibt es nur mit einer Stromeinstellung an der Wallbox (oder mit evcc). In der
Betriebsart *Direkt* lädt die Wallbox dann im Netzmodus mit ihrem Mindeststrom, wo sie sonst nur mit der Sonne laden würde (gut für
Autos, die bei jeder Pause die Ladung abbrechen; unter einer Wolke nimmt sie Netzstrom): an einer Wallbox mit Abfahrtsmodus oder
Moduswechsel in den geplanten Sonnenviertelstunden (Default statt Eco), bei *nur Start/Stopp* und einem Schalter (ohne eigenen
Sonnenmodus) bei Sonne zwischen den Fenstern, solange etwas zu laden ist. Nicht, wo die Prognose gerade unter 1 kW liegt, nicht,
wenn du den Modus der Wallbox selbst hältst, nicht an einer Wallbox für zwei Autos. Den Schalter *Ladestrom zur Planung* brauchst du
dafür nicht (die Auswahl ist die Zustimmung, Plugwhen stellt den Strom dann auch bei ausgeschaltetem Schalter); der Strom geht danach
zurück. In den Netzmodus (oder Start, Ein) schaltet Plugwhen dabei nur, wenn der Mindeststrom wirklich an der Wallbox steht; steht dort
ein anderer Wert unter dem Maximum (von Hand oder vom Wächter), schreibt Plugwhen nichts und bleibt wie bei *Nur Sonne* im
Sonnenmodus, sonst würde die Wallbox mit diesem Strom aus dem Netz laden. Bei evcc gibt Plugwhen nur einen Hinweis in *Plan für evcc* (Ladepunkt auf Min+PV stellen
oder zurück auf PV); den Ladepunkt ändert es nie.

**Kosten in € (ab 0.11.0).** In den Verbindungen (*Konfigurieren*) kannst du *Strompreis je kWh* und *Einspeisevergütung je kWh*
eintragen. Mit einem Strompreis zeigt der Abschnitt *Ladeplan und Wallbox* unter *Sonnenanteil beim Laden* die Kosten der letzten 8 Wochen als Balken (Netz blau,
Sonne gelb) und darunter die letzte Ladung; der Sensor *Sonnenanteil Laden* hat sie als Attribut `costs` (je Ladung und je Woche). Die
Rechnung ist für alle Betriebsarten gleich, aus dem lokalen Ladeprotokoll: Netz-kWh mal Strompreis plus Sonnen-kWh mal
Einspeisevergütung (die Sonne im Auto wurde nicht verkauft). Eine Ladung ohne Sonnenmessung zählt ganz als Netz. Strompreis leer:
keine Kosten; Einspeisevergütung leer: Sonne kostet nichts. evccs eigene Sitzungskosten liest Plugwhen nicht.

**Ladekurve ab 80 % (ab 0.11.0, nur mitgeschrieben).** Plugwhen schreibt je Auto mit, mit welcher mittleren Leistung es in den
Ladestand-Bändern 80–85, 85–90, 90–95 und 95–100 % wirklich lädt: Energie, Zeit, Minuten je Prozent, Anzahl der Stücke und
Ladungen, Phasen. Ein Stück ist die Zeit zwischen zwei Änderungen des Ladestands. Es zählt nicht, wenn die Leistung künstlich
niedrig war (der Wächter hat gedrosselt, Plugwhens eigener Ladestrom, ein Strom unter dem Maximum von Hand, Sonnen- oder
Mischbetrieb, evcc PV) oder die Daten unklar sind (Ladestand alt, gesprungen oder über eine Bandgrenze, Lücke, Pause,
Phasenwechsel, Neustart, geteilte Wallbox); solche Stücke werden mit Grund gezählt (`skipped`, `skipped_why`). Zu sehen ist das
im Attribut `charge_curve` des Sensors *Sonnenanteil Laden*, gleitend über die letzten 20 Ladungen. Die Planung nutzt die Werte
noch nicht, und nichts davon wird gesendet.

**Ladestrom zur geplanten Leistung (ab 0.11.0).** Mit dem Schalter *Ladestrom zur Planung* (je Auto, standardmäßig aus) stellt
Plugwhen den Strom der Wallbox auf die Leistung, die es für die Viertelstunde geplant hat, in der Betriebsart *Direkt* und nur,
solange es die Wallbox selbst aus dem Netz laden lässt: bei *Moduswechsel* in den Netz-Viertelstunden, bei *nur Start/Stopp* zwischen
Start und Stopp, an einer Wallbox mit Abfahrtsmodus (Wattpilot) nur in den Netz-Viertelstunden des Mischbetriebs (Default) - nie in
Eco und nie in Next Trip, wo die Wallbox ihren Start mit dem vollen Strom rechnet. Der Strom ist geplante kW · 1000 / (230 V ·
Phasen), abgerundet, mindestens 6 A (das Minimum der Wallbox), und bis 0,5 kW unter der vollen Leistung einfach das Maximum; Beispiel
dreiphasig: 7,4 kW ergibt 10 A (6,9 kW). Die Phasen kommen vom Phasen-Sensor der Wallbox, sonst aus der Ladeleistung des Autos und dem
Maximum der Wallbox. Eine Auswahlliste („6 A“, „8 A“ …) bekommt ihren nächst kleineren Eintrag. Am Fensterbeginn stellt Plugwhen
zuerst den Strom, dann Modus oder Start; am Ende zuerst Modus oder Stopp, dann den Strom zurück. Der Wächter hat das letzte Wort:
Plugwhen beginnt nicht, wenn der Strom schon unter dem Maximum liegt (der Wächter hält ihn), hebt nie an, was ein anderer gesenkt hat,
und lässt nach einer Änderung von außen bis zum Fensterende die Finger davon. Zurückgegeben wird nur der eigene Wert (am Ende, bei
Pause, *Lernen*, *Aus*, *Über evcc*, Abstecken und *Jetzt laden*, das zuerst den vollen Strom zurückgibt). Steht der Strom dann noch
tiefer, weil der Wächter gerade drosselt, wartet Plugwhen (bis zu 6 Stunden): Der Wächter gibt auf Plugwhens Wert zurück, den er sich
als Original gemerkt hat, und steht dieser Wert einen Lauf lang (5 Minuten), stellt Plugwhen sein eigenes Original wieder her. Hebt
jemand den Strom in der Zeit an, bleibt dessen Wert. Steht ein Strom deutlich unter dem Maximum, der nicht Plugwhens Wert ist, rechnen
spätester Start und Sicherheitsprüfung mit der Leistung dieses Stroms statt mit der vollen Ladeleistung: von Hand oder in der App der
Wallbox gesetzt sofort, vom Wächter gehalten erst nach einer Stunde (eine kurze Drosselung steckt im Startvorhalt). „Bereit zum Schalten?“ zeigt, was Plugwhen gefunden hat und ob
es ihn stellt; findet es mehrere Strom-Einstellungen und ist kein Wächter gekoppelt, stellt es keine. Das Attribut `current` am
Ladeplan zeigt Entität, geschriebenen Wert, Original und Fensterende. An einer echten Wallbox noch nicht geprüft: ob sie bei kleinen
Strömen von selbst auf eine Phase umschaltet (dann ist die Leistung kleiner als geplant; der nächste Lauf plant den Rest neu) und wie
sich der Wächter verhält, wenn Plugwhen vor seinem ersten Eingriff senkt.

**Sicherheitsprüfung vor jeder Abfahrt (ab 0.9.2).** Ab drei Stunden vor jeder Abfahrt prüft Plugwhen jeden Tag, ob das Auto das
zugesagte Ziel noch erreicht. Ist das geplante Ziel gesunken, lädt die Wallbox nicht, obwohl sie laut Plan laden sollte, oder wird die
Zeit knapp, schaltet Plugwhen in den Betriebsarten *direkt* und *evcc* auf „Jetzt laden“ und schickt eine Nachricht mit dem Grund an
die Benachrichtigungsdienste des Autos; dieselbe Meldung steht unter *Benachrichtigungen* in Home Assistant. Gemeldet wird nur, wenn
Plugwhen wirklich eingreift, je Abfahrt und Grund einmal. „Jetzt laden“ endet beim Ziel, bei der Abfahrt oder beim Abstecken. In den Betriebsarten *aus*
und *lernen* fasst Plugwhen die Wallbox nicht an; dort meldet wie bisher die Warnung, wenn das Auto nicht bereit sein wird.

## Steckzeiten

Home Assistant hebt den Verlauf eines Stecker-Sensors nur wenige Tage auf, Binärsensoren haben keine Langzeitstatistik. Plugwhen schreibt An- und
Abstecken deshalb selbst mit (etwa ein Jahr; beim ersten Start übernimmt es, was der Recorder noch hat). Der Sensor *Bereit zur Abfahrt* zeigt im
Attribut `plugging`: wie oft und wie viele Nächte in vier Wochen angesteckt, typische Ansteck- und Abziehzeit.

**Niemand muss täglich anstecken.** Steck an wie gewohnt; „Bitte anstecken“ kommt nur, wenn die Reserve bis zur nächsten Abfahrt nicht reicht.

## Die Warnung

*Bereit zur Abfahrt* ist `ready` oder sagt, was zu tun ist: `plug_in` (anstecken), `low` (Steckerzustand unbekannt, zu wenig), `too_late` (auch mit
voller Leistung reicht die Zeit nicht), `not_reachable` (Ziel mit dem Akku nicht erreichbar), `unknown` (kein frischer Ladestand). Ab einer
gewählten Abendstunde (bei einer Abfahrt in den nächsten 12 Stunden auch früher), einmal je Abfahrt und Art, an alle eingetragenen
Dienste. Ist das Auto sicher nicht angesteckt und kam die Warnung schon am Tag, kommt ab der Abendstunde einmal eine Erinnerung.
Bei „nicht erreichbar“ und „zu spät“ bittet sie dann trotzdem ums Anstecken (Plugwhen lädt so viel wie möglich). Texte auf Deutsch und Englisch.

**Auto unterwegs oder nicht zu Hause (seit 0.10.3).** Plugwhen kennt den Standort des Autos nicht. Hast du im Feld „Standort oder Handy
zuhause“ den `device_tracker` des Autos (oder dein Handy, eine Person) gewählt, gilt dieser. Ohne dieses Feld schließt Plugwhen aus dem
Stecker und dem Kilometerstand: Ist das Auto abgesteckt und der Kilometerstand mindestens 1 km höher als beim letzten Anstecken, ist es
gefahren und gilt **bis zum nächsten Anstecken** als nicht zu Hause (ändert sich der Kilometerstand noch, als unterwegs). Dann steht in
der Karte „Was heute zu tun ist“ „Auto ist unterwegs“ bzw. „Auto ist nicht zu Hause“ statt einer Aufforderung zum Anstecken, darunter,
wann du nach dem Heimkommen anstecken solltest. Die Erinnerungen warten nur, wenn ein Standort-Signal es sagt: Meldet das Feld
„Standort oder Handy zuhause“ „nicht zu Hause“, warten „Bitte anstecken“ und die Abend-Erinnerung bis zum Heimkommen. Beruht
„unterwegs“ nur auf dem Kilometerstand, kommen sie wie bisher (das Auto kann ja abgesteckt zu Hause stehen). „Zu spät“ und „nicht
erreichbar“ kommen immer. Ohne Stecker-Sensor (und ohne evcc) oder ohne Kilometerstand bleibt alles wie bisher. Ein Neustart während
der Fahrt behält den Zustand. **Die Ladeplanung und das Schalten von Wallbox und Next Trip ändern sich dadurch nicht.** Der Sensor
*Ladeplan* zeigt es im Attribut `car_location` (`home`, `away`, `driving` oder leer, mit der Quelle `plug`, `presence` oder `odometer`).

## Potenzialrechner

Sensor *Potenzial durch verteiltes Laden* und Dienst `plugwhen.calculate_potential` (nur Administratoren). Er spielt deinen eigenen Verlauf nach
(90 Tage Netzbezugszähler, Wallbox-Zähler, Kilometerstand) und vergleicht vier Ladeweisen: höchste Viertelstunde je Monat, Leistungspreis und wie
oft das Auto nicht fertig gewesen wäre.

| Ladeweise | Bedeutung |
|---|---|
| wie bisher | was wirklich passiert ist |
| nur Spitzenwächter | wie bisher, aber jede Viertelstunde unter der Grenze des Wächters gehalten (nur wenn der Wächter gewählt ist) |
| Wallbox fertig-bis, kleiner Strom | die eigene Fertig-bis-Funktion der Wallbox mit 4,1 kW |
| verteilt (Plugwhen) | die Energie gleichmäßig über das Standzeit-Fenster |

Das Standzeit-Fenster ist das echte, sobald Steckzeiten mitgeschrieben sind, sonst die Annahme „angesteckt ab Ankunft“.
Urteil: *lohnt sich*, *Einstellung reicht* (die eigene Funktion der Wallbox schafft fast dasselbe, ohne die Abfahrt zu verpassen), *gering*
(weniger als 1 kW Unterschied), *zu wenig Daten* (unter 14 Tagen oder 5 Ladungen) oder *Daten fehlen*.

**So werden die Preise gerechnet:**

- Monatskosten = (Spitze bis zur Schwelle × Preis bis zur Schwelle + Rest darüber × Preis darüber) / 12; im Jahr = Durchschnitt der Monate × 12.
- Spitze eines Monats = höchste Stunde des Hauses + 0,7 kW (so weit liegt eine Viertelstunde über dem Stundenmittel) + das Auto in der jeweiligen Ladeweise.
- **Woher die Preise kommen:** aus den Plugwhen-Einstellungen (Leistungspreis je kW und Jahr bis zur Schwelle, darüber, Schwelle; 0 = ein Preis) oder,
  wenn dort nichts steht, vom gewählten Spitzenwächter.
- **Ohne Wächter** trägst du die Preise und den Netzbezugszähler in Plugwhen ein; die Zeile „nur Spitzenwächter“ fehlt dann.
- **Ganz ohne Preise** zeigt er nur kW; das Urteil funktioniert trotzdem, weil es an den kW hängt.
- „Höchste Spitze“ ist der schlechteste Monat, die Kosten sind der Durchschnitt der Monate – deshalb passen die zwei Spalten nicht 1:1 zusammen.
- Eine Schätzung aus Stundenwerten, keine Rechnung.

## Bereit zum Schalten?

Ganz oben in der Übersicht steht je Auto eine Checkliste, wann Plugwhen die Wallbox **selbst** schalten darf (Betriebsart „Direkt“):
Fahrten an jedem genutzten Wochentag gelernt (mindestens 3 Beispiele), **7 Tage mit Vergleich** im Lernmodus (Tage, an denen
geladen oder pausiert würde), **mindestens 80 % gleich entschieden** wie die Wirklichkeit und, mit Solaranlage, **5 Tage geprüfte
Sonnenprognose**. Dazu ein ungefähres Datum. Ist alles erfüllt, kommt einmal eine Nachricht. Bis dahin plant und warnt Plugwhen, und in
der Betriebsart „Über evcc“ lädt evcc nach dem Plan.

**Wallbox mit eigenem Abfahrtsmodus** (Wattpilot *Next Trip*, angezeigt als „Abfahrtsmodus der Wallbox“; seit 0.10.2): Die Wallbox
entscheidet selbst, wann sie lädt. Ein Vergleich von Plugwhens Entscheidung mit ihrem Laden würde die Wallbox messen, nicht den Plan.
Statt „Tage mit Vergleich“ und „Gleich entschieden“ stehen deshalb in der Checkliste **Abfahrten gemessen** (mindestens 7 in den
letzten 30 Tagen) und **Ziel zur Abfahrt erreicht**: Mindestens 80 % dieser Abfahrten fuhren mit dem geplanten Ziel minus
3 Prozentpunkte oder mehr los. Solange es weniger als 7 sind, zeigt die Karte „6 von 7 Abfahrten“, danach den Anteil („83 % · ab 80 %“).
Als Abfahrt zählt das erste Abstecken nach 03:00 eines Tages, mit dem dann gelesenen Ladestand und dem Ziel, auf das der Plan dafür lud.
Eine Abfahrt ohne geplantes Laden (das Auto war voll genug) oder ohne Ladestand zählt nicht; geschätzt wird nichts. Die Werte stehen nur im
lokalen Protokoll (nie gesendet); Abfahrten vor 0.10.2 werden nicht nachgebaut, die Zählung beginnt mit dem Update. Das voraussichtliche
Datum rechnet mit einer Abfahrt je Wochentag, an dem du fährst.

**Was diese Prüfung im Lernmodus misst (seit 0.10.3 hier beschrieben):** Im Lernmodus schreibt Plugwhen **nichts** in den Wattpilot – weder
Abfahrtszeit noch Energie noch Modus. Die Wallbox lädt also nach **deinen eigenen** Next-Trip-Einstellungen (oder ihrem Eco-/Standardmodus),
nicht nach Plugwhens Plan. „Ziel zur Abfahrt erreicht“ vergleicht deshalb, was deine Einstellungen tatsächlich ins Auto gebracht haben, mit
dem Ziel, das Plugwhen für diese Abfahrt geplant hätte. Lädst du selbst voll oder „vorausschauend“ auf mehr, zählt das gegen dieses Planziel:
höher geladen ist erreicht, weniger geladen (z. B. weil deine Next-Trip-Energie kleiner war als Plugwhens Bedarf) ist nicht erreicht. Grün
heißt also: Mit deinen bisherigen Einstellungen war das Auto oft genug so voll, wie Plugwhen es geplant hätte – nicht, dass Plugwhen den
Wattpilot schon richtig gesteuert hat. Zwei Sonderfälle seit 0.10.3: Steckst du kurz nach dem Abstecken wieder an (innerhalb von
30 Minuten, z. B. um 05:00 umgeparkt), zählt erst das nächste Abstecken desselben Tages als Abfahrt. Teilen sich zwei Autos denselben
Stecker-Sensor, zählt das Abstecken nur für das Auto, dessen Ladestand in dieser Zeit um mindestens 1 Prozentpunkt gestiegen ist; das
andere bekommt keine Abfahrt (auch keinen Fehlschlag). Hat das Auto an der Wallbox dabei gar nicht geladen, zählt diese Abfahrt bei
einem geteilten Sensor ebenfalls nicht.

## Betriebsart „Direkt“: Plugwhen steuert die Wallbox

Erst wählbar, wenn „Bereit zum Schalten?“ grün ist **und** sich die Wallbox steuern lässt. Plugwhen findet am Gerät der Wallbox selbst
heraus, was sie kann (die Karte „Bereit zum Schalten?“ zeigt es):

- **Abfahrtsmodus der Wallbox** (z. B. Fronius Wattpilot „Next Trip“): Plugwhen trägt nur Abfahrtszeit und Energie ein und stellt auf diesen
  Modus, wenn für eine Abfahrt in den nächsten 24 Stunden geladen werden muss. Die Wallbox nutzt weiter zuerst die Sonne und lädt den Rest
  rechtzeitig. Danach stellt Plugwhen die Wallbox auf ihren Sonnenmodus (z. B. Eco). Was genau geschrieben wird: siehe unten.
- **Moduswechsel** (Lademodus mit Sonnen- und Netzmodus): in den geplanten Netz-Fenstern Netzmodus, sonst zurück.
- **Nur Start/Stopp:** Start am Anfang, Stopp am Ende eines geplanten Netz-Fensters. Ohne Sonnenmodus kann die Wallbox nicht gezielt mit
  der Sonne laden, deshalb plant Plugwhen hier keine Sonne ein, nur Netz (0.11.0).
- **Schalter an/aus (generische Wallbox, 0.11.0):** ein Schalter am Gerät der Wallbox mit einem Namen wie *laden*, *charging*,
  *allow*, *Freigabe* oder *enable* (nie eine Sperre, eine Phasenumschaltung, ein Licht oder eine LED). An in den geplanten
  Netz-Viertelstunden und im Sicherheitsnetz, sonst aus. Wie *nur Start/Stopp* ohne Sonnenmodus: Plugwhen plant nur Netz. Eine
  Wallbox ohne eigenes Gerät (Template, Shelly, ein `input_boolean`) wählst du beim Auto von Hand: *Wallbox-Schalter* (switch,
  input_boolean) und *Ladestrom* (number, input_number oder eine Liste in A). Was dort steht, gewinnt vor dem, was Plugwhen am Gerät
  findet. *Bereit zum Schalten?* zeigt den Schalter, prüf ihn also, bevor du *Direkt* wählst. Mit *Ladestrom nach Plan* wird der
  Strom vor dem Einschalten gesetzt und nach dem Ausschalten zurückgegeben, wie bei Start/Stopp. Stoppen mit 0 A gibt es nur bei der
  Wallbox mit Dienst-Steuerung (nächster Punkt).
- **Wallbox mit Dienst-Steuerung (0.11.0, experimentell):** für eine Wallbox ohne Ladestrom-Entität, die nur über Aktionen
  (Dienste) gesteuert wird, etwa eine KEBA P20/P30 über die keba-Integration (`keba.set_current` mit dem Feld `current`,
  `keba.enable`, `keba.disable`; welche Boxen bekannt sind, steht in der Kompatibilitätsliste). Beim Auto trägst du ein:
  *Wallbox-Dienst für den Ladestrom* (`domain.service`) und sein *Feld* (Standard `current`), optional *Dienst zum Starten* und
  *Dienst zum Stoppen* (nur beide zusammen; ohne sie stoppt der *Wallbox-Schalter* oder, ohne ihn, 0 A), den *Sensor eingestellter
  Strom*, den Bereich (Standard 6 bis 16 A) und bei einer Box mit Failsafe *erneut senden alle* (kürzer als die Failsafe-Zeit) und
  den *Rückfallstrom*. Damit gewinnt der Typ *Dienst* vor allem, was Plugwhen am Gerät findet. In *Direkt*: außerhalb der geplanten
  Netz-Viertelstunden gestoppt, darin gestartet, mit *Ladestrom zur Planung* vorher der Strom zur geplanten Leistung (abgerundet,
  im Bereich), am Ende erst Stopp, dann der Strom zurück; Sicherheitsnetz vor der Abfahrt wie bei Start/Stopp, nur Netz im Plan.
  **Geprüft wird am Sensor, nicht an der Antwort der Aktion:** Zeigt die Box einen Befehl nach 30 Sekunden nicht (Start und Stopp:
  am Laden, nach 90 bzw. 60 Sekunden), sendet Plugwhen ihn einmal erneut, danach eine Meldung (Logbuch, Protokoll, Benachrichtigung)
  und kein weiterer Versuch. Ohne Sensor wird der Strom nicht gesetzt (nur Start und Stopp). Solange Plugwhen einen Strom hält,
  sendet es ihn im eingestellten Takt erneut; fällt die Box trotzdem auf ihren Rückfallstrom, geht der eigene Wert einmal je Eingriff
  erneut hinaus. Ein Wert von Hand oder vom Wächter bleibt: Plugwhen lässt ihn bis zum Ende des Fensters stehen und gibt nur
  Eigenes zurück. Mit verbundenem Viertelstunden-Wächter gilt ein kleinerer Wert immer als Drosselung des Wächters, und ein Start,
  der nicht sichtbar wird, wird nur gemeldet, nie erneut gesendet (der Wächter kann die Box angehalten haben). Mit verbundenem
  Wächter wiederholt Plugwhen nie einen Strom über seine Drosselung: keine Wiederholung, solange die Box weniger als Plugwhens Wert
  zeigt, auch in den ersten 30 Sekunden nach einer Änderung; bei 0 A als Stopp ohne Sensor sieht Plugwhen keine Drosselung, deshalb
  wird sein Startstrom nur wiederholt, solange der Status des Wächters sagt, dass er an dieser Box nicht eingreift (ein
  beobachtender, pausierter oder gesperrter Wächter greift nie ein; ein älterer Wächter ohne diesen Status: keine Wiederholung, eine
  Benachrichtigung nach etwa 5 Minuten, die sich schließt, sobald der Status lesbar ist). *Lernen*, *Aus*, *Pause* und Entfernen
  geben zurück: den Strom von vor dem Eingriff, einen Stopp von Plugwhen mit dem Start-Dienst (bei 0 A den Strom von vorher; ist er
  nicht bekannt - ohne Sensor oder er zeigte 0 A - und steht die Box auf Plugwhens 0 A, den Höchststrom des Bereichs, damit die Box
  nie auf Plugwhens 0 A stehen bleibt; eine von Plugwhen gestartete Box bekommt ohne Wert von vorher nichts, mit verbundenem Wächter
  ohne Sensor gar nichts, weil der Wächter sie gedrosselt haben kann; ein inzwischen von jemand anderem gesetzter Wert bleibt).
  Schlägt die Rückgabe fehl, sagt es eine Benachrichtigung einmal (sie schließt sich, wenn es klappt), und Plugwhen versucht es
  weiter. Die Box wird dem Gerät des Wächters nur über ihren Strom-Dienst zugeordnet. Ein Neuladen oder Neustart gibt nichts zurück; solange Home Assistant nicht läuft, wiederholt niemand, eine Box
  mit Failsafe fällt dann auf ihren Rückfallstrom (nach dem Start sendet Plugwhen seinen Wert einmal erneut).
  **KEBA (nicht geprüft):** Ob der Sensor *eingestellter Strom* der keba-Integration den gesendeten Strom zeigt (die Bibliothek sendet
  ihn als `currtime`), ist nicht bestätigt; meldet Plugwhen Befehle als *nicht angenommen*, obwohl die Box lädt, den Sensor leer
  lassen (dann setzt Plugwhen keinen Strom zur Planung, nur Start und Stopp). Mit dem Wächter an derselben KEBA in Plugwhen die
  Dienste zum Starten und Stoppen (`keba.enable`/`keba.disable`) eintragen statt 0 A als Stopp, sonst wechselt der Strom der Box
  zwischen Plugwhens 0 A und dem Wert des Wächters (z. B. 8 A); die Anleitung des Wächters empfiehlt außerdem, sein Feld
  *Eingestellter Ladestrom* bei KEBA vorerst leer zu lassen.
  An keiner echten Wallbox getestet; offen sind die Reaktionszeit der Box und ob `enable` ohne Freigabe (RFID) lädt.
- **Ruhig und sicher auch bei *Moduswechsel* und *nur Start/Stopp* (0.11.0):** derselbe Kern wie beim Mischbetrieb, ohne Schalter. Ein
  Wechsel wartet mindestens 10 Minuten nach dem letzten (von Netz zurück auf Sonne 30 Minuten), ein laufendes Netz-Fenster endet an
  seinem Ende oder sobald die dafür geplante Energie geladen ist (Zähler der Wallbox, sonst Ladestand), und gleich nach jeder
  Viertelstundengrenze läuft Plugwhen einmal mehr. Ab dem spätesten Start (die Energie mit voller Leistung der Wallbox vor der echten
  Abfahrt, weniger 20 Minuten) oder wenn der Plan es nicht mehr schafft, lädt die Wallbox aus dem Netz (Netzmodus oder Start) und geht
  dazwischen nicht zurück in den Sonnenmodus (Sicherheitsnetz). Gerechnet wird mit der Energie für die nächste Abfahrt, nicht mit dem
  ganzen Wunsch beim Laden für mehrere Tage, und mit dem Startvorhalt, wenn der Wächter drosseln wird (wie beim Abfahrtsmodus). Ist
  diese Energie geladen (Bedarf, sonst Zähler der Wallbox), endet das Sicherheitsnetz, und es gelten wieder die Fenster des Plans. Ohne
  Ladestand (unbekannt oder veraltet) gibt es kein Sicherheitsnetz, wie in 0.10.2. Eine Lücke im Ladestand unter 10 Minuten ändert
  nichts, und ein schon laufendes Sicherheitsnetz läuft ohne Ladestand weiter, bis der Zähler der Wallbox seine Energie zeigt. Anders als beim Abfahrtsmodus braucht
  dieses Sicherheitsnetz ein laufendes Home Assistant: Ohne Abfahrtsmodus in der Wallbox läuft nichts von selbst weiter. Nur an einer
  Wallbox, die ein Auto nutzt; zwei Autos an einer Wallbox schalten wie bisher je Viertelstunde.

Plugwhen ändert nur zurück, was es selbst gesetzt hat. Stellst du die Wallbox zwischendurch selbst um, lässt Plugwhen sie bis zur
nächsten Abfahrt in Ruhe; nur die Sicherheitsprüfung („Jetzt laden“) greift trotzdem ein. Ist die Wallbox kurz nicht erreichbar,
wartet Plugwhen und vergisst nichts.

**Die Betriebsart entscheidet, wer steuert, und stellt mit um:** „Direkt“ stellt die Wallbox auf ihren Sonnenmodus (z. B. Eco) als
Grundstellung; evcc darf diese Wallbox dann **nur lesen** (oder gar nicht da sein), denn „Off“ heißt in evcc „Laden gesperrt“ und nicht
„evcc hält sich raus“ – steuert evcc die Wallbox, ist „Über evcc“ die richtige Betriebsart; „Über evcc“ stellt die Wallbox auf
ihren Netzmodus (z. B. Default) und lässt evcc regeln; „Aus“ und „Lernen“ geben alles zurück. Zum Ausprobieren lässt sich „Direkt“ in den
Einstellungen **vorzeitig freigeben**, bevor „Bereit zum Schalten“ grün ist.

### Was „Direkt“ bei einer Wallbox mit Abfahrtsmodus (Next Trip) genau schreibt und schaltet

Gilt, wenn Plugwhen am Gerät der Wallbox einen Lademodus mit Abfahrts- und Sonnenmodus (z. B. „Next Trip“ und „Eco“), eine Uhrzeit
für die Abfahrt und eine Energie in Wh oder kWh findet (z. B. Fronius Wattpilot). Plugwhen prüft das bei jedem Durchlauf: alle
fünf Minuten, kurz nach einer Änderung von Ladestand, Stecker, Laden oder Abfahrt und gleich nach einer geänderten Einstellung.

1. **Wann etwas eingetragen wird:** nur wenn für die nächste Abfahrt mindestens 0,5 kWh aus der Wallbox fehlen **und** diese Abfahrt in
   den nächsten 24 Stunden liegt (der Abfahrtsmodus kennt nur eine Uhrzeit, keinen Tag). Als Abfahrt gilt die geplante, bei „schon am
   Vorabend laden“ die frühere Abfahrt, bis zu der geladen wird. Als Energie gilt der ganze Bedarf des Plans (Wallbox-Energie mit
   Ladeverlust; beim Laden für mehrere Tage, das nicht ganz in die Zeit passt, der ganze Wunsch – die Wallbox lädt so viel sie schafft).
2. **Was geschrieben wird:** die Abfahrtszeit (Stunde und Minute) in die Uhrzeit-Entität und die Energie (in kWh auf 0,1 gerundet,
   bzw. in Wh) in die Energie-Entität. Steht dort schon derselbe Wert, wird nichts geschrieben. Die Energie wird **nicht** neu
   geschrieben, wenn der neue Wert sich nur durch den Ladefortschritt seit dem letzten Schreiben erklärt (weniger als 1,5 kWh
   Unterschied) – jeder neue Wert lässt den Wattpilot anhalten und neu planen – und nie kleiner als das, was in diesem Ladevorgang schon
   geladen wurde (sonst hält die Wallbox das als erledigt und hört auf). Ist der Ladestand nur kurz (unter 10 Minuten) weg, bleibt alles,
   wie es ist.
3. **Was geschaltet wird:** danach der Lademodus auf den Abfahrtsmodus (z. B. „Next Trip“). Ab dann entscheidet die Wallbox selbst,
   wann sie lädt; sie nutzt weiter zuerst die Sonne.
4. **Ohne Abfahrt mit Bedarf in den nächsten 24 Stunden:** der Lademodus auf den Sonnenmodus (z. B. „Eco“) als Grundstellung. Uhrzeit und
   Energie werden **nicht** zurückgesetzt, sie bleiben auf der Wallbox stehen und werden bei der nächsten Abfahrt mit Bedarf neu
   geschrieben (Plugwhen vergisst, was es zuletzt geschrieben hat). Eine evcc-Betriebsart, die Plugwhen früher gesetzt hat, gibt es
   zurück.
5. **Deine Änderungen:** Plugwhen stellt den Lademodus beim ersten Mal ein, egal was vorher eingestellt war, und merkt sich den alten
   Wert. Stellst du den Modus danach selbst um, lässt Plugwhen ihn bis zur nächsten Abfahrt (ohne bekannte Abfahrt 24 Stunden) in Ruhe. Ist die
   Wallbox nicht erreichbar, wird nichts geschrieben und nichts vergessen.
6. **Sicherheitsprüfung** (nur wenn die Wallbox auch einen Netzmodus hat): Ab drei Stunden vor der Abfahrt vergleicht Plugwhen, solange
   das Auto angesteckt ist, das höchste für diese Abfahrt geplante Ziel mit dem Ladestand. Fehlt noch mindestens 0,5 kWh und fiel das
   geplante Ziel um mehr als 2 Prozentpunkte darunter (die Wallbox bekam zu wenig Energie), oder lädt die Wallbox nicht und es fehlen
   mindestens 80 % dessen, was bei voller Leistung bis zur Abfahrt noch hineinpasst (lädt sie schon im Abfahrts- oder Netzmodus, zählt
   nur das gefallene Ziel), stellt Plugwhen den Lademodus auf den Netzmodus (z. B. „Default“) – auch gegen deine eigene Änderung – und schickt eine Nachricht
   (auch als Benachrichtigung in Home Assistant). „Jetzt laden“ endet beim Ziel (1 Prozentpunkt Spielraum), bei der Abfahrt oder beim
   Abstecken; danach stellt der nächste Durchlauf wieder Abfahrts- bzw. Sonnenmodus ein. Ein geplantes Fenster ohne Laden gilt beim
   Abfahrtsmodus nicht als Stillstand, weil die Wallbox absichtlich spät beginnt.
7. **Zurück auf „Lernen“ oder „Aus“:** Plugwhen stellt den Lademodus auf den Wert zurück, den er vor Plugwhen hatte – nur wenn dort noch
   Plugwhens Wert steht. Uhrzeit und Energie bleiben, wie sie zuletzt geschrieben wurden.
8. **Startvorhalt bei erwarteter Drosselung (0.11.0):** Die Wallbox plant ihren Start mit voller Leistung. Hält der Viertelstunden-Wächter
   sie niedriger (sein Ziel nach dem Hausverbrauch und mit „Vorausschauend drosseln“ die Reserve in seinen Risiko-Viertelstunden), schreibt
   Plugwhen die Abfahrtszeit um einen Vorhalt früher, damit die Wallbox früh genug beginnt; die Energie bleibt gleich, und die Wallbox hört
   von selbst auf, wenn sie fertig ist. Der Vorhalt ist die Mehrzeit bei der erwarteten mittleren Leistung (plus 10 %), höchstens 3 Stunden,
   an jedem Tag. Nur wenn der Wächter in den Verbindungen gewählt ist, seine Betriebsart „aktiv“ ist, er nicht pausiert, der Schalter
   „Vorausschauend drosseln“ an ist und der Plan Strom aus dem Netz braucht; sonst, in einer Pause und bei Vorhalt 0 wird die echte
   Abfahrt geschrieben. Geschrieben wird nur, solange das Auto noch nicht lädt: Eine laufende Ladung im Abfahrtsmodus behält ihre Uhrzeit
   (bis zum Abstecken; lädt das Auto im Mischbetrieb im Sonnen- oder Netzmodus, wird der Vorhalt weiter nachgeführt), und eine vorgezogene Uhrzeit liegt nie in der Vergangenheit (dann die echte Abfahrt). Das Dashboard zeigt „Start {n} min
   früher wegen erwarteter Drosselung“ (*Heute* und beim Plan), der Ladeplan-Sensor die Attribute `throttle_lead_min`, `p_eff_kw`,
   `throttle_reason` und `throttle_source`; eine Meldung gibt es dafür nicht. Die Betriebsart „Über evcc“ bleibt unverändert.
   **Woher die Reserve kommt:** Ein Wächter mit eigenem Reserve-Plan (Attribut `reserve_plan` seines Status-Sensors) liefert Ziel und
   Reserve je Viertelstunde; die Leistung je Viertelstunde ist dann das Kleinere aus Wallbox-Maximum und Ziel des Wächters minus
   Hausverbrauch und Reserve (`throttle_source` *plan*). Ein leerer Plan (der Wächter drosselt nicht vorausschauend, etwa in seiner
   Pause) heißt: keine Drosselung erwartet, Vorhalt 0. Eine Viertelstunde, die der Plan nicht enthält, nimmt das zuletzt bekannte Ziel
   aus dem Plan ohne Reserve. Ein älterer Wächter ohne Plan oder ein Plan, der älter als eine Stunde ist: die bisherige Schätzung aus
   seinen Risikofenstern (`throttle_source` *estimate*).
9. **Mischbetrieb (0.11.0, Schalter „Mischbetrieb“ je Auto, standardmäßig an):** Statt die ganze Zeit vor einer Abfahrt im Abfahrtsmodus
   folgt Plugwhen seinem Plan Viertelstunde für Viertelstunde: die Sonnen-Viertelstunden im Sonnenmodus (z. B. „Eco“), die
   Netz-Viertelstunden im Netzmodus (z. B. „Default“), dazwischen (Grundstellung) und als Sicherheitsnetz ab dem spätesten Start der
   Abfahrtsmodus: 20 Minuten vor der Zeit, die die Energie bei voller Leistung vor der an die Wallbox geschriebenen Abfahrt (mit
   Startvorhalt) braucht, oder vor dem Start, mit dem die Wallbox von selbst gerechnet wird (gelernt), je nachdem, was früher ist. Uhrzeit
   und Energie werden wie bisher sofort geschrieben (2.), damit das Sicherheitsnetz bereitsteht. Wurde der Abfahrtsmodus für eine Abfahrt
   einmal eingeschaltet (spätester Start, ein Plan, der es nicht schafft, oder die Wallbox lädt von selbst im Abfahrtsmodus), bleibt er bis
   zu dieser Abfahrt oder zum Abstecken. Lädt die Wallbox in Plugwhens Grundstellung (einer Lücke zwischen Sonnenfenstern) bei Sonne mit
   ihrem Überschuss, zählt das nicht: Der Mischbetrieb geht weiter, der Startvorhalt wird weiter nachgeführt (außer weniger als eine
   Stunde vor dem spätesten Start); ist die Abfahrt vorbei und das Auto noch angesteckt, plant Plugwhen wieder Viertelstunde für
   Viertelstunde. Ein Wechsel zwischen Sonne, Netz und Grundstellung wartet 10 Minuten nach Plugwhens letzter Umschaltung
   (Wolken; von Netz zurück auf Sonne 30 Minuten), ein laufendes Fenster endet an seinem Ende; eine Netz-Viertelstunde beendet ein
   Sonnenfenster aber sofort, und ein Netzfenster endet, sobald die dafür geplante Energie geladen ist (Zähler der Wallbox, sonst
   Ladestand). An der
   Viertelstundengrenze rechnet Plugwhen 2 Sekunden danach noch einmal. Die Sicherheitsprüfung „Zeit knapp“ greift im Mischbetrieb erst,
   wenn die Energie auch ab dem spätesten Start nicht mehr reicht. Deine
   eigene Änderung des Modus, eine Pause, „Lernen“, „Aus“ und „Über evcc“ wirken wie bisher; eine Wallbox, die zwei Autos nutzen, bleibt im
   Abfahrtsmodus. Die Sicherheitsprüfung behandelt die Wallbox nur dann als „entscheidet selbst“, wenn sie im Abfahrtsmodus steht, und ein
   Fenster ohne Laden gilt nur als Stillstand, solange Plugwhen die Wallbox im Netzmodus hält (eine Wolke in der Sonne ist normal, und
   in der Wartezeit nach einem Wechsel bleibt die Wallbox noch im Sonnenmodus). Angezeigt auf *Heute* und
   beim Plan („Sonne: Eco bis 15:00“, „Netz in Default ab 02:15“, „Sicherheitsnetz Next Trip ab 04:00“) und als Attribut `mix` des
   *Ladeplans*; eine Meldung gibt es nicht. Schaltest du ihn aus, steht die Wallbox wieder die ganze Zeit im Abfahrtsmodus wie bisher.
   **Am echten Wattpilot noch nicht geprüft:** ob er die Next-Trip-Energie nach einem Teil der Ladung in „Default“ weiterzählt, und ob ein
   Wechsel Eco – Next Trip – Eco die Ladesitzung neu beginnen lässt.

**Mit evcc steuert evcc, ohne evcc Plugwhen:** Ein Auto, das mit einem evcc-Fahrzeug verknüpft ist, bekommt die Betriebsart „Über evcc“,
ein Auto ohne evcc-Verknüpfung „Direkt“. Nie beides: „Off“ heißt in evcc „Laden gesperrt“, Plugwhen kann also keine Wallbox steuern, die
evcc steuert. Wer „Direkt“ testen will, entfernt beim Fahrzeug die evcc-Verknüpfung. Der
Wächter hat weiter das letzte Wort.

## Fahrten aus dem Kalender, Vorrat

**Wozu?** Plugwhen lernt deine typische Woche. Eine Fahrt, die nicht dazu passt (Linz am Samstag, Urlaub), kann es nicht vorhersehen.
Trag sie in den Kalender ein, dann ist das Auto trotzdem rechtzeitig voll.

- **Kalender mit Fahrten** (je Auto, optional): Jeder Termin in einem Kalender von Home Assistant (zum Beispiel ein lokaler Kalender
  „Fahrten“ oder ein eingebundener Google-/Outlook-Kalender) ist eine Fahrt. Beginn = Abfahrt. **Kilometer** stehen im Titel oder in der
  Beschreibung („Linz 200 km“) und gelten zuerst; sonst rechnet Plugwhen die Strecke von zu Hause zum **Ort** des Termins über die
  Integration **Waze Travel Time** (Schalter in den Einstellungen, Standard aus; die Integration einmal hinzufügen, ohne Konto; Zuhause und
  Ziel gehen an Waze), hin und zurück, außer im Termin steht „einfach“. Der **Ort** kann ein Ortsname, eine Adresse oder
  Koordinaten („48.2082,16.3738“) sein. Weil die Adresssuche von Waze über Home Assistant derzeit nicht funktioniert, sucht Plugwhen den Ort
  zuerst bei **OpenStreetMap** (nur das Ziel geht dorthin, einmal je Ort) und fragt Waze dann mit den Koordinaten. Reichweite bei Abfahrt = Kilometer plus 15 %, mindestens die
  Reserve. Die Fahrt ersetzt die gelernte Abfahrt dieses Tages, im Plan und in der Vorausschau. Ganztägige Termine zählen nicht.
  Karte **„Eingetragene Fahrten“**.
- **Vorrat** (je Auto, Mindest-Ladestand, Standard 0 = aus): Darunter plant Plugwhen nie, damit das Auto auch für eine ungeplante Fahrt
  bereit ist.


**Sonderfahrten werden nicht gelernt:** Die Tage, an denen im Fahrten-Kalender des Autos etwas eingetragen war, lässt Plugwhen beim
Lernen der typischen Woche weg. Eine einzelne Fahrt nach Linz soll nicht die Kilometer aller Donnerstage erhöhen. Wie viele Tage
ausgelassen wurden, steht im Attribut `trip_days_skipped`.

## Mit evcc

- evcc ist **optional** und wird nur **gelesen** (über seine Adresse, evcc kann irgendwo im Netz laufen). Die Adresse kommt aus dem Wächter
  oder wird in den Einstellungen von Plugwhen eingetragen; ein evcc auf demselben Rechner (Add-on) wird vorgeschlagen. Ein **Passwort** für evcc
  trägst du immer in Plugwhen selbst ein: Plugwhen liest nie ein Passwort, das eine andere Integration (auch der Wächter) gespeichert hat.
- Kilometerstand und Ladestand bleiben die Sensoren des Autos: ohne sie kann Plugwhen nicht rechnen.
- Beim Hinzufügen eines Fahrzeugs werden die Autos aus evcc angeboten (Name, Akkugröße, Ladeleistung). „Angesteckt“ und „lädt“ kommen aus
  evcc, solange dafür kein Sensor eingetragen ist.
- Karte **„Plan für evcc“**: welchen Plan Plugwhen in evcc schreiben würde, und zwar **für die erste Abfahrt, für die geladen werden muss**
  (aus der Vorausschau, also früh, z. B. schon am Montag „34 % bis Fr 07:00“). Der Plan wird laufend angepasst: mehr Kilometer heben ihn,
  Sonne dazwischen lässt ihn wegfallen, danach kommt die nächste nötige Abfahrt. Dazu **Wochenpläne** aus der gelernten Woche (evcc kennt
  wiederkehrende Pläne je Wochentag; gleiche Zeiten und Ziele werden zusammengefasst, z. B. „Di–Fr 07:00 33 %“). Daneben steht jeweils,
  was in evcc gerade eingestellt ist. Hinweise am Ladepunkt des Autos (nur gelesen, Plugwhen ändert dort nichts): ⚠️ wenn der
  Ladepunkt in evcc auf „Aus“ steht (der Plan lädt dann nicht) oder eine Ladegrenze in evcc oder im Auto unter dem Ziel liegt
  (die Ladung hört dort auf), und der von evcc geplante Start neben dem Netzstart, mit dem Plugwhen spätestens rechnet.
  Es wird noch nichts geschrieben (Lernmodus). Ein in evcc selbst gesetzter Plan würde nie überschrieben. **Ohne evcc** schaltet Plugwhen
  die Wallbox später selbst; im Lernmodus zeigt „Würde schalten“, was es täte.
- **Betriebsart „Über evcc“** (je Auto, neben „Aus“ und „Lernen“, nur bei einem Auto mit evcc-Fahrzeug; die Wahl bleibt nach einem Neustart; es schaltet immer nur einer, evcc oder später Plugwhen direkt, du wählst): Plugwhen schreibt den Plan für die erste nötige Abfahrt in evcc und hält ihn aktuell
  (evcc lädt dann); wird er nicht mehr gebraucht, wird er entfernt. Geändert werden **nur Pläne, die Plugwhen selbst geschrieben hat**,
  einen in evcc selbst gesetzten Plan fasst es nie an. Wochenpläne werden vorerst nur vorgeschlagen.
- Karte **„Woher die Daten kommen“**: für jeden Wert, ob er von einem Sensor, aus evcc oder gelernt ist.

## Zusammen mit dem Viertelstunden-Wächter

Beide laufen auch allein. Es genügt, die andere Integration in den Einstellungen zu wählen, Entitäten müssen nicht ausgesucht werden:

- Plugwhen liest die **Last-Prognose** des Wächters (erwarteter Bezug, Spitzenziel), seinen Zähler, die Preise und die Grenze.
  Diese Werte laufen mit: Änderst du die Grenze im Wächter, rechnet Plugwhen sofort damit.
- **Wenig einzustellen:** Ist der Wächter schon installiert, wenn Plugwhen eingerichtet wird, ist er sofort verbunden. Beim Hinzufügen eines
  Fahrzeugs füllt Plugwhen das Formular mit dem, was der Wächter über das Auto und die Wallbox weiß: Name, Ladestand, Akkugröße,
  Ladeleistung, Stecker-Sensor, Benachrichtigung, dazu Kilometerstand und Energiezähler vom selben Gerät. Diese Werte werden einmal kopiert,
  Plugwhen läuft also auch weiter, wenn der Wächter später entfernt wird. Die Abfahrtszeit wird bewusst nicht übernommen: Eine feste
  Abfahrtszeit der Wallbox würde die gelernten Abfahrten ersetzen.
- Der Wächter liest die **Ladepläne** von Plugwhen (Attribut `windows`) in seine Prognose ein und zeigt sie ab Version 0.14 in seinem Dashboard
  statt seines eigenen Plans. Den eigenen Ladeplan des Wächters dann ausschalten, damit nicht zwei Pläne nebeneinander stehen.
- **Der Wächter hat immer das letzte Wort:** Käme trotzdem eine Spitze, drosselt er wie gewohnt. Plugwhen vergleicht, was wirklich angekommen
  ist, mit dem Plan und verteilt den Rest neu.

## Dashboard

Der Dienst **Dashboard erstellen** (`plugwhen.create_dashboard`, nur Administratoren) baut das Dashboard mit den Entitäten **deiner** Installation,
für alle Fahrzeuge, auf Deutsch oder Englisch und in deiner Währung: nächste Abfahrt, Ladeplan (woher der Strom kommt), Potenzial mit
Vergleichstabelle, Steckzeiten, Einstellungen und gelernte Woche. Nur Standardkarten.

**So geht's:** Entwicklerwerkzeuge → Aktionen → *Dashboard erstellen* ausführen, die ganze Antwort (oder das YAML aus der Benachrichtigung) kopieren.
Dann Einstellungen → Dashboards → Dashboard hinzufügen, öffnen, drei Punkte → Bearbeiten → drei Punkte → Roher Konfigurationseditor, einfügen,
speichern. Der Dienst **schreibt nie in ein bestehendes Dashboard**. Nach dem Hinzufügen eines Fahrzeugs neu erstellen.

**Farbschema der Grafiken (ab 0.10.2).** Die Grafiken des Dashboards sind Bilder und folgen dem Thema von Home Assistant nicht.
Einstellungen → Geräte & Dienste → Plugwhen → *Konfigurieren* (die Verbindungen) → *Farbschema der Grafiken*:

| Auswahl | Für | Schrift |
|---|---|---|
| Mittel (Standard) | helle und dunkle Themen | die Farben wie bisher: bestehende Installationen sehen unverändert aus |
| Dunkles Thema | ein dunkles Thema | helle Schrift, Kontrast mindestens 4,5:1 auf einer dunklen Karte |
| Helles Thema | ein helles Thema | dunkle Schrift, Kontrast mindestens 4,5:1 auf einer weißen Karte |

Statusfarben (grün, blau, gelb, rot), die Akzentfarbe und die Alt-Texte bleiben in jedem Schema gleich. In *Dunkles Thema* und
*Helles Thema* werden die Status-Chips satt gezeichnet. Die Sensoren zeichnen die Grafiken gleich nach dem Speichern neu; das
Dashboard muss dafür nicht neu erstellt werden (die Karten zeigen nur die Grafiken der Sensoren).

## Ehrliche Zahlen: was gelernt statt gesetzt wird

Jede Zahl, die vom Haus oder vom Auto abhängt, hat eine Vorgabe, die überall funktioniert, und Plugwhen ersetzt sie durch einen gelernten Wert,
sobald genug Daten da sind (täglich im Hintergrund; das Dashboard sagt, welcher gerade gilt):

| Zahl | Vorgabe | Gelernt aus |
|---|---|---|
| Abfahrt, auf die der Plan zielt | gelernte mittlere Stunde | die **frühe** Abfahrt (20. Perzentil der ersten Fahrten des Wochentags): ein Auto, das zur mittleren Abfahrt fertig ist, ist an etwa der Hälfte der frühen Tage zu spät |
| bevorzugte kleinste Ladeleistung | 4 kW (Einstellung je Auto) | der Plan verteilt nicht flacher; der Lader im Auto hat unter wenigen kW höhere Verluste; bis zum Minimum nur, wenn die Energie sonst nicht passt |
| Ladeverluste | nach der bevorzugten Ladeleistung: etwa 11 % bei 4 kW, 24 % bei 1,4 kW, 7 % bei 11 kW (Startwert aus Messungen des ADAC 2026) | Tage mit Laden nur zu Hause: Anstieg des Ladestands × Akkugröße gegen die Wallbox-Energie (begrenzt auf 2 bis 25 %) |
| Verbrauch nach Außentemperatur | Startkurve: +8 % bei 10 °C, +22 % bei 0 °C, +60 % bei −15 °C gegen 20 °C, etwas mehr über 25 °C (eigene Ableitung aus veröffentlichten Flottenzahlen) | die eigene Gerade durch Verbrauch und Temperatur, ab 8 Tagen über mindestens 8 K |
| Abzug von der Solarprognose | 0,5 kW | die nächtliche Grundlast (Median der Stunden 1 bis 5 des Bezugszählers); eine Einstellung geht vor |
| Viertelstunden-Zuschlag des Potenzialrechners | 0,7 kW | die 5-Minuten-Statistik des Netzbezugs des gewählten Wächters, **nur für das Haus** (Stunden ohne Wallbox-Energie) und **nach Lastzustand** (ruhige, mittlere, hohe Stunden): höchste Viertelstunde über dem Stundenmittel, 80. Perzentil; ein Zustand braucht 12 Stunden, bis dahin gilt dort 0,7 kW; die Stunden werden dauerhaft gesammelt |
| Treffsicherheit der Solarprognose | 1,0 | erwartete gegen gemessene Solarenergie je Tag (Erzeugungsstatistik des Energie-Dashboards), Median der letzten 30 Tage, 0,5 bis 1,5; der Plan rechnet mit der skalierten Prognose |
| wirksame Kapazität (ab 0.10.3) | Nennkapazität ÷ Wirkungsgrad | die einzelnen Ladungen der letzten 30 Tage (siehe unten) |

### Wirkungsgrad und wirksame Kapazität (ab 0.10.3)

Plugwhen rechnet die Energie aus der Wallbox so: fehlende Prozentpunkte × Akkugröße ÷ Faktor. Der Faktor ist das Verhältnis
„Anstieg des Ladestands × Akkugröße“ zu „Energie aus der Wallbox“.

- **Faktor bis 1 = Wirkungsgrad.** Wie bisher: An mindestens 5 Tagen mit Laden nur zu Hause liegt das Verhältnis zwischen 0,6 und
  1,02; der Median gilt (begrenzt auf 0,75 bis 0,98). Das Dashboard zeigt den Ladeverlust als „gemessen“. Das gilt nur, wenn
  die Einzelladungen nicht gleichmäßig über 1 liegen (nächster Punkt): Die Einzelladungen sind genauer als die Tageswerte,
  bei kleinen Ladungen verlieren die Stundenmittel einen Teil des Anstiegs.
- **Faktor über 1 = wirksame Kapazität.** Bei manchen Autos stimmen Nennkapazität und Ladestand nicht zusammen: Die Wallbox liefert
  für einen Prozentpunkt deutlich weniger, als die Nennkapazität erwarten lässt (Beispiel: 0,54 statt 0,74 kWh je Prozentpunkt bei
  66 kWh). Bis 0.10.2 galten solche Ladungen als „woanders geladen“, gelernt wurde nichts, und Plan sowie Next-Trip-Energie lagen
  rund 35 % zu hoch. Jetzt gilt: Liegen in den letzten 30 Tagen mindestens 5 Ladungen über 1,02 (bis 1,6), sehr gleichmäßig
  (Quartilsabstand höchstens 10 % des Medians), und höchstens ein Drittel so viele im Normalbereich, dann ist der Median dieser
  Ladungen der Faktor. Gezählt wird je Ladung (aus der Stundenstatistik: Ladestand vor der Ladung gegen den höchsten Wert in den
  zwei Stunden danach), nicht je Tag – eine Ladung über Mitternacht wird sonst in zwei schiefe Hälften geteilt.
- **Was „über 1“ bedeutet:** 1,22 heißt, je 100 % Ladestand braucht das Auto 66 ÷ 1,22 = 54 kWh aus der Wallbox. Das ist kein
  Gewinn: Der echte Ladeverlust bleibt unbekannt, das Dashboard zeigt ihn weiter als Standardwert. Ob der Akku kleiner ist oder die
  Ladestandsanzeige des Autos so rechnet, spielt für die Planung keine Rolle.
- **Sicherheiten:** Der Wert steigt höchstens um 3 % je Stunde (er nähert sich über etwa einen halben Tag an, auch nach einem
  Neustart geht es von dort weiter), fällt aber sofort. Die Energie je Prozentpunkt sinkt nie unter 60 % der Nennrechnung. Der
  Faktor gilt nur, wenn der Verbrauch aus deinen eigenen Fahrten gelernt ist (dann passen Prozentpunkte, Kilometer und
  Wallbox-Energie zusammen); mit einem eingetragenen oder dem Flotten-Verbrauch plant Plugwhen sicherheitshalber weiter mit der
  Nennkapazität. Ziel-Ladestand, Reserve, die Mindestladung der nächsten Fahrt und die Sicherheitsprüfung vor der Abfahrt
  bleiben unverändert: Lädt das Auto doch schlechter, plant Plugwhen in jedem Lauf vom echten Ladestand aus nach.
- **Woran du es erkennst:** am Sensor *Zu ladende Energie* die Attribute `efficiency_kind` (`learned`, `learned_capacity`
  oder `default`), `energy_per_pct_kwh` (kWh aus der Wallbox je Prozentpunkt, die der Plan nutzt), `energy_per_pct_rated_kwh`
  (dasselbe aus der Nennrechnung), `capacity_factor`, `capacity_effective_kwh` und `efficiency_note`, z. B. „Plugwhen hat
  gelernt, dass dein Auto je Prozentpunkt etwa 0,54 kWh aus der Wallbox braucht (statt 0,74 aus der Nennkapazität).“ Im
  Zeitstrahl der Karte *Heute* steht bei der Ladung „gelernt: 0,54 kWh je Prozentpunkt“ statt eines Verlusts. Das Dashboard
  musst du dafür nicht neu erstellen.
- **Die Nennkapazität bleibt**, wie du sie eingetragen hast (Einstellung des Autos); Plugwhen ändert sie nicht und zeigt den
  gelernten Wert nur daneben.

## Vorausschau: wann muss ich spätestens laden?

Der Plan reicht bis zur nächsten Abfahrt; am selben Tag ist es oft schon zu spät. Die **Vorausschau** geht bis zu **vierzehn Tage und zehn
Abfahrten** weit und beantwortet **bei normalem Verhalten** (den gelernten Fahrten): *Bis wann reicht der Ladestand, und wann muss das Laden
spätestens beginnen?* Für jede Abfahrt wird die fehlende Energie gerechnet (das Auto muss mit mindestens der Reichweite losfahren, die der Bedarf
verlangt; nach jeder Fahrt hat es die erwartete Energie verbraucht) und der **späteste Start**: die Abfahrt minus die Zeit, die bei bevorzugter
Leistung und bei voller Leistung nötig ist.

- **Mit Sonne vorladen** (mit Solarprognose, z. B. aus dem Energie-Dashboard): Sonne, die in einem früheren Fenster übrig ist (zum Beispiel am
  Wochenende), wird für den Netzstrom einer späteren Abfahrt genutzt (zum Beispiel Mittwoch), solange der Akku unter 80 % bleibt und die Sonne reicht.
  Beispiel: *Samstag 10 bis 13 Uhr, 14 kWh, ersetzt Netzstrom vor Mittwoch 07:00.* Die Grafik *Die nächsten Abfahrten* zeigt, woher der Strom jeder
  Abfahrt kommt: Sonne im selben Fenster (gelb), mit Sonne vorgeladen (orange), Netz (blau). **Grau** heißt: Netz, aber die Sonne ist noch nicht bekannt, weil das Fenster hinter dem Ende
  der Solarprognose liegt (die kostenlose Forecast.Solar-Prognose reicht nur bis morgen). Unten steht, bis wann die Prognose reicht.
  Für eine Woche Vorschau eine Prognose mit mehr Tagen im Energie-Dashboard eintragen, z. B. Open-Meteo Solar Forecast.
- **Eine Vorwarnung am Vorabend:** Ab der Abendstunde der Warnung sagt Plugwhen, dass **morgen** geladen werden muss (mit dem spätesten Start) oder
  dass sich morgen das Vorladen mit Sonne lohnt. Einmal je Tag und Art. Laden, das heute geschehen muss, ist Sache der Anstecken-Warnung.
- **Sonnenfenster:** eine Streifengrafik für die nächsten fünf Tage: grau, wo das Auto voraussichtlich zu Hause ist (roter Strich = Abfahrt), gelb, wo in
  dieser Zeit die Sonne Leistung liefert, ein **oranger Rahmen, wo sich das Anstecken lohnt** (es deckt einen Bedarf oder ersetzt Netzstrom vor einer
  späteren Abfahrt). Darunter: *Am sinnvollsten: Sa 10:00–13:00, bis zu 12 kWh.* Sonne ohne Bedarf wird ohne Rahmen gezeigt. Ohne Solarprognose sagt die
  Grafik das; sonst braucht Plugwhen keine Anlage. Nur eine Empfehlung, es wird nichts geschaltet. Die Daten stehen im Attribut `sun_windows` (und
  `best_sun_window`) der Vorausschau.
- **Ohne Solaranlage** wird nichts vorgeladen; die Vorausschau sagt dann nur, was jede Abfahrt aus dem Netz braucht und bis wann.
- Sie **empfiehlt nur, es wird nichts geschaltet.** Die Annahmen sind offen: Wie lange das Auto weg ist, folgt aus der Länge der Fahrt (3 Stunden plus
  1 Stunde je 12 km, 3 bis 10 Stunden), bis es aus den Steckzeiten gelernt wird; die Fahrten sind die typischen. Die Solarprognose reicht so weit, wie
  der Anbieter sie liefert, danach rechnet die Vorausschau mit dem Netz.
- Das Plan-Bild zeigt den spätesten Start bei voller Leistung als gestrichelte Linie.

## Wann lädst du? (die Ladegewohnheit)

Sensor **Ladegewohnheit** (Anteil der Energie, die nachts, 20 bis 7 Uhr, in den letzten 90 Tagen geladen wurde) und eine Grafik je Wochentag: die Energie an
einem durchschnittlichen Montag, Dienstag und so weiter, **tagsüber (9 bis 17 Uhr)**, **nachts** und dazwischen. Sie braucht nur den Energiezähler der
Wallbox, keine Solaranlage, und sie bewertet nicht (mit Nachtstrom ist nachts laden genau richtig). Sie zeigt, wohin sich das Laden verschieben ließe: Ein Wochentag mit viel
Laden in der Nacht ist, wo Netzstrom und Spitzen herkommen. Unter 28 Tagen Daten steht *zu wenig Daten*.

## Bringt das Lernen etwas? (eine Prüfung am eigenen Verlauf)

Sensor **Bringt das Lernen etwas?** (und eine Karte mit zwei Grafiken im Dashboard). Er geht den Verlauf *deines* Autos Tag für Tag durch, und an
jedem Tag kennt das Modell nur die Tage davor. Zwei Fragen:

- **Hätte die Reichweite gereicht?** Mit der festen Reserve allein (was ein Auto ohne Lernen vorhielte) und mit der Reserve, angehoben um das
  für den Wochentag Gelernte (der größere Wert aus Reserve und 80. Perzentil des Wochentags). Zwei Balken zeigen den Anteil der Tage.
- **Wäre das Auto rechtzeitig fertig gewesen?** Ein Plan bis zur üblichen (mittleren) Abfahrt gegen einen bis zur frühen Abfahrt (20. Perzentil), als
  zwei Balken und dann je Wochentag für den frühen Plan. Echte Abfahrten schwanken, deshalb ist nicht „auf die Stunde erraten“ die nützliche Zahl,
  sondern „rechtzeitig fertig“; darum zielt der Plan auf die frühe Abfahrt.

Urteil: **Lernen hilft** (mindestens 5 Prozentpunkte mehr Tage gedeckt), **Hilft bei Abfahrt** (die Kilometer helfen kaum, aber der frühe
Plan ist an mindestens 10 Punkten mehr Tagen rechtzeitig fertig als der mittlere), **Reserve reicht** (weniger als 2 Punkte: die Reserve allein genügt, der
gelernte Wert kostet nichts, bringt aber wenig), **kaum Unterschied** oder **zu wenig Daten** (weniger als 21 Tage prüfbar). Tage ohne Kilometer
zählen nicht. Beim Auto des Autors deckt die Reserve allein etwa 88 % der Tage, mit dem Gelernten etwa 90 %; am meisten hilft der Verlauf bei der
Abfahrtszeit.

Die Karte des Lernmodus hat eine zweite Grafik: je Tag die Stunden, in denen Plan und Wallbox übereinstimmten (grün), und die Stunden, in denen
sie abwichen (rot).

## Lernmodus

Je Auto hat die Auswahl *Betriebsart* die Stellungen **Aus**, **Lernen** (Standard), **Über evcc** (nur mit evcc-Fahrzeug) und
**Direkt** (siehe oben, erst wenn „Bereit zum Schalten?“ grün ist). Die letzte Wahl bleibt über einen Neustart erhalten. Im Lernmodus **schaltet Plugwhen nichts**. Es berechnet nur für jeden Moment, was es tun *würde*, und schreibt es auf:

- der Sensor **Würde schalten** sagt `laden`, `pausieren` oder `keine Entscheidung`, mit Grund (im geplanten Fenster, wartet auf das nächste
  Fenster, der Plan ist abgearbeitet, das Ziel ist knapp also so viel wie möglich sofort, Ladestand unbekannt, Auto nicht angesteckt, nichts
  nötig), wann sich die Entscheidung voraussichtlich ändert und mit welcher Leistung;
- ein **Protokoll** der letzten Entscheidungen (nur Änderungen werden notiert);
- ein **Vergleich mit der Wirklichkeit** je Tag (60 Tage aufgehoben), wenn du die Entität *lädt gerade* und/oder den *Energiezähler der
  Wallbox* eingetragen haben: wie lange Entscheidung und Wallbox übereinstimmten, wie viele Stunden die Wallbox lud, obwohl Plugwhen
  pausiert hätte, und wie viel Energie in diesen Stunden kam, und umgekehrt. Beispiel: *hätte 3 h pausiert, aber 9 kWh kamen an*.

Unbekanntes ist nie eine Entscheidung: unbekannter Ladestand, Auto nicht angesteckt, nichts zu laden, keine Abfahrt ergeben *keine Entscheidung*,
die Wallbox macht weiter, was sie macht. Ein Ziel, das bis zur Abfahrt nicht erreichbar ist, ergibt `laden` sofort (nie warten, wenn die Zeit knapp ist).

Das ist der Beleg, auf dem die Betriebsart „Direkt“ angeboten wird: erst wenn der Vergleich zeigt, dass die Entscheidungen von Plugwhen
mehrere Tage lang richtig gewesen wären (siehe „Bereit zum Schalten?“). Das Dashboard hat eine Karte *Lernmodus* mit der
Entscheidung, dem Vergleich der letzten 7 Tage und dem Protokoll.

## Nachrichten (0.11.0)

Der Schalter *Nachrichten* am Gerät der Integration (**standardmäßig an**, unabhängig von *Anonyme Daten teilen*) zeigt kurze
Hinweise des Autors auf *Heute*, zum Beispiel zu einer neuen Funktion oder einem bekannten Fehler: höchstens 3, Titel und ein paar
Sätze, nur Text ohne Links, auf Deutsch oder Englisch. Die Karte ist nur da, wenn es einen Hinweis gibt.

- **Was gesendet wird:** nichts. Plugwhen holt eine feste Datei (`https://www.aiwhatelse.eu/nachrichten/v1/nachrichten.json`) mit
  einem einfachen GET, höchstens alle 12 Stunden, im Hintergrund: ohne Parameter, ohne Kennung, ohne Werte, nur `plugwhen` als
  User-Agent. Wie bei jedem Aufruf einer Webseite sieht der Webserver die IP-Adresse deines Anschlusses.
- **Ausgewählt wird bei dir:** In der Datei steht, für welches Produkt, welche Versionen, welche Tage und welche Einrichtung
  (Wallbox, evcc, Hausakku, PV) ein Hinweis gedacht ist; Plugwhen entscheidet in deinem Home Assistant, welche passen. Der Server
  erfährt nichts über deine Einrichtung.
- Ein Hinweis kann eine Anzahl Tage haben: Dann erscheint er höchstens so viele Tage ab dem Tag, an dem du ihn zuerst siehst
  (gemerkt über Neustart, Update und Aus- und Einschalten hinweg).
- **Stört nie:** keine Verbindung, ein Fehler oder eine zu große (über 20 KB) oder zu langsame (10 s) Datei heißt einfach: keine
  Hinweise; Planen und Schalten laufen unverändert weiter. Ein Hinweis, der die Regeln nicht einhält (Link, HTML, Vorlagen-Code,
  zu lang), wird verworfen, nie repariert. Der Text erscheint als reiner Text, nie als Vorlage oder Markdown.
- **Aus:** kein Abruf, die Hinweise sind sofort weg. Attribute `news` und `news_card` am Schalter.

## Anonyme Daten teilen (freiwillig) und Rückmeldung

**Aus, solange du es nicht einschaltest.** Der letzte Schritt der Einrichtung fragt danach, danach der Schalter *Anonyme Daten
teilen* am Gerät der Integration. Solange er an ist, geht an `aiwhatelse.eu`:

| Was | Wann | Inhalt |
|---|---|---|
| Nutzungsstatistik | einmal pro Woche | zufällige Kennung, die jeden Monat wechselt, Versionen, Land und Sprache, grob wie lange Plugwhen schon läuft (0–1, 1–3, 3–6, mehr als 6 Monate), welche Gerätearten und Funktionen genutzt werden, aus welchen Integrationen die Entitäten kommen (z. B. `shelly`); bei einer Wallbox in der Betriebsart *Direkt* ihre Integration, Modell und Firmware, wie viele Befehle sie bekam, der Anteil, der nicht binnen 2 Minuten übernommen wurde, und die Zeit, bis sie den neuen Wert zeigte (Median, 95. Perzentil); ab 0.11.0 die Summe der letzten 7 Tage der Rückgaben des Ladestroms je Grund (z. B. `switch_off`: 3; nur Gründe aus einer festen Liste und Zahlen, ohne Zeitpunkte); ab 0.11.0 der Sonnenanteil des Ladens der letzten 7 Tage als eine von drei groben Klassen (`unter_30`, `30_bis_60`, `ueber_60`; ohne kWh und Zeitpunkte, erst ab 5 kWh gemessener Ladung) |
| Fahrtage | einmal am Tag | je Tag mit mindestens 30 km: Automodell (Hersteller und Modell des Geräts mit dem Ladestand), Akkugröße, Kilometer, Verbrauch je km, mittlere Außentemperatur des Tages, Kilometerstand nur auf 10.000 km genau |
| Ladetage | einmal am Tag | je Tag, an dem nur zu Hause geladen wurde (mindestens 3 kWh und 20 % Ladestand): Automodell, Akkugröße, Wallbox-Energie je voller Ladung, mittlere Außentemperatur, Kilometerstand auf 10.000 km genau. Daraus folgen Ladeverluste und die Alterung des Akkus |
| Standtage | einmal am Tag | je ganzem Tag, an dem das Auto stand und nicht geladen wurde: Automodell, Akkugröße, Abfall des Ladestands in % (auf 0,5 genau), mittlere Außentemperatur. Daraus folgt der Verlust im Stand |

**Nie gesendet:** Namen, Entitäts-IDs, Adressen, Standort, Datum oder Uhrzeit einer Fahrt, Kennwörter, Token. Es wird keine
IP-Adresse gespeichert. Die Fahrtage haben keine Kennung und werden gemischt, sie lassen sich keinem Auto zuordnen und daher
auch nicht löschen. Beim Ausschalten wird das Löschen der Nutzungsstatistik jeder noch gemerkten Kennung angefordert (dieser
und voriger Monat), und Plugwhen vergisst die Flottenwerte. Der Dienst löscht die Nutzungsstatistik ohnehin nach 60 Tagen.

**Wofür:** Verbrauchswerte je Automodell (siehe unten), sehen, welche Geräte gut funktionieren, veröffentlichte
Zusammenfassungen und Zusammenfassungen, die an Forschung oder Partner weitergegeben werden. Immer aus mindestens 10
Installationen, nie einzelne Autos oder Haushalte.

**Was du davon hast:** Solange dein Auto noch keine eigenen Werte hat, rechnet Plugwhen mit dem Verbrauch vieler gleicher Autos
(ab 5 Autos eines Modells, sonst aller Autos), bei Kälte und Wärme. Reihenfolge: eigene Kurve, eigenes Modell, alle Autos,
Startwerte. Das Attribut `fleet` am Sensor *Gelernte Tage* zeigt, was verwendet wird.

**Rückmeldung.** In das Textfeld *Rückmeldung* am Gerät der Integration schreiben und *Rückmeldung senden* drücken, oder die
Aktion `send_feedback` (längere Texte, optional eine Kontaktadresse, mit oder ohne die Übersicht der Einrichtung oben). Sie geht
an den Autor, sonst wird nichts gesendet.

**Fehlerbericht (ab 0.9.1).** Läuft etwas nicht wie erwartet, *Fehlerbericht senden* drücken (ein Text im Feld *Rückmeldung*
geht mit, ist aber nicht nötig). Er enthält je Auto Betriebsart, Ladestand, Ziel, Plan, Entscheidung, die letzten Aktionen an der
Wallbox, wie schnell und verlässlich ihre Einstellungen antworten, ob die Sensoren Werte liefern, und die letzten Warnungen. Namen,
Entitäts-IDs, Adressen und Uhrzeiten sind entfernt. Danach zeigt eine Benachrichtigung genau, was gesendet wurde. Unabhängig von
*Anonyme Daten teilen*.

## Pause und Jetzt laden (0.11.0)

**Wo stehen die Meldungen?** Jede Meldung von Plugwhen (Warnungen, Erinnerungen, Pause, „Ladung fertig“) steht in der Karte *Letzte Hinweise* (die letzten 10) und im Home-Assistant-*Protokoll* (Eintrag „Plugwhen · Auto“), auch wenn du sie am Handy weggewischt hast.

**Die Zeitleiste:** Die Karte *Letzte Hinweise* zeigt sie als senkrechte Zeitleiste, neueste oben: ein farbiger Punkt je Meldung (Vorschau orange, Erinnerung gelb, Sicherheit rot, Ladung fertig grün, Pause blau, Lernmodus und Hinweise grau), die Uhrzeit, der Text auf zwei Zeilen gekürzt und ein Trenner je Tag. *Ladung fertig* zeigt einen kleinen Balken Sonne gegen Netz und eine Pause ihre Dauer, nur wenn die Meldung es sagt. Die vollen Texte sind der Alternativtext der Grafik. Ohne Meldung ist die Karte ausgeblendet. Nach dem Update das Dashboard neu erstellen.


**Gäste oder Party: wie pausiere ich Plugwhen?** Bei *Pause* (Einstellungen im Dashboard) eine Zeit wählen, 1 bis 24 Stunden. Plugwhen
schaltet dann nichts und gibt zurück, was es selbst gesetzt hat; ist evcc eingerichtet, gibt es auch seinen Plan und Ladepunkt-Modus
zurück, und evcc lädt nach seinen eigenen Einstellungen. Die Betriebsart bleibt, der Plan wird nur angezeigt, Erinnerungen ruhen. Am Ende
geht es von selbst wie vorher weiter; *Aus* beendet die Pause früher. Ist der Viertelstunden-Wächter installiert und *Pause mit Wächter
koppeln* an, pausiert der Wächter gleichzeitig (und umgekehrt). Reicht die Pause über den spätesten Ladestart einer Abfahrt, die noch
Energie braucht, bekommst du einmal eine Meldung mit Abfahrt und fehlender Energie (auch bei einer Pause aus dem Wächter): In der Pause
gibt Plugwhen auch den Abfahrtsmodus zurück und prüft nichts, beende sie also früher, wenn das Auto bis dahin geladen sein soll.

**Was macht Jetzt laden?** Der Knopf je Auto lädt sofort mit voller Leistung bis zum Ziel (mindestens die Grenze für mehrere Tage oder
das höhere Ziel des Plans) oder bis du absteckst, danach plant Plugwhen wieder wie vorher. Das geht in den Betriebsarten *Direkt* und
*Über evcc*; in *Lernen* und *Aus* schaltet Plugwhen nicht und sagt das nur. Mit *Meldung: Ladung fertig* bekommst du nach jeder Ladung
eine Meldung mit Energie, Sonnenanteil und Akku.

## Die neuen Funktionen seit 0.10.2 im Überblick: wann jede wirkt und wie man sie abschaltet

Alles hier steht in den noch unveröffentlichten Versionen 0.10.3 und 0.11.0 (siehe [Änderungsprotokoll](../CHANGELOG.md)). Die
Einzelheiten jeder Funktion stehen in den Abschnitten davor; dieser Abschnitt beantwortet je Funktion drei Fragen: in welcher
Betriebsart wirkt sie, was tut sie nie, und wie schaltest du sie ab. Kurze Fragen und Antworten: [Häufige Fragen](HAEUFIGE_FRAGEN.md).

**Die Grundregel.** Nur die Betriebsarten *Direkt* und *Über evcc* schalten überhaupt etwas, und *Über evcc* schreibt nur in evcc. In
*Lernen* und *Aus* schaltet Plugwhen nie etwas; es gibt zurück, was es selbst gesetzt hat. Aber **Plan und Anzeige werden in jeder
Betriebsart gerechnet** (Direkt, Über evcc, Lernen, Aus): Die Regeln, die nur die Zahlen ändern, gelten überall. Die Regeln, die die
Wallbox schalten müssen (und ihre Zeilen auf *Heute*), gehören zu *Direkt*.

| Funktion | Direkt | Über evcc | Lernen / Aus | Abschalten |
|---|---|---|---|---|
| Sonne zählt nur, wenn nutzbar; Plan folgt der Steckgewohnheit; Auffüllen bei einer Fahrt; Wochenend-Frist; Frist des Volladens | ja | ja (evcc bekommt Ziel und Abfahrt wie bisher) | geplant und angezeigt, nichts geschaltet | kein Schalter (siehe unten) |
| Sonnenladeplan (Grafik, Ansicht *Woche*) | ja | ja, mit der Zeile „evcc lädt nach seinem eigenen Plan“ | ja | kein Schalter; ohne Solarprognose gibt es ihn nicht |
| Start/Stopp- und Schalter-Wallbox planen keine Sonne | ja | nein (Plan wie bisher) | nein (Plan wie bisher) | keine Einstellung: eine Eigenschaft der Wallbox |
| Mischbetrieb (Wallbox mit Abfahrtsmodus) | ja, Schalter *Mischbetrieb*, standardmäßig an | nein | nein | Schalter *Mischbetrieb* aus |
| Ruhiges und sicheres Schalten, Sicherheitsnetz (Moduswechsel, Start/Stopp, Schalter) | ja | nein | nein | kein Schalter |
| Startvorhalt bei erwarteter Drosselung | ja | nein (evcc plant selbst) | nein (angezeigt als „nicht benutzt“) | kein eigener Schalter (siehe unten) |
| Ladestrom zur Planung | ja, Schalter standardmäßig **aus** | nein | nein, wird zurückgegeben | Schalter *Ladestrom zur Planung* aus |
| Mit dem längsten Tag planen (gelernte Tage) | ja | ja (das Ziel für evcc) | geplant und angezeigt | Schalter *Mit dem längsten Tag planen* aus: dann der übliche Tag (standardmäßig an); Kalenderfahrten behalten ihre Reichweite |
| Sonnenladen: Sonne plus Mindeststrom | ja, Auswahl standardmäßig *Nur Sonne* | nur ein Hinweis in *Plan für evcc* | nein | Auswahl *Sonnenladen* auf *Nur Sonne* |
| Generische Wallbox (Schalter an/aus) | ja | nein | nein | *Direkt* nicht wählen; oder die Felder *Wallbox-Schalter* / *Ladestrom* leeren |
| Wallbox mit Dienst-Steuerung (experimentell) | ja | nein | nein | *Direkt* nicht wählen; oder das Feld *Wallbox-Dienst für den Ladestrom* leeren |
| Jetzt laden | ja | ja (evcc-Modus `now`) | nur ein Hinweis | den Knopf nicht drücken |
| Pause | alle Betriebsarten: nichts wird geschaltet, was Plugwhen gesetzt hat, wird zurückgegeben | evcc-Plan und -Modus werden zurückgegeben | nichts zurückzugeben | Auswahl *Pause* auf *Aus* |
| Meldung: Ladung fertig | ja | ja | ja | Schalter *Meldung: Ladung fertig* (standardmäßig aus) |
| Kosten in € | alle Betriebsarten (aus dem lokalen Ladeprotokoll) | ja (evccs Sitzungskosten werden nicht gelesen) | ja | *Strompreis je kWh* leer lassen |
| evcc-Hinweise (Ladepunkt *Aus*, Ladegrenze, evccs geplanter Start) | nur gelesen | ja | ja, wenn evcc eingerichtet ist | es wird nichts geschrieben, nichts abzuschalten |

**Welche Funktionen keinen Schalter haben.** *Ehrlich gesagt: bei dreien gibt es keinen.* (B) Die Sonne zählt nur, wenn das Auto sie
nutzen kann, (C) das Auffüllen bei einer Fahrt und (L1) der Plan bis zur nächsten Abfahrt, der der Steckgewohnheit folgt, sind
Korrekturen der Planung selbst, keine Wahlmöglichkeiten. Der einzige Hebel: Mit *Für so viele Tage auf einmal laden* auf **1**
gibt es den Plan für mehrere Tage nicht, Regel B und Regel C haben dann nichts, worauf sie wirken; Regel L1 bleibt (sie betrifft den
Plan bis zur nächsten Abfahrt). Auch die Wochenend-Frist und die Frist des Volladens haben keinen eigenen Schalter: Ohne Solarprognose
tun sie nichts; die Frist des Volladens und ihr Sonnenbonus verschwinden mit dem Schalter *Einmal pro Woche voll laden* aus. Der Startvorhalt hat
keinen eigenen Schalter: Er entfällt, wenn der Wächter nicht gewählt, nicht *aktiv* oder pausiert ist oder sein Schalter *Vorausschauend
drosseln* (im Wächter) aus ist.

**Was jede Funktion nie tut.**

- *Ladestrom zur Planung* hebt nie einen Strom an (auch keinen, den ein Mensch oder der Wächter gesenkt hat), beginnt nie eine Ladung
  unter dem Maximalstrom, wirkt nie im Sonnenmodus oder im Abfahrtsmodus, schreibt nie in *Über evcc*, *Lernen*, *Aus* oder in einer
  Pause und nie an einer Wallbox, die zwei Autos nutzen. Es schreibt nur in Netz-Viertelstunden (oder zwischen Start und Stopp).
- *Mischbetrieb* schaltet nie zurück aus dem Abfahrtsmodus, wenn das Sicherheitsnetz für eine Abfahrt begonnen hat (bis zur Abfahrt
  oder zum Abstecken), schaltet höchstens alle 10 Minuten (von Netz zurück auf Sonne 30 Minuten) und berührt nie eine Wallbox für zwei Autos.
- *Startvorhalt* schreibt nichts außer der früheren Abfahrtszeit; die Energie bleibt gleich, die Wallbox hört von selbst auf. Keine Meldung.
- *Wochenend-Frist* und *Frist des Volladens* verzögern nie eine Fahrt: Eine Fahrt am Wochenende geht vor, ein Plan, der das Ziel
  verfehlen würde, fällt auf den normalen Plan zurück.
- *Sonne plus Mindeststrom* schaltet nie unter den Mindeststrom, der wirklich an der Wallbox steht, nie, wo die Prognose gerade unter
  1 kW liegt, nie an einer Wallbox für zwei Autos und ändert nie einen evcc-Ladepunkt.
- *Generische Wallbox* stoppt nicht mit 0 A (nicht gebaut) und hat keine eigene Sonne: im Plan nur Netz.
- *Jetzt laden*, *Pause* und die Meldungen laden oder melden in *Lernen* und *Aus* nie (stattdessen ein Hinweis).
- *Kosten* lesen nie evccs Sitzungskosten und zeigen nie Kosten ohne Strompreis.

**Die Betriebsarten Lernen und Aus im Einzelnen.** *Lernen* und *Aus* schalten nichts und geben alles zurück, was Plugwhen gesetzt hat
(Wallbox-Modi, Start/Stopp, den Schalter, den Strom; Next-Trip-Werte bleiben so auf der Wallbox, wie sie geschrieben wurden; evcc-Plan und -Modus). Plan,
*Bereit zum Schalten?*, Sonnenladeplan, die Fristen für Wochenende und Volladen, die Kosten und die Vorausschau werden trotzdem mit den
neuen Regeln gerechnet, die Karte *Heute* und der Plan zeigen also, was Plugwhen planen würde. Der eine Unterschied bei der Planung: Eine
Wallbox mit *nur Start/Stopp* oder einem Schalter plant **nur in Direkt keine Sonne**; in den anderen Betriebsarten zählt der Plan
die Sonne wie bisher (so entscheidet es der Code: die Regel gilt nur in der Betriebsart *Direkt*). Die Schalt-Zeilen („Netz in Default ab 02:15“,
„Sicherheitsnetz Start ab 04:00“, der Startvorhalt) werden nur in *Direkt* angezeigt; in *Lernen* sagt der Sensor *Würde schalten*, was
Plugwhen entscheiden würde.

**Ladestrom zur Planung genau (die Frage, die am häufigsten kommt).**

- *Wann:* nur in *Direkt*, nur mit dem Schalter an und nur, solange Plugwhen die Wallbox selbst aus dem Netz laden lässt: *Moduswechsel*
  in Netz-Viertelstunden, *nur Start/Stopp* und ein Schalter zwischen Start und Stopp (Strom vor dem Einschalten gesetzt, nach dem Ausschalten
  zurück), eine Wallbox mit Abfahrtsmodus nur in den Netz-Viertelstunden des Mischbetriebs (Default). Nie im Sonnenmodus und nie im Abfahrtsmodus.
- *Was gerechnet wird:* A = geplante kW · 1000 / (230 V · Phasen), abgerundet, mindestens 6 A, höchstens das Maximum. Bis 0,5 kW unter
  der vollen Leistung zählt als volle Leistung (nichts wird geschrieben). Die Phasen kommen vom Phasen-Sensor der Wallbox, sonst aus der
  Leistung des Autos und dem Maximum der Wallbox; bei einer Liste gilt der nächstkleinere Eintrag. Beispiel dreiphasig: 7,4 kW ergeben 10 A (6,9 kW).
- *Hebt nie an:* Plugwhen senkt nur. Es beginnt nie unter dem Maximalstrom (ein niedrigerer Wert ist der des Wächters oder deiner, und der
  Wächter würde Plugwhens Wert für sein Original halten) und hebt nie einen Wert an, den jemand anders gesenkt hat. Der eigene Wert darf wieder steigen, nie über das Original.
- *Handänderung:* Ein Wert, der nicht der von Plugwhen geschriebene ist, gilt als fremd, wenn er nach den 120 Sekunden gesehen wird, die ein
  geschriebener Wert zum Erscheinen brauchen darf, oder wenn der geschriebene Wert vorher schon gesehen wurde: Ab dann lässt Plugwhen die Finger davon
  bis zum Fensterende. Die 120-Sekunden-Wartezeit entscheidet nur, ob ein neuer Wert schon sichtbar oder noch unterwegs ist.
- *Der Wächter hat das letzte Wort:* Drosselt der Wächter dieselbe Strom-Einstellung, gilt jederzeit sein Wert. Plugwhen gibt am Fensterende zurück,
  und solange der Wert noch niedriger ist, weil der Wächter drosselt, wartet es bis zu 6 Stunden, bis der Wächter freigibt, und stellt dann sein
  eigenes Original wieder her (so behält der Wächter Plugwhens gesenkten Wert nie als sein „Original“). Hebt jemand den Strom in der Zeit an, bleibt dieser Wert.
- *Rückgabe:* am Fensterende, bei einer Pause, bei *Lernen*, *Aus*, *Über evcc*, beim Abstecken und bei *Jetzt laden* (zuerst der Strom, dann volle
  Leistung), aber nur solange der Wert noch der von Plugwhen ist. Nach einem Neustart nur mit dem gespeicherten Eintrag.
- *Welche Entität:* Eine Strom-Einstellung, die der Wächter regelt, gewinnt; sonst die am Gerät der Wallbox gefundene; das Feld *Ladestrom* des
  Autos gewinnt vor beiden. Bei **mehreren Kandidaten** und ohne Wächter zeigt Plugwhen sie an, **schreibt aber nichts** (*Bereit zum
  Schalten?* sagt es).
- *Annahmen, am Auto zu prüfen (nicht belegt):* ob die Phasen der Wallbox bei kleinen Strömen automatisch umschalten (die Leistung ist dann
  niedriger als geplant; der nächste Lauf plant den Rest neu) und wie sich der Wächter verhält, wenn Plugwhen vor seinem ersten Eingriff senkt.

**Annahmen am Wattpilot, am Auto zu prüfen (nicht belegt).** Dass der Wattpilot in *Eco* und in *Next Trip* mit dem Überschuss der Sonne von
selbst lädt (die Anleitung sagt für Next Trip „die Wallbox nutzt weiterhin zuerst die Sonne“: Das ist das dokumentierte Verhalten der Wallbox, nichts,
was Plugwhen misst). Dass er die Next-Trip-Energie nach einem Teil der Ladung in *Default* weiterzählt. Dass das Umschalten Eco, Next Trip, Eco die
Sitzung nicht neu beginnt. Bis das geprüft ist, erreicht Plugwhen das Ziel über das Sicherheitsnetz (Abfahrtsmodus ab dem spätesten Start), nicht über diese Annahmen.

**Pause, Jetzt laden und *Ladung fertig* in ein paar Worten mehr.**

- *Pause* (Auswahl, aus / 1 / 2 / 4 / 8 / 24 Stunden; die Pause bleibt über einen Neustart erhalten und liegt im Speicher von Plugwhen, nicht in der
  Auswahl). Solange sie läuft: Es wird nichts geschaltet, Plugwhen gibt zurück, was es gesetzt hat (auch evcc-Plan und Ladepunkt-Modus, nur wenn evcc
  eingerichtet ist), der Startvorhalt ist 0, die Sicherheitsprüfung ruht, Erinnerungen und Meldungen ruhen, eine noch ausstehende Meldung *Ladung
  fertig* entfällt, Planen und Dashboard laufen weiter. Beenden: die Zeit läuft ab (eine Meldung dort, wo sie eingegeben wurde) oder *Aus*. Mit dem
  Viertelstunden-Wächter und *Pause mit Wächter koppeln* an gewinnt die zuletzt gesetzte, die andere Seite folgt lesend über `pause_until`, `pause_set_at`, `pause_source`.
- *Jetzt laden* (Knopf je Auto): volle Leistung bis zum Ziel (mindestens die Grenze für mehrere Tage, Standard 80 %, oder das höhere Ziel des Plans)
  oder bis zum Abstecken; der Wächter begrenzt weiter die Spitze. In einer Pause tut er nichts außer einem Hinweis.
- *Ladung fertig* (Schalter, standardmäßig aus): eine Meldung je beendeter Ladung über die Meldedienste des Autos (ohne Meldedienste keine), mit
  Energie, dem Sonnenanteil nur wenn gemessen und dem Akku nur wenn bekannt.

**Nach dem Update:** das Dashboard neu erstellen (*Dashboard erstellen*), damit alle neuen Karten und Zeilen da sind.

## Zurück auf 0.10.2 oder Plugwhen entfernen

0.10.2 kennt einiges nicht, was 0.11.0 an der Wallbox stellt, vor allem einen mit *Ladestrom zur Planung* gesenkten Ladestrom. Deshalb
**vor** dem Zurückgehen auf 0.10.2 (oder dem Entfernen):

1. Bei jedem Auto die Betriebsart *Lernen* wählen und einen Lauf (5 Minuten) warten. Das gibt alles zurück, was Plugwhen gestellt hat:
   Modus der Wallbox, Start/Stopp, Schalter und Ladestrom. Drosselt der Wächter noch, kommt der Ladestrom erst zurück, wenn er
   loslässt; prüf also den Strom an der Wallbox.
2. Dann im Marketplace 0.10.2 installieren (oder die Integration entfernen) und Home Assistant neu starten.
3. Nach dem Zurückgehen **das Dashboard neu erstellen** (*Dashboard erstellen*): Die neuen Entitäten von 0.11.0 bleiben als nicht
   verfügbar zurück.

Das Entfernen der Integration gibt einen gesenkten Ladestrom auch von selbst einmal zurück, aber nur, wo das sicher ist (die Wallbox
zeigt noch Plugwhens eigenen Wert und der Wächter drosselt sie nicht); Neuladen, Neustart oder Update schalten dafür nie etwas. Was
0.10.2 aus den Speichern verwirft: die Ladekurve, das Gedächtnis der Nachrichten (ein Hinweis, der einige Tage erscheint, beginnt von
vorn) und die gelernte wirksame Kapazität (wird neu gelernt). Deine Einstellungen, Autos und gelernten Tage bleiben.

## Grenzen

Gesteuert wird nur in den Betriebsarten „Über evcc“ und „Direkt“; im Standard „Lernen“ schaltet Plugwhen nichts. Der Plan beruht auf Gewohnheiten und Prognosen, er ist keine
Garantie. Schnellladen unterwegs wird nicht geplant, nur erkannt (der Ladestand steigt, ohne dass der Wallbox-Zähler zählt).
