# Entwurf: Dashboard „Heute“ und „Woche“ (0.10.2)

Nur Darstellung. Planung, Koordinator, Meldungen, Direktsteuerung und Dienste bleiben unverändert; keine neuen Entitäten
(28 je Auto im Installationstest). Neu sind reine Anzeige-Attribute am bestehenden Sensor `sensor.<auto>_ladeplan` und
Anzeige-Schlüssel je Zeile im Attribut `horizon.days` (`km`, `km_high`, `soc_start_pct`, `soc_after_pct`, `range_km`),
die nur Werte ausgeben, die die Vorausschau ohnehin rechnet. Farben, Formen und Bausteine: `docs/DESIGN_DASHBOARD.md`,
`custom_components/plugwhen/ui_bausteine.py`.

Neue Attribute (alle nicht aufgezeichnet, `_unrecorded_attributes`):

| Sensor (Schlüssel) | Attribute |
|---|---|
| Ladeplan (`charge_plan`) | `today`, `fill_chart`, `way_chart`, `week_chart`, `fill_alt`, `way_alt`, `week_alt` |
| Bereit zum Schalten (`switch_ready`) | `chart`, `chart_alt` |
| Sonnenanteil Laden (`sun_share`) | `chart`, `chart_alt` |

## Grundsätze

- **Kernaussage „bereit zur Abfahrt“:** oben steht, was heute zu tun ist (anstecken, angesteckt lassen, nichts tun), daneben
  der Ladestand und ob das Auto für die nächste Abfahrt bereit ist.
- **Grafik statt Tabelle:** Zahlen als Balken, Zeitstrahl, Tageszeilen und Zeit-Chips (SVG wie `charts.py`), dazu wenige große
  Kennzahlen. Im Dashboard bleibt keine Markdown-Tabelle (Einstellungen sind Kacheln, Quellen eine Liste mit Statuszeichen).
- **Fehlt eine Angabe, fehlt das Element:** kein „None“, kein Fehler. Jede Karte wartet wie bisher auf ihre Sensoren
  (`_wait_for_sensors`), jedes Attribut wird mit `.get` gelesen.
- **Hell und dunkel:** Texte in Markdown-Karten kommen aus dem Theme (Schrift und Farbe). SVG-Grafiken werden als Bild
  (data-URI) eingebunden und können keine Theme-Variablen lesen; sie nutzen deshalb wie `charts.py` Mitteltöne, die auf
  hellem und dunklem Grund lesbar sind (geprüft: Grau `#8a94a6`, Blau `#5b8def`, Sonne `#f2b632`, Netz erdbraun `#a1887f`, erfüllt `#43a047`). Orange lag
  zu nah an Gelb, ein Blau-Grau zu nah am Akku-Blau; Erdbraun ist von beiden klar getrennt.
- **Handy:** Grafiken 400 px breit (viewBox), Texte werden nach geschätzter Breite gekürzt, damit nichts überläuft.
- **Barrierefreiheit:** jede neue Grafik hat einen Alternativtext mit den wichtigen Zahlen (Markdown `![Text](...)`) und
  ein `<title>` im SVG; die Kernaussage steht zusätzlich als Text in der Karte.
- **Zweisprachig:** Texte der Karten in `dashboard.TEXT`, Texte in Grafiken und Empfehlung in `heute.T` (de/en), wie
  `charts.T`. Die Sprache ist die von Home Assistant.

## A) Reiter „Heute“ (Pfad `plugwhen`, wie bisher die Übersicht)

### 1. Karte „Was heute zu tun ist“

| Teil | Inhalt | Quelle |
|---|---|---|
| Überschrift | z. B. „Heute nicht anstecken – Dienstagnacht laden“, „Heute anstecken – lädt ab 22:40“, „Angesteckt lassen – lädt ab 22:40“, „Kein Laden nötig – reicht bis Do“ | `ladeplan.today.title` (neu, aus Plan-Fenstern, `horizon.first_need`, `readiness`, `evening_before`, `plugged`) |
| Satz darunter | „Mo ca. **27 km** (an langen Tagen bis 46), abends noch **47 %**. Für **Mi 06:00** fehlen **12,4 kWh**. Heute keine Sonne fürs Auto.“ | `horizon.days` (km, Ladestand nach der Fahrt), `first_need`, `sun_windows` |
| rechts | **59 %**, 190 km, „✓ bereit für Mi 06:00“ bzw. der Zustand von *Bereit zur Abfahrt* | `need_charge.soc`, `today.range_km` (= Ladestand × Akku ÷ Verbrauch), Sensor `readiness` |
| Steuerung | „evcc lädt nach diesem Plan“, „Die Wallbox entscheidet selbst (Abfahrtsmodus)“, „Nur Empfehlung“; dazu der Sicherheitsstatus „Sofort laden aktiv“ | `evcc_plan.written`, `wallbox_decides`, `executed`, `switch_ready.safety_check` |

