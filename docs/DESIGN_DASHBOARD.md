# Designsystem der Dashboards (Plugwhen und Viertelstunden-Wächter)

Gilt gleich für beide Integrationen, damit sie als Paar erkennbar sind. Die SVG-Bausteine liegen in
`custom_components/plugwhen/ui_bausteine.py` (reine Funktionen, keine Plugwhen-Imports, keine Home-Assistant-Imports); der
Wächter kopiert die Datei unverändert als `ui_bausteine.py` und ändert nur die Akzentfarbe.

## 1. Grundsätze

| Grundsatz | Umsetzung | Warum |
|---|---|---|
| Wichtiges zuerst | Jeder Reiter beginnt mit einer Aussage („Was heute zu tun ist“), Technik steht unten | Wer das Dashboard öffnet, will wissen, ob er etwas tun muss |
| Wenige große Zahlen | Höchstens 4 Kennzahlen nebeneinander, eine Hauptzahl je Karte | Am Handy ist Platz für 4 Kacheln à ~95 px |
| Grafik vor Text | Balken, Zeitstrahl, Tageszeilen, Zeit-Chips statt Tabellen; keine Markdown-Tabelle im Dashboard (Einstellungen sind Kacheln, Quellen eine Liste mit Statuszeichen) | Zahlen in Zeilen werden nicht gelesen, Längen schon; eine Tabelle läuft am Handy seitlich über |
| Ruhe | Keine Rahmen um alles; Flächen nur mit 8–16 % Deckkraft; ein Akzent je Grafik | Ruhige Seite, die Hervorhebung fällt auf |
| Fehlt eine Angabe, fehlt das Element | Bausteine liefern `""` oder lassen eine Zeile weg; nie „None“, nie ein Template-Fehler | Leere Felder verunsichern, Fehler stehen im Log |
| Barrierefrei | Jede Grafik hat `<title>` und einen Alternativtext mit den Zahlen; Status nie nur über Farbe | Bildschirmleser, Farbenblindheit |

## 2. Farben

**Text** steht, wo immer möglich, in Markdown und bekommt Farbe und Schrift aus dem Theme (hell und dunkel automatisch).

**Grafiken** sind SVG als Bild (`data:image/svg+xml`). Ein Bild kann keine CSS-Variablen des Themes lesen
(`var(--primary-text-color)` wirkt dort nicht). Darum nutzen die Grafiken eine feste Palette aus **Mitteltönen**, die auf
hellem (`#fafafa`) und dunklem (`#111418`) Grund lesbar sind. Die Werte orientieren sich an den Standardfarben des
Home-Assistant-Themes (`--success-color`, `--warning-color`, `--error-color`, `--info-color`), damit Grafik und Karten
zusammenpassen.

| Rolle | Wert | Zweites Merkmal | Verwendung |
|---|---|---|---|
| Text stark | `#7a8599` | fett | Kennzahlen, Zeilentitel |
| Text leise | `#8a94a6` | normal, kleiner | Untertitel, Achsen, Legende |
| Fläche | `#8a94a6` mit 10–25 % | – | Spur eines Balkens, Kachelgrund |
| **Akzent Plugwhen** | `#5b8def` (Blau) | – | Ladestand im Akku, Marken des Autos |
| **Akzent Wächter** | `#26a69a` (Petrol) | – | Hausverbrauch, Marken des Wächters |
| Sonne | `#f2b632` | gelb, oben im Stapel | Sonnenstrom |
| Netz | `#a1887f` (Erdbraun) | nach der Sonne im Stapel | Netzstrom; bewusst weder blau (Akzent) noch orange (Warnung) |
| Verlust/Rest | `#8a94a6` mit 55 % | rechts am Balken | Ladeverlust, nicht Genutztes |
| Status ok | `#43a047` | ✓ Haken, runde Marke | bereit, im Rahmen |
| Status Hinweis | `#1e88e5` | ⓘ, eckige Marke | Information |
| Status Warnung | `#f9a825` | ⚠ Dreieck | knapp, bitte anstecken |
| Status Fehler | `#e53935` | ✕, Rahmen doppelt | nicht erreichbar, Grenze überschritten |

Begründung: Sonne und Netz sind eigene Energiefarben und kollidieren nicht mit den Statusfarben (Orange/Gelb war bisher
doppelt belegt). Der Akzent unterscheidet die Produkte, alles andere ist gleich. Jede Statusfarbe hat ein Symbol, damit sie
ohne Farbe lesbar bleibt.

## 3. Typografie (SVG; Markdown nutzt die Theme-Stufen `##`, Text, `<small>`)

**Regel (gilt auch für den Wächter): keine Schrift unter 13 px** (bei 400 px Breite; am iPhone ist eine Karte etwa 360 px breit,
13 px werden dort zu knapp 12 pt). Feldtest 22.11.2026 am iPhone: 11–12 px waren zu klein. `ui.text` und `ui.fit` heben
kleinere Angaben auf `MIN_SCHRIFT` an; Schrift ist wichtiger als Balkenlänge, was nicht passt, kommt in eine zweite Zeile.

