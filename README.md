# Tellerblick

Ernährungstagebuch fürs Handy: Essen fotografieren, fertig. Eine KI erkennt Zutaten und Mengen, die App rechnet
Nährwerte aus, bewertet die Mahlzeit von gesund bis ungesund und sagt dir, was am Tag und in der Woche fehlt.

*English: a self-hosted food diary as a phone app (PWA, German interface). Take a photo of your meal; a vision model
on OpenRouter estimates ingredients and amounts, the app calculates 25 nutrients, a health score and advice.
`docker compose up -d` and an OpenRouter key are all you need.*

<p>
  <img src="docs/heute.jpg" width="32%" alt="Tagesübersicht mit Kalorienring und Mahlzeiten">
  <img src="docs/mahlzeit.jpg" width="32%" alt="Bewertung einer Mahlzeit">
  <img src="docs/woche.jpg" width="32%" alt="Wochenübersicht">
</p>

## Was die App kann

- **Foto statt Tippen:** ein Tipp auf den Auslöser öffnet die Kamera. Galerie und Beschreibung in Worten gehen auch.
- **Funktioniert ohne Netz:** Fotos warten auf dem Handy und werden gesendet, sobald der Server erreichbar ist.
- **25 Nährwerte** je Zutat, Mahlzeit, Tag und Woche: Energie, Eiweiß, Fett, Zucker, Ballaststoffe, Salz, Omega 3,
  11 Vitamine und 6 Mineralstoffe.
- **Amtliche Nährwerte:** die KI erkennt Zutat und Menge, die Werte je 100 g kommen aus dem
  Bundeslebensmittelschlüssel mit 7.140 Lebensmitteln. Nur was dort fehlt, wird geschätzt und ist so markiert.
- **Bewertung von 0 bis 100** mit Begründung. Sie wird gerechnet und nicht von der KI geraten: Gleiches Essen bekommt
  immer die gleiche Punktzahl.
- **Empfehlungen:** was fehlt, welche Lebensmittel mehrere Lücken auf einmal schließen, was zu viel war. Auf Wunsch
  drei Ideen für die nächste Mahlzeit, passend zu Ernährungsweise und Unverträglichkeiten.
- **Korrigieren:** Menge ändern, Zutat austauschen oder entfernen, Hinweis geben und neu analysieren.
- **Lernt mit:** korrigierte Mengen und ausgetauschte Zutaten gelten beim nächsten Foto. Was du oft isst, trägst du mit
  einem Tipp und ohne KI wieder ein.
- **Gewicht und Sport:** Verlauf mit Trend und Zielgewicht. Sport erhöht das Kalorienziel des Tages.
- **Ohne Netz** benutzbar: Der letzte Stand bleibt sichtbar. Neue Mahlzeiten, Korrekturen, Gewicht und Sport warten auf
  dem Gerät und werden gesendet, sobald der Server wieder erreichbar ist.
- **Erinnerungen** aufs Handy: Frühstück, Mittag- oder Abendessen noch nicht erfasst, heute noch nichts eingetragen, oder was diese Woche fehlt und worin es steckt.
- **Verlauf mit Filtern:** Suche nach Gericht oder Zutat, Zeitraum, Mahlzeit, Bewertung, Favoriten. Export als CSV.
- Heller und dunkler Modus, installierbar auf Android und iPhone.

Die Werte sind Schätzungen aus einem Foto. Sie ersetzen keine Ernährungsberatung und keinen ärztlichen Rat.