Regeln der Überschrift (nur Anzeige, keine Entscheidung):
1. Ladestand unbekannt → keine Karte.
2. Warnung aktiv (`plug_in`, `low`, `too_late`, `not_reachable`), Laden am Vorabend, oder das erste Plan-Fenster bzw. der späteste
   Start beginnt vor morgen 12 Uhr → „Heute anstecken“ (angesteckt: „Angesteckt lassen“).
3. Sonst gibt es ein späteres Laden → „Heute nicht anstecken – <Tag/Nacht> laden“ (mit Sonne: „… mit Sonne laden“).
4. Sonst → „Kein Laden nötig – reicht bis <Tag>“.

### 2. Balken „Ladestand bis zum Ziel“

Eine Pille: Blau = im Akku, Gelb = was die Sonne laut Plan beiträgt, Erdbraun = Rest aus dem Netz, Dreieck über dem Balken =
Ziel. Beschriftung „im Akku 59 % · Sonne +5 · Netz +25 · Ziel ▾ 90 %“. Quelle: `soc`, `need.target_soc`, Plan
`available_kwh`, Ladewirkungsgrad, Akkugröße (beides kennt der Sensor schon).

### 3. Zeitstrahl „Der Weg bis zur Abfahrt <Tag Uhrzeit>“

Zeilen in zeitlicher Reihenfolge, nur wenn Daten da sind:

| Zeile | links | Mitte | rechts | Quelle |
|---|---|---|---|---|
| Jetzt | Uhrzeit | angesteckt / nicht angesteckt, Reichweite | Ladestand | `plugged`, `soc` |
| Sonne | Fenster von–bis | „Sonne fürs Auto 8 kWh“ / „Sonne, aber nichts zu laden“ | kWh | `horizon.sun_windows` |
| je Fahrtag | Tag, Abfahrt | „Fahrt ca. 27 km“, „an langen Tagen bis 46 km · 6,1 kWh“ | Ladestand am Abend | `horizon.days` (neu: `km`, `km_high`, `soc_after_pct`) |
| Laden | Beginn, Ende | „34,7 kWh ins Auto“, „39,9 kWh aus der Wallbox“, Balken Auto/Verlust, „5,2 kWh Verlust (13 %, gemessen/geschätzt)“ | → Ziel % | Plan-Fenster (`windows`) oder `latest_start_pref`; Wirkungsgrad `efficiency`, `efficiency_learned` |
| Abfahrt | Tag Uhrzeit | „bereit mit 90 %“, Reichweite | Ladestand | `horizon.days.soc_start_pct` bzw. Ziel |

Ende: die erste Abfahrt mit Ladebedarf, sonst die letzte Abfahrt der nächsten drei Tage. Höchstens fünf Fahrtage.

## B) Reiter „Woche“ (Pfad `woche`, neu)

Eine Grafik, je Tag eine Zeile, kein Tabellenraster:

- **Kopf:** „Die Woche bis Sa 28.11.“ und vier Kennzahlen: km erwartet, kWh Verbrauch, Ladungen (mit kWh aus der Wallbox),
  Sonnenanteil der geplanten Ladungen.
- **Tageszeile:** Tag und Datum (heute mit Markierung links), km (und „lang bis 46“), ein Hantel-Balken *Ladestand früh →
  abend* (zwei Punkte, verbunden), gestrichelte Linie = Grenze für mehrere Tage, kWh Verbrauch, Quelle als kleine Marke
  (Sonne, vorgeladen, Netz, Akku).
