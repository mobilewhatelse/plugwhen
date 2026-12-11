# Kompatibilität: Autos und Wallboxen

Plugwhen kennt keine Marken, nur Rollen: Es braucht vom Auto den **Kilometerstand** und den **Ladestand**. Von der Wallbox sind ein Steckersensor und
der Energiezähler empfohlen, eine Steuerung ist nur nötig, wenn Plugwhen selbst laden soll (Betriebsart *Direkt*). Ob **dein** Gerät funktioniert,
hängt davon ab, welche Entitäten die Home-Assistant-Integration anbietet. Diese Seite zeigt, was geprüft wurde und wobei wir die Hilfe der
Community brauchen. *Stand: 21.11.2026.*

## Bedeutung der Symbole

| Symbol | Bedeutung |
|---|---|
| ✅ | **Getestet.** Vom Autor an echter Hardware in Betrieb, mit Angabe der Plugwhen-Version. |
| 🟡 | **Im Einsatz, nicht getestet.** In der freiwilligen Statistik taucht die Integration bei Plugwhen auf. Wir wissen nicht, ob Plan, Warnung oder Steuerung dort richtig arbeiten, nur dass sie eingerichtet ist. |
| ❔ | **Nicht geprüft / Hilfe gesucht.** Bitte testen und melden. |

## Bei anderen im Einsatz (aus der freiwilligen Statistik)

Wer *Anonyme Daten teilen* eingeschaltet hat, sendet, aus welchen Integrationen sein Auto und seine Wallbox kommen (nur der Name der Integration,
sonst nichts). Stand 21.11.2026, aus den ersten Installationen, sind diese mit Plugwhen im Einsatz. **Im Einsatz heißt nicht getestet.**

- **Autos:** Mercedes (`mbapi2020`), Ford (`fordpass`), BYD (`byd_vehicle`), Kia (`kia_uvo`), Renault (`renault`)
- **Wallboxen und Ladegeräte:** Fronius Wattpilot, Anker SOLIX (`anker_solix`), eine Wallbox mit Start- und Stopp-Tasten (Variante *buttons*)

## Autos

Braucht Kilometerstand und Ladestand.

| Integration | Status |
|---|---|
| Mercedes (`mbapi2020`) | ✅ Autor, an echter Hardware, seit November 2026, Plugwhen ab 0.10.x, zusammen mit Fronius Wattpilot |
| Ford (`fordpass`) | 🟡 im Einsatz, nicht getestet |
| BYD (`byd_vehicle`) | 🟡 im Einsatz, nicht getestet |
| Kia (`kia_uvo`) | 🟡 im Einsatz, nicht getestet |
| Renault (`renault`) | 🟡 im Einsatz, nicht getestet |
| andere Autos | ❔ nicht geprüft, bitte melden |

## Wallboxen

Plugwhen erkennt die Möglichkeiten einer Wallbox an deren Gerät in Home Assistant. Es gibt drei Varianten der Ansteuerung in der Betriebsart *Direkt*:
*trip* (die Wallbox hat einen eigenen Abfahrtsmodus mit Abfahrtszeit und Energie), *mode* (Auswahl zwischen Sonnenmodus und Netzmodus) und
*buttons* (nur Start und Stopp), dazu (0.11.0) *switch* (Schalter an/aus) und *service* (Wallbox mit Dienst-Steuerung: Strom, Start und Stopp
über Aktionen, experimentell, beim Auto von Hand eingetragen). Mit evcc steuert evcc, Plugwhen schreibt nur den Plan hinein (Betriebsart *Über evcc*).

| Integration | Ansteuerung | Status |
|---|---|---|
| Fronius Wattpilot (Community, `wattpilot-HA`) | Variante *trip*: Abfahrtsmodus mit Abfahrtszeit und Energie, die Wallbox startet selbst; Fahrten aus dem Kalender | ✅ Autor, an echter Hardware, seit November 2026, Plugwhen ab 0.10.x, zusammen mit Mercedes (`mbapi2020`) |
| Anker SOLIX (`anker_solix`, Community) | | 🟡 im Einsatz, nicht getestet |
| Wallbox mit Start- und Stopp-Tasten | Variante *buttons*: zwei Tasten statt einer Strom-Zahl | 🟡 im Einsatz, nicht getestet |
| Wallbox mit Auswahl Sonnenmodus / Netzmodus | Variante *mode* | ❔ nicht geprüft, bitte melden |
| KEBA P20/P30 (`keba`) | Variante *service* (Dienst, experimentell): `keba.set_current` (Feld `current`), `keba.enable`, `keba.disable`, Sensor eingestellter Strom; Failsafe der Box beachten | ❔ experimentell, an keiner echten Wallbox getestet (aus der Doku der Integration), bitte melden |
| evcc (jede Wallbox, die evcc steuert) | Betriebsart *Über evcc*: Plugwhen schreibt den Plan in evcc | ❔ nicht geprüft, bitte melden |
| go-e, openWB, Easee, andere | | ❔ nicht geprüft, bitte melden |

## Was getestet heißt, und was nicht

Getestet ist bisher **nur die Kombination Mercedes (`mbapi2020`) mit Fronius Wattpilot**, durch den Autor an echter Hardware: Plan, Fahrten aus dem
Kalender und Abfahrtsmodus (Variante *trip*). Alle anderen Zeilen mit 🟡 stammen aus der freiwilligen Statistik: Die Integration ist eingerichtet,
mehr wissen wir nicht. Die Betriebsart *Lernen* schaltet nichts; ob die Steuerung (*Direkt*) mit deiner Wallbox richtig arbeitet, zeigt erst der
Lernmodus über etwa zwei Wochen (siehe README).

## So meldest du einen Test

Ein kurzer Bericht in den [Issues](https://github.com/mobilewhatelse/plugwhen/issues) hilft allen. Bitte nenne:

1. Integration und Version, Auto und Wallbox
2. Betriebsart (*Lernen*, *Über evcc* oder *Direkt*) und, bei *Direkt*, welche Variante
3. Was Plugwhen geplant hat und was die Wallbox getan hat
4. Etwas Auffälliges (Verzögerungen, falsche Werte, Warnungen)

Der Knopf *Fehlerbericht senden* liefert dazu die nötigen Angaben, ohne Namen, Entitäts-IDs und Adressen (siehe [ANLEITUNG](ANLEITUNG.md)).
Berichte, die die Stufe „getestet“ erreichen, werden in die Tabelle übernommen.
