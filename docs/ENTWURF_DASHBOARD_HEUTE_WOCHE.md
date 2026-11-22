# Entwurf: Dashboard „Heute“ und „Woche“ (0.10.2)

Nur Darstellung. Planung, Koordinator, Meldungen, Direktsteuerung und Dienste bleiben unverändert; keine neuen Entitäten
(28 je Auto im Installationstest). Neu sind reine Anzeige-Attribute am bestehenden Sensor `sensor.<auto>_ladeplan` und
Anzeige-Schlüssel je Zeile im Attribut `horizon.days` (`km`, `km_high`, `soc_start_pct`, `soc_after_pct`, `range_km`),
die nur Werte ausgeben, die die Vorausschau ohnehin rechnet. Farben, Formen und Bausteine: `docs/DESIGN_DASHBOARD.md`,
`custom_components/plugwhen/ui_bausteine.py`.

**Korrektur 22.11.2026 – Vorausschau nach der Regel des echten Plans:** `horizon_plan` lud bisher jede Abfahrt für sich
(jeden Tag ein wenig) und kannte „Tage auf einmal laden“ (`days_ahead`) und die „Grenze für mehrere Tage“ (`daily_cap_soc`)
nicht. Jetzt bekommt sie beide Einstellungen und rechnet je Fenster mit derselben Funktion wie der echte Plan
(`voraus.look_ahead`): Laden beginnt erst unter dem Bedarf der Fahrt und füllt dann auf die Fahrten der nächsten Tage auf,
höchstens bis zur Grenze; der Ladestand wird von Tag zu Tag weitergetragen. Ohne die Einstellungen (`days=None`) wie bisher.
Woche, Empfehlung, Zeitstrahl, Kopfzahlen und der Tipp folgen damit dem echten Plan.
Die Sonne zählt wie im echten Plan (`voraus.sun_windows_kwh` × `SUN_TRUST` 0,7, mit `plug_share`, aus der Verfügbarkeit
`avail`, also mit Solarfaktor und Abzug fürs Haus): Ein Fenster ohne Ladung nach der Regel lädt die eingeplante Sonne bis zur
Grenze (Zeile mit Quelle Sonne, ohne „spätestens ab“, zählt nicht als `first_need`); in einem Fenster mit Ladung deckt die
Sonne im Fenster zuerst, das Netz den Rest. Jenseits der Prognose keine Sonne.

Neue Attribute (alle nicht aufgezeichnet, `_unrecorded_attributes`):

| Sensor (Schlüssel) | Attribute |
|---|---|
| Ladeplan (`charge_plan`) | `today`, `fill_chart`, `way_chart`, `week_chart`, `fill_alt`, `way_alt`, `week_alt`, `next_chart`, `next_alt` |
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

## C) Neue Reiterstruktur: drei Reiter, nicht überladen

Drei Reiter: **Heute** (`plugwhen`, wie bisher), **Woche** (`woche`), **Einstellungen** (`einstellungen`, fasst die früheren
Reiter Lernen und Details zusammen). Die Pfade `lernen` und `details` gibt es nicht mehr; nichts im Code, in der
Wächter-Karte oder im Installationstest verlinkt auf sie (geprüft), ein Lesezeichen darauf führt nach „Dashboard neu
erstellen“ auf die erste Seite. Auf „Heute“ steht nur, was jetzt zählt; Doppeltes ist zusammengelegt.

**Karten je Reiter** (ohne Überschriften, ein Auto mit Kalender, Rückmeldung eingerichtet; `build_views` gezählt):

| Reiter vorher | Abschnitte / Karten | Reiter nachher | Abschnitte / Karten |
|---|---|---|---|
| Heute | 4 / 13 | Heute | 2 / 4 |
| Woche | 3 / 7 | Woche | 2 / 6 |
| Lernen | 6 / 15 | Einstellungen | 8 / 39 (in Gruppen) |
| Details | 6 / 16 | | |
| **zusammen** | **19 / 51** | **zusammen** | **12 / 49** |

