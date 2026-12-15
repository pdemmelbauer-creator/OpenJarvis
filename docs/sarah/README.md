# S.A.R.A.H. — Symbiotic Adaptive Response & Heuristics

Ein persönlicher, symbiotischer KI-Partner auf Basis von OpenJarvis. Die Idee ist inspiriert
von der *Konzeption* einer symbiotischen Schiffs-KI aus Science-Fiction: Sie erinnert sich an alles, beschützt
und handelt eigenständig – aber nur innerhalb von Grenzen, die du selbst setzt. Name, Stimme,
Persönlichkeit und alle Texte sind **eigenständig** (keine Figuren, Dialoge oder Stimmen
aus bestehenden Spielen).

## Architektur

```
 WhatsApp · E-Mail · SMS · Telegram ──►  /api/sarah/inbound
                                              │
                         ┌────────────────────┼────────────────────┐
                         ▼                    ▼                    ▼
                    Guardian            Intent-Analyse        Second Brain
                (Betrug/Phishing)     (Routine, Termin,     (Kontext für die
                         │             Geld, Recht …)          Antwort)
                         └──────────► Autonomie-Kern ◄─────────────┘
                                         │
          ┌───────────────┬──────────────┼──────────────┬───────────────┐
          ▼               ▼              ▼              ▼               ▼
      Quarantäne       Protokoll      Melden       Entwurf → Freigabe  Auto-Antwort
                                                   (Nexus-Dashboard)   (nur wo erlaubt)
```

| Modul | Datei | Aufgabe |
|---|---|---|
| Second Brain | `src/openjarvis/sarah/brain.py` | Wissensgraph (SQLite + FTS5), `[[Links]]` und `#tags` vernetzen automatisch |
| Guardian | `src/openjarvis/sarah/guardian.py` | Erkennt Betrug: „Hallo Mama, neue Nummer“, Phishing, Doppelgänger-Domains, IBAN-Tausch, Fernwartung |
| Autonomie-Kern | `src/openjarvis/sarah/autonomy.py` | Stufen 0–4 pro Kanal/Kontakt, harte Sicherheitsregeln, Freigabe-Queue, Audit-Log |
| Stimme | `src/openjarvis/sarah/voice.py`, `persona.md` | Charakter, Kommentare je Ereignis, System-Prompt |
| API | `src/openjarvis/sarah/routes.py` | `/api/sarah/*` |
| Nexus | `frontend/src/pages/SarahPage.tsx` | Dashboard: Kern, Gedächtnisgraph, Freigaben, Guardian, Autonomie |

### Autonomiestufen

| Stufe | Name | Verhalten |
|---|---|---|
| 0 | Beobachten | liest mit, tut nichts |
| 1 | Melden | meldet Wichtiges |
| 2 | Entwurf *(Standard)* | bereitet Antworten vor, du gibst frei |
| 3 | Assistenz | Routine („Danke“, „Passt“) selbst, Rest als Entwurf |
| 4 | Autonom | handelt selbst |

**Harte Regeln über allen Stufen:** Geld, Recht, Gesundheit, Verträge → immer Freigabe.
Guardian-Stufe *danger/critical* → Quarantäne. Unbekannte Kontakte → maximal „Melden“.

## Starten

```bash
uv sync --extra server
uv run jarvis serve                      # API inkl. /api/sarah
cd frontend && npm ci && npm run dev     # → http://localhost:5173/sarah
uv run pytest tests/sarah                # 17 Tests
```

## Roadmap

- [x] **Phase 1 — Kern:** Second Brain, Guardian, Autonomie + Freigabe-Queue, Persona/Kommentare, Nexus-Dashboard
- [ ] **Phase 2 — Kanäle live:** WhatsApp (Baileys-Bridge), Gmail, Telegram an `/api/sarah/inbound` anbinden; Kontakte importieren (→ `known_contact`); echtes Senden nach Freigabe
- [ ] **Phase 3 — Stimme:** eigene synthetische Stimme über Kokoro/Cartesia-TTS, Wake-Word + Spracheingabe (faster-whisper), Dialogmodus
- [ ] **Phase 4 — Gedächtnis lernt selbst:** Fakten aus Mails/Chats/Kalender extrahieren, semantische Suche, nächtliche „Reflexion“ (Muster, offene Versprechen, Geburtstage)
- [ ] **Phase 5 — Proaktiv:** Morgenbriefing im S.A.R.A.H.-Charakter, Tagesplanung, Erinnerungen, Gesundheitsdaten
- [ ] **Phase 6 — Beschützer+:** Datenleck-Monitoring, Geräte-/Kontosicherheit, Notfallprotokoll an Vertrauenspersonen
- [ ] **Phase 7 — Überall:** Desktop-Overlay (Tauri), PWA am Handy, Push-Benachrichtigungen