| Stufe | Konstante | Größe / Gewicht | Verwendung |
|---|---|---|---|
| große Zahl | – | 34 px fett | Ladestand der *Nächsten Abfahrt* |
| Kachelzahl | `S_GROSS` | 22 px fett (+ Einheit 13 px) | Kennzahl-Kachel |
| Hauptzahl | `S_ZAHL` | 18 px fett | km der Tageszeile, „X % Sonne“ |
| Überschrift / Zeilentitel | `S_TITEL` | 16–17 px fett | Titel einer Grafik, Tag |
| Text | `S_TEXT` | 14–15 px | Etappen, Prüfungen, Untertitel |
| Kleinste Schrift | `MIN_SCHRIFT` | 13 px | Datum, Legende, Chips, Marken, Zweitzeilen |

Schrift: `sans-serif` (das Bild erbt die Theme-Schrift nicht; die Systemschrift ist am Handy Roboto/SF). Texte werden nach
geschätzter Breite (0,56 × Größe je Zeichen) mit „…“ gekürzt, damit am Handy nichts überläuft.

## 4. Maße, Abstände, Radien

- **Breite 400 px** (viewBox und `width`), am Handy etwa 1:1, am Rechner nicht aufgeblasen.
- Raster 4 px; Rand innen 4–8 px (in einem Rahmen mindestens 8 px bis zum Rand). Tageszeile 60 px in zwei Zeilen (Zeile 1: Tag,
  Abfahrt, km, Balken, Quelle; Zeile 2: Datum, „lang …“, Ladestand früh → abend, kWh); Etappe 56 px (mit Balken 96 px);
  Prüfung („Bereit zum Schalten“) 58 px (Name und Wert über dem Balken); Kachel 58 px; Chip 26 px hoch, Zeile 32 px.
- Radien: Kachel 10, Balken = halbe Höhe (Pille), Marke im Zeitstrahl 4 (abgerundetes Quadrat), Status-Pille = halbe Höhe.
- Linien: Spur 4 px, Grenze 1,5 px gestrichelt `3 2`, Verbindung im Zeitstrahl 2 px.

## 5. Symbole

Überschriften der Karten sind Home-Assistant-`heading`-Karten mit mdi-Symbol. Feste Zuordnung (beide Produkte):
`mdi:car-electric-outline` heute/Auto, `mdi:calendar-week` Woche, `mdi:calendar-clock` Plan, `mdi:school-outline`
Lernen, `mdi:white-balance-sunny` Sonne, `mdi:transmission-tower` Netz, `mdi:home-lightning-bolt-outline` Haus,
`mdi:shield-check-outline` Wächter/Sicherheit, `mdi:tune` Einstellungen, `mdi:source-branch` Quellen,
`mdi:message-text-clock-outline` Hinweise. In Grafiken keine Schrift-Symbole (ein Bild lädt die mdi-Schrift nicht), sondern
Formen (Kreis, Quadrat, Dreieck) und wenige selbst gezeichnete Zeichen in einem 12-px-Feld (`symbol`): **Stecker** = anstecken
ab, **Blitz** = Start der Wallbox, **Uhr** = Zeit/Aufteilung, **Fahne** = Abfahrt.

## 6. Bausteine (`ui_bausteine.py`)

| Baustein | Funktion | Zweck | Maße | Fehlen Daten |
|---|---|---|---|---|
| SVG-Rahmen | `svg(h, title, body)` | Bild mit `<title>` | 400 × h | – |
| Text | `text(...)`, `fit(...)` | Beschriftung, gekürzt | Stufen oben | leerer Text → nichts |
| Kennzahl-Kachel | `kachel(x, y, w, wert, einheit, label)` | große Zahl, kleine Beschriftung | h 48, r 10 | Wert `None` → Kachel fehlt |
| Fortschrittsbalken mit Zielmarke | `fortschritt(x, y, w, teile, ziel)` | Ladestand → Ziel, Lernstand → Bedarf | h 16, Pille; Ziel = Dreieck + Strich | ohne Ziel: nur Teile; leere Teile: nur Spur |
| Zweite Zielmarke | `zielmarke_hohl(x, y, w, ziel)` | Nächste Abfahrt: mindestens (volle Marke) gegen geladen auf (Ziel des Plans) | hohles Dreieck unter dem Balken, gestrichelter Strich; Texte darunter 8 px tiefer | nur wenn das Ziel mehr als 0,5 % über dem Muss liegt |
| Gestapelter Balken | `stapel(x, y, w, teile, gesamt)` | Quellen (Sonne/Netz), Auto/Verlust | h 10, Pille | Summe 0 → nur Spur |
| Hantel (Tageszeile) | `hantel(x0, x1, y, frueh, abend, grenze)` | Ladestand früh → abend auf einer Spur | Spur 4, Punkte r 5 | `abend` fehlt → ein Punkt |
| Pfeil (Ladezeile) | `pfeil(x0, x1, y, von, bis, farbe)` | Ladestand vorher → nachher | 4 px + Spitze | fehlt einer → nichts |
| Status-Marke (Pille) | `marke(x_ende, y, label, farbe)` | Quelle, Zustand | h 22, Schrift 13 fett, rechtsbündig | leer → nichts |
| Zeit-Chip | `chips(x, y, eintraege, bis)`, Zeilen mit `chip_zeilen`, Symbol `symbol(form, x, y, farbe, groesse)` | Zeitpunkte: „anstecken ab Mo 17:30“, „Wallbox Di 06:20“ | h 26, r 7, Schrift 13 fett, Symbol 14 px, Fläche 14 %, Rand 50 % | leerer Text → Chip fehlt; passt er nicht mehr in die Zeile → fehlt (steht im Alternativtext) |
| Zeitstrahl | `zeitstrahl(titel, etappen)` | Etappen mit Zeit links, Marke, Titel/Untertitel, Wert rechts als Kapsel | Etappe 46 px | keine Etappe → nur Titel |
| Legende | `legende(x, y, eintraege)`, `legende_zeilen` | Formen + Wörter, höchstens zwei Zeilen, lässt Überzähliges weg | 13 px | – |
| Hinweiszeile | `hinweis(text, status)` | eine Zeile mit Statusform und Text | 400 × 28 | leer → `""` |
| Abschnittsüberschrift | HA `heading`-Karte mit mdi-Symbol | Gliederung | – | – |