- **Ladezeile** zwischen den Tagen, umrandet: „Laden Di 22:40–02:17“ (aus den Plan-Fenstern, sonst „spätestens ab“), Pfeil
  von Ladestand vorher zu nachher, kWh ins Auto / aus der Wallbox, Verlust. Darunter **Zeit-Chips** (die früheren Spalten der
  Tabelle *Wochenvorschau*): Stecker „anstecken ab Mo 17:30“ (`window_start`, ab dann ist das Auto zu Hause), Blitz
  „Wallbox Di 06:20“ (`wallbox_start`, Abfahrtsmodus) und, wenn beides lädt, „Sonne 2,0 · Netz 6,4“. Jeder Chip nur mit
  Daten; passt einer am Handy nicht mehr in die Zeile, fehlt er in der Grafik und steht nur im Alternativtext.
- **Abfahrtszeit** klein neben dem Wochentag (erste Abfahrt des Tages; früher Spalte „Abfahrt“).
- **Entschieden:** Chips in der Ladezeile statt einer eigenen Abfahrtsgrafik. Die Zeiten gehören zu genau einer Ladung; eine
  zweite Grafik mit Zeitachse je Tag wiederholte Tag, Ladestand und kWh und wäre am Handy doppelt so lang.
- **Legende** unter der Grafik, darunter als Text (Theme) die Zeile **Grundlagen**: Fahrprofil aus N Tagen, Verbrauch
  kWh/100 km (gelernt/Flotte/Vorgabe, bei °C), Ladeverlust (gemessen/geschätzt), Sonnenprognose × Faktor, Abzug fürs Haus,
  Grenze für mehrere Tage.

### Bewusst weggelassen (keine Daten in den Attributen)

- **Kosten in Euro** und **Preis je 100 km**: Strompreis gibt es noch nicht.
- **Wetter-Symbol und Temperatur je Tag**: nur die Temperatur der nächsten Abfahrt liegt vor (steht bei „Grundlagen“).
- **PV-Ertrag je Tag**: die Prognose liegt nur als Sonnenfenster der Zeiten vor, in denen das Auto zu Hause ist; als
  Tagesertrag wäre das falsch.
- **Hausakku** (Ladestand, Reserve, „Hausakku nimmt die Sonne“): Plugwhen kennt keinen Hausakku, nur den „Abzug fürs Haus“.
- **Urlaub**: gibt es noch nicht.

## C) Neue Reiterstruktur

Pfade bleiben (`plugwhen`, `lernen`, `details`), `woche` kommt dazu. Der Wächter-Hinweis bleibt am Ende von „Heute“.

| Karte (alt) | Reiter alt | Reiter neu | Darstellung vorher → jetzt |
|---|---|---|---|
| – | – | Heute (oben) | neu: Was heute zu tun ist, Ladestand-Balken, Zeitstrahl |
| Nächste Abfahrt (3 Kacheln, Statuszeile) | Übersicht | Heute | unverändert (Kacheln + kurze Zeile) |
| Ladeplan (Grafik) | Übersicht | Heute | Grafik wie bisher |
| Letzte Hinweise | Übersicht | Heute | Liste wie bisher (Text ist Text) |
| Bereit zum Schalten? | Übersicht | Heute (unten) | Häkchenliste → Fortschrittsbalken je Prüfung mit Ziel-Marke, erfüllt ✓, offen gestrichelter Ring (SVG, Zahlen im Alternativtext); die Textzeilen nur noch ohne Grafik (älterer Stand) |
| – | – | Woche (oben) | neu: Tageszeilen, Grundlagen |
| Eingetragene Fahrten | Übersicht | Woche | Liste wie bisher, Hilfetext kürzer |
| Die nächsten Abfahrten (Grafik, Tabelle, Text) | Übersicht | Woche | Grafik + Text; die Tabelle *Wochenvorschau* ist weg: Abfahrt neben dem Wochentag, Anstecken ab und Wallbox-Start als Zeit-Chips, Sonne/Netz als Chip und Marke in der Wochengrafik, Vorladen mit Sonne im Text; ohne Vorschau ein kurzer Satz |
| Plan für evcc | Übersicht | Details (Gruppe Steuerung) | Text wie bisher (Zeitstrahl offen, siehe unten) |
| Lernmodus, Bringt das Lernen?, Wann laden Sie?, Steckzeiten | Lernen | Lernen | Grafiken wie bisher |
| Sonne und gelernte Werte | Details | Lernen | Grafik + Zeile |
| Einstellungen | Details | Details (oben) | Kacheln (Einstellungen sind Bedienelemente) |
| Sonnenanteil beim Laden | Details | Details | Tabelle → gestapelte Balken Sonne/Netz je Zeitraum (letzte Ladung, 7, 30 Tage) mit „X % Sonne“, Zahlen im Alternativtext; die Sonnenfenster Prognose/Messung bleiben als Text; keine Tabelle mehr |
| Potenzial | Details | Details | Balken wie bisher |
| Woher die Daten kommen | Details | Details (unten) | Tabelle → Liste mit Statuszeichen je Quelle (✓ Sensor/evcc/Kalender, ⓘ gelernt/Empfehlung, ⚠ nicht bekannt, ✕ evcc antwortet nicht); Entitätsnamen bleiben vollständiger Text |
| Rückmeldung, Daten teilen | Details | Details (ganz unten) | wie bisher |