| Karte | vorher | jetzt | Grund |
|---|---|---|---|
| Was heute zu tun ist (Text links) | Heute | Heute, über die ganze Breite | Kernaussage |
| Ladestand rechts (`# 59 %`, Reichweite, Bereitschaft) | Heute | entfällt | steht jetzt groß in der Grafik *Nächste Abfahrt* (doppelt) |
| Balken „Ladestand bis zum Ziel“ (`fill_chart`) | Heute | entfällt im Dashboard (Attribut bleibt) | gleiche Aussage wie der Balken der *Nächsten Abfahrt*, die Sonnenanteile zeigt der Zeitstrahl |
| Nächste Abfahrt (3 Kacheln + Textzeile) | Heute | Heute: eine Grafik (`next_chart`); die 3 Kacheln → Einstellungen › Ladeplan und Wallbox › *Werte der nächsten Abfahrt* | Text → Grafik, Kacheln für den Verlauf selten gebraucht |
| Zeitstrahl „Der Weg bis zur Abfahrt“ | Heute | Heute | – |
| Ladeplan (Grafik, Wallbox-Hinweis) | Heute | Einstellungen › Ladeplan und Wallbox | der Zeitstrahl zeigt das Laden schon |
| Letzte Hinweise | Heute | Heute | bleibt Text (Liste von Meldungen) |
| Bereit zum Schalten? | Heute | Einstellungen › Lernen und Lernstand | selten gebraucht |
| Wochengrafik, Grundlagen | Woche | Woche | – |
| Die nächsten Abfahrten (Balkengrafik + Text) | Woche | Woche: nur der Text, unter der Wochengrafik | die Balkengrafik zeigte dieselben Abfahrten wie die Wochengrafik (`horizon_chart` bleibt Attribut) |
| Eingetragene Fahrten | Woche | Woche | – |
| Lernmodus, Bringt das Lernen?, Sonne und gelernte Werte, Wann laden Sie?, Steckzeiten | Lernen (5 Abschnitte) | Einstellungen › **Lernen und Lernstand** (ein Abschnitt, Untertitel je Thema) | eine Gruppe |
| Flottenwerte aus (nur bei ausgeschaltetem Teilen) | Lernen oben | Einstellungen, nach den Reglern | – |
| Einstellungen (Regler), Betriebsart | Details / Lernen / Plan für evcc (Betriebsart doppelt) | Einstellungen › **Einstellungen**, Betriebsart einmal | doppelt |
| Sonnenanteil beim Laden | Details | Einstellungen › **Ladeplan und Wallbox** | – |
| Plan für evcc, Woher die Daten kommen | Details (2 Abschnitte) | Einstellungen › **Quellen und evcc** | eine Gruppe |
| Potenzial | Details | Einstellungen › **Potenzial** | – |
| Rückmeldung, Daten teilen, Fehlerbericht | Details (ein Abschnitt) | Einstellungen › **Rückmeldung und Daten teilen** und **Fehlerbericht** (eigener Abschnitt) | Fehlerbericht sofort zu finden |
| Passt dazu: Viertelstunden-Wächter | Heute, am Ende | Heute, am Ende, nur wenn er fehlt | wie bisher |

**Keine Unteransichten:** Eine Navigations-Kachel braucht den vollen Pfad des Dashboards (`/<dashboard>/<ansicht>`).
Den wählt der Nutzer beim Einfügen selbst, Plugwhen kennt ihn nicht; ein falscher Pfad wäre ein toter Knopf. Die Gruppen
mit Untertiteln (`heading_style: subtitle`) halten „Einstellungen“ ebenso übersichtlich.

### Karte „Nächste Abfahrt“ als Grafik (`next_chart`, `next_alt` am Ladeplan)

Vorher eine Textzeile („Ladestand jetzt: 86.0 % · angesteckt: ja · Ziel bei Abfahrt: 69.8 % (158.4 km)“ und der Tipp).
Jetzt: kurze Überschrift mit Statuszeichen („Morgen laden nötig – für Di 06:00“, „Bereit für morgen 07:30“, „Bis morgen
07:30 auf 70 %“, „Ziel mit dem Akku nicht erreichbar“, „Wird schon vorher geladen“), großer Ladestand mit Balken und
Zielmarke („Ziel 70 % · für 158 km“), Chips „angesteckt“/„nicht angesteckt“, „Abfahrt morgen 07:30“, „im Voraus bis 80 %
(3 Tage)“ und für das Laden morgen Zeit-Chips „spätestens ab Di 04:12 · 4 kW“, „volle Leistung ab Di 05:20“, „fehlen
7 kWh“ (mit Sonne: „Sonne 10:00–13:00“, „5 kWh vorladen“). Quelle: dieselben Werte wie bisher (Bedarf, `tip_ahead`,
Vorabend). Fehlt ein Wert, fehlt sein Element; alle Zahlen stehen im Alternativtext. Ein älterer Stand ohne Grafik zeigt
die Textzeile wie bisher.

### Noch offen (nicht in 0.10.2)

- **Plan für evcc als Zeitstrahl:** der Baustein `zeitstrahl` passt, die Karte ist aber an `evcc_plan` gebunden, dessen
  Attribute je evcc-Fassung anders aussehen; dafür braucht es eigene Tests mit echten evcc-Ständen.
- **Quellen mit Ampel „frisch/alt“:** die Liste zeigt, woher ein Wert kommt (✓ ⓘ ⚠ ✕). Ob ein Sensor gerade frisch oder
  veraltet ist, rechnet heute niemand; das wäre Logik, keine Darstellung.
- **Lernstand als Fortschrittsbalken:** die Karten der Gruppe Lernen sind schon Grafiken (`charts.py`); umgestellt wurde nur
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