Wie genau das ist, zeigt eine Messung an 52 gewogenen Tellern aus
[Nutrition5k](https://github.com/google-research-datasets/Nutrition5k) mit den Standardmodellen: Die Kalorien liegen im
Schnitt rund 27 % daneben, meist wegen der Menge. Wer das Gewicht des Essens angibt, kommt auf rund 20 %.

## Starten

Du brauchst Docker und einen Schlüssel von [OpenRouter](https://openrouter.ai/keys) (dort am besten gleich ein
monatliches Limit setzen).

```bash
cp .env.example .env      # OPENROUTER_API_KEY eintragen
docker compose up -d --build
```

Danach läuft die App auf `http://localhost:8000`. Die Daten liegen in PostgreSQL im Volume `db`.

**Auf dem Handy** braucht der Browser für Installation und Offline-Betrieb **https**. Stell die App also hinter einen
Reverse Proxy mit Zertifikat (Caddy, Traefik, nginx) oder nutze `tailscale serve`. Dann im Browser öffnen und:

- Android: im Profil auf *App installieren* tippen (oder Chrome-Menü, *App installieren*)
- iPhone: Teilen, *Zum Home-Bildschirm*

> **Die App hat keine eigene Anmeldung.** Stell sie nie ungeschützt ins Internet, sondern hinter ein VPN oder einen
> Proxy mit Login. Mit `AUTH_HEADER` bekommt jede angemeldete Person ihr eigenes Tagebuch.

## Einstellungen

| Variable | Standard | Bedeutung |
| --- | --- | --- |
| `OPENROUTER_API_KEY` | leer | Schlüssel. Ohne ihn werden Fotos gespeichert, aber nicht analysiert. |
| `OPENROUTER_MODEL` | `openai/gpt-6-luna` | Jedes Modell, das Bilder und *structured outputs* kann. |
| `OPENROUTER_MODEL_WEIGHED` | `anthropic/claude-haiku-5.5` | Modell für Mahlzeiten mit angegebenem Gewicht. |
| `OPENROUTER_DATA_COLLECTION` | `false` | `false`: nur Anbieter, die Fotos weder speichern noch zum Training nutzen. |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | Andere Adresse mit der gleichen Schnittstelle. |
| `MAX_ANALYSES_PER_DAY` | `40` | KI-Anfragen je Person und Tag, als Kostenbremse. |
| `DATABASE_URL` | `sqlite:///./data/tellerblick.db` | Für PostgreSQL: `postgresql+psycopg://user:passwort@host/db` |
| `AUTH_HEADER` | leer | Header mit dem Anmeldenamen, zum Beispiel `Remote-User`. Leer: eine einzige Person. |
| `USER_ALIASES` | leer | Mehrere Anmeldungen, ein Tagebuch: `anna_mail.example=anna`. |
| `TIMEZONE` | `Europe/Berlin` | Bestimmt, wann ein Tag beginnt. |
| `MAX_UPLOAD_MB` | `15` | Größtes erlaubtes Foto. |
| `REMINDERS` | `true` | Erinnerungen anbieten und versenden. |
| `PUSH_CONTACT` | Adresse des Projekts | Kontakt für die Push-Dienste, `mailto:...` oder eine Webseite. |

Setze `AUTH_HEADER` nur, wenn der Proxy diesen Header selbst setzt, eine Angabe von außen überschreibt und die App
nicht am Proxy vorbei erreichbar ist.

**Kosten:** Mit dem Standardmodell kostet eine Mahlzeit etwa 0,0005 USD, tausend Fotos also rund 50 Cent. Verbrauch und Kosten stehen im Profil.

## Datenschutz

- An OpenRouter gehen das verkleinerte Foto ohne Standort und Metadaten, dein Hinweis, Ernährungsweise,
  Unverträglichkeiten und deine korrigierten Mengen. Für Ideen
  zusätzlich Gerichte und Lücken. Name und Körperdaten bleiben auf dem Server.
- Erinnerungen laufen über den Push-Dienst des Browsers (Google, Mozilla, Apple oder Microsoft). Der Inhalt ist
  verschlüsselt, der Dienst sieht nur, dass eine Nachricht kommt.
- Fotos und Werte liegen nur in deiner Datenbank. Löschen entfernt Mahlzeit, Zutaten und Foto endgültig.
- Für den Betrieb ohne Netz behält der Browser den letzten Stand und zuletzt gesehene Fotos auf dem Gerät. Meldet sich
  dort jemand anderes an, wird beides gelöscht.

## So wird bewertet

Start bei 45 Punkten. Plus gibt es für Ballaststoffe (bis 20), den Anteil von Gemüse, Obst, Hülsenfrüchten und Nüssen
(bis 25) und Eiweiß (bis 10). Minus für zugesetzten Zucker (bis 25), gesättigte Fette (bis 20), Salz (bis 15), stark
Verarbeitetes (bis 25), hohe Energiedichte (bis 10) und Alkohol (15). Zucker aus ganzem Obst zählt nicht.

| Punkte | Bewertung |
| --- | --- |
| ab 80 | sehr gesund |
| ab 65 | gesund |
| ab 50 | ausgewogen |
| ab 35 | eher ungesund |
| darunter | ungesund |

Die Zielwerte orientieren sich an den D-A-CH-Referenzwerten für gesunde Erwachsene, der Energiebedarf an der Formel
von Mifflin-St Jeor. Alles steht lesbar in [`app/scoring.py`](app/scoring.py) und [`app/nutrients.py`](app/nutrients.py).

## Entwickeln

Python 3.13 oder neuer mit [uv](https://docs.astral.sh/uv/) und Node 22.12 oder neuer.

```bash
uv sync
uv run uvicorn --factory app.main:create_app --reload     # API auf :8000, Datenbank als Datei in ./data

cd frontend
npm ci
npm run dev                                               # Oberfläche auf :5173, /api geht an :8000
```

Prüfen, wie es auch die CI tut:

```bash
uv run ruff check . && uv run ruff format --check . && uv run pytest
cd frontend && npm run lint && npm test && npm run build
pre-commit install                                        # prüft ab jetzt jeden Commit
```

Die Tests brauchen weder Netz noch Schlüssel. Die CI verlangt mindestens 95 % Abdeckung im Backend und 90 % in der
Oberfläche.

| Ort | Inhalt |
| --- | --- |
| `app/main.py` | HTTP-Schnittstelle |
| `app/service.py` | Analyse im Hintergrund, Tageslimit |
| `app/ai.py` | OpenRouter: Prompts, Schema, Prüfung der Antworten |
| `app/foods.py`, `app/foods.csv.gz` | Nährwerttabelle und Zuordnung |
| `app/habits.py`, `app/body.py` | Gelerntes, Gewicht und Sport |
| `app/reminders.py`, `app/push.py` | Erinnerungen und verschlüsselter Versand |
| `app/scoring.py`, `app/nutrients.py`, `app/summary.py` | Bewertung, Zielwerte, Tag und Woche |
| `frontend/src/queue.ts` | Warteschlange für Fotos ohne Netz |
| `frontend/src/views/` | Ansichten |

## Lizenz

Code: [MIT](LICENSE)

Nährwertdaten in `app/foods.csv.gz`: Max Rubner-Institut (2025): Bundeslebensmittelschlüssel (BLS), Version 4.0,
[blsdb.de](https://blsdb.de), Lizenz [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.de). Änderungen: Auswahl
von 25 Nährstoffen, Vitamin B6 in Milligramm umgerechnet, Werte gerundet. Neu erzeugen mit `scripts/foods.py`.