### Noch offen (nicht in 0.10.2)

- **Plan für evcc als Zeitstrahl:** der Baustein `zeitstrahl` passt, die Karte ist aber an `evcc_plan` gebunden, dessen
  Attribute je evcc-Fassung anders aussehen; dafür braucht es eigene Tests mit echten evcc-Ständen.
- **Quellen mit Ampel „frisch/alt“:** die Liste zeigt, woher ein Wert kommt (✓ ⓘ ⚠ ✕). Ob ein Sensor gerade frisch oder
  veraltet ist, rechnet heute niemand; das wäre Logik, keine Darstellung.
- **Lernstand als Fortschrittsbalken:** die Karten im Reiter Lernen sind schon Grafiken (`charts.py`); umgestellt wurde nur
  „Bereit zum Schalten“, das bisher eine Häkchenliste war.

## Worin sich unsere Karten bewusst von der Vorlage unterscheiden

Die Idee (Empfehlung oben, Zeitleiste, Woche mit Tageszeilen) stammt aus einer fremden Ansicht; nichts davon ist
übernommen, weder Code noch Grafik noch Text.

- **Kernaussage** ist „bereit zur Abfahrt“ mit dem Zustand unseres Sensors und der Steuerung (evcc, Wallbox-Abfahrtsmodus,
  Sicherheitsprüfung), nicht nur eine Empfehlung.
- **Eigene Wörter:** „Was heute zu tun ist“, „anstecken“, „Der Weg bis zur Abfahrt“, „im Akku / Sonne / Netz / Ziel“,
  „Die Woche bis …“, „Grundlagen“ (unser Begriff ist alt: Statuszeile „Grundlage“).
- **Eigene Formen und Farben:** Ladestand als glatte Pille in Blau, Sonne gelb, Netz erdbraun (siehe `DESIGN_DASHBOARD.md`), Ziel als Dreieck über dem Balken statt Strich; kein Streifen- oder Schraffurmuster, kein Grün/Rosa.
  Zeitstrahl mit abgerundeten Quadraten als Marken, Ladestand rechts als Kapsel. Woche als Hantel (früh → abend) statt
  gefülltem Balken, Grenze gestrichelt.
- **Eigener Schwerpunkt:** Sonnenanteil der Ladungen, gemessener statt angenommener Ladeverlust, Steuerung über evcc oder
  den Abfahrtsmodus der Wallbox, Sicherheitsprüfung.
- **Andere Reihenfolge:** Kennzahlen der Woche in eigener Auswahl (Sonnenanteil statt Kosten), Quelle als Marke unter den
  kWh, Ladezeile mit Pfeil vorher → nachher.

## Tests

- `tests/test_heute.py`: Empfehlung (alle Fälle, DE/EN, fehlende Teile), SVGs gültig (XML-Parser) mit vollen, teilweise
  fehlenden und leeren Daten, Breite ≤ 400, keine „None“.
- `tests/test_dashboard.py`: neue Reiter und Pfade, neue Karten rendern strikt (StrictUndefined) mit vollen, fehlenden und
  `unavailable`-Daten, DE/EN; alle Karten bleiben erreichbar.
- `tests/test_horizon.py`: die neuen Anzeige-Schlüssel, alte Werte unverändert.
- `tests/test_unrecorded.py`: die neuen Grafik-Attribute landen nicht in der Datenbank.