Zeitstrahl-Etappe (`dict`): `main`, `sub` (links), `title`, `line` (Mitte), `right`, `right_sub` (rechts, Kapsel),
`mark` (`now`, `sun`, `trip`, `charge`, `end` oder frei), `colour`, `filled`, `dashed`, `bar` (Teile für `stapel`), `note`.

## 7. Markdown-Karten

- Überschrift der Aussage: `## …` (Theme-Schrift), Kategorie davor kursiv klein (`_Was heute zu tun ist_`).
- Steuerung und Stand: `<small>…</small>`.
- Kennzahl rechts: `# 59 %` in einer schmalen Karte (`grid_options.columns: 4`).
- Jede Karte, die Attribute liest, wartet auf ihre Sensoren (`_wait_for_sensors`), jedes Attribut über `.get`.
- Nicht überladen: ein Reiter „Heute“ mit höchstens 4–5 Karten; Seltenes in Gruppen (Abschnitt mit Überschrift, darin
  Untertitel als `heading` mit `heading_style: subtitle`). Drei Reiter: Heute, Woche, Einstellungen.
- Keine Tabellen. Listen von Zuständen als Aufzählung mit Statuszeichen vorne (✓ ok, ⓘ Hinweis, ⚠ Warnung, ✕ Fehler) und
  dem Namen fett: `- ✓ **Ladestand:** Sensor `sensor.x``. Entitätsnamen bleiben Text (vollständig, kopierbar) und kommen
  darum nicht in eine Grafik.

## 8. Migration Wächter (nur Plan, im Wächter-Repo noch nichts geändert)

Stand Wächter: `dashboard_charts.py` baut die SVG **im Jinja-Template** aus Attributen (720 px breit, eigene Farben
`#8a97a8`, `#5b8fd6`, `#e57373`, eine eigene Farbrampe für die Heatmap, weißer Zielstrich).

1. `ui_bausteine.py` unverändert kopieren, `AKZENT = AKZENT_WAECHTER`.
2. Die Diagramme in Python an den Sensoren erzeugen (wie Plugwhen: Attribut `chart`, Karte `![](data:…)`), statt im
   Template: testbar, kein Template-Fehler im strengen Modus, schneller im Browser.
3. Zuordnung:
   - `now_bar` (aktuelle Viertelstunde gegen Ziel) → `fortschritt` mit Zielmarke; Farbe nach Status (ok/Warnung/Fehler)
     plus Symbol.
   - `forecast` (24 h) → Säulen mit `fortschritt`-Spur je Stunde, Grenze als `grenze`-Strich (gestrichelt statt rot
     durchgezogen), Fehler-Rot nur über der Grenze.
   - `daily` und `months` → Säulen in Akzentfarbe, Überschreitung in Fehlerfarbe mit ✕.
   - `today_quarters` → Zeitstrahl-ähnliche Spur 0–24 h.
   - `profile` (Heatmap) → Rampe aus Akzent (wenig) bis Warnung (viel), 7 Zeilen à 20 px, 400 px breit.
   - `sources` → Symbolreihe mit Status-Marken (Ampelpunkt + Symbol).
4. Breite 720 → 400, Schriftgrößen nach Abschnitt 3, Alternativtexte ergänzen.
5. Oben eine Karte „Was jetzt zu tun ist“ wie bei Plugwhen (Aussage + große Zahl rechts).

## 9. Worin sich das Design bewusst von der fremden Vorlage unterscheidet

Siehe `ENTWURF_DASHBOARD_HEUTE_WOCHE.md`, letzter Abschnitt: eigene Wörter, Pillen statt Streifenbalken, Dreieck statt
Strich als Ziel, Hantel statt gefülltem Balken, keine Schraffur, kein Grün/Rosa, eigene Kennzahlen (Sonnenanteil statt
Kosten), Kernaussage „bereit zur Abfahrt“ mit Steuerung und Sicherheitsprüfung.
