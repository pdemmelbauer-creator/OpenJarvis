# Sam — persönliche, symbiotische Intelligenz

Ein persönlicher, symbiotischer KI-Partner auf Basis von OpenJarvis. **Bedienung nur per Stimme** –
das Dashboard hat keine Knöpfe, Sam meldet sich selbstständig, wenn etwas passiert. Die Idee ist inspiriert
von der *Konzeption* einer symbiotischen Schiffs-KI aus Science-Fiction: Sie erinnert sich an alles, beschützt
und handelt eigenständig – aber nur innerhalb von Grenzen, die du selbst setzt. Name, Stimme,
Persönlichkeit und alle Texte sind **eigenständig** (keine Figuren, Dialoge oder Stimmen
aus bestehenden Spielen).

## Architektur

```
 WhatsApp · E-Mail · SMS · Telegram ──►  /api/sam/inbound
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
| Second Brain | `src/openjarvis/sam/brain.py` | Wissensgraph (SQLite + FTS5), `[[Links]]` und `#tags` vernetzen automatisch |
| Guardian | `src/openjarvis/sam/guardian.py` | Erkennt Betrug: „Hallo Mama, neue Nummer“, Phishing, Doppelgänger-Domains, IBAN-Tausch, Fernwartung |
| Autonomie-Kern | `src/openjarvis/sam/autonomy.py` | Stufen 0–4 pro Kanal/Kontakt, harte Sicherheitsregeln, Freigabe-Queue, Audit-Log |
| Stimme | `src/openjarvis/sam/voice.py`, `persona.md` | Charakter, Kommentare je Ereignis, System-Prompt |
| API | `src/openjarvis/sam/routes.py` | `/api/sam/*` |
| Sprachbefehle | `src/openjarvis/sam/commands.py` | Gesprochene Sätze → Aktionen (offline, regelbasiert, LLM als Rückfall) |
| WhatsApp | `src/openjarvis/sam/whatsapp.py`, `webhooks.py` | eigene Nummer (verknüpftes Gerät) oder Business-API → gleicher Sicherheits-Ablauf |
| Ohren & Stimme | `frontend/src/hooks/useSamVoice.ts` | Spracherkennung (Browser oder lokales Whisper), Stimme (Server-TTS + Klangkette, sonst Browser) |
| Dashboard | `frontend/src/pages/SamPage.tsx` | Startbildschirm `/`: Kern, Fokus, Warteschlange, Guardian, Gedächtnis – nur Anzeige |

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

## Sprachsteuerung

Sam reagiert auf das Weckwort **„Sam“**. Direkt nachdem Sam gesprochen hat, gilt ein
Gesprächsfenster von ~10 Sekunden ohne Weckwort.

| Du sagst | Sam tut |
|---|---|
| „Sam, Lagebericht“ | Zahlen zu Gedächtnis, Freigaben, Bedrohungen |
| „Sam, lies vor“ / auf „Soll ich vorlesen?“ → „Ja“ | liest Nachricht + Entwurf vor |
| „Senden“ · „Verwerfen“ · „Antworte stattdessen: …“ | erledigt den vorgelesenen Entwurf, geht zum nächsten |
| „Sam, merk dir, dass …“ | speichert im zweiten Gehirn |
| „Sam, was weißt du über …?“ | erinnert sich |
| „Sam, Autonomie für WhatsApp auf drei“ | ändert die Stufe |
| „Sam, prüfe: …“ | Guardian-Check |
| „Sam, stopp“ | verstummt |
| alles andere | freies Gespräch (wenn ein Sprachmodell läuft) |

Sicherheitsregel: „Senden“ wirkt nur auf einen Entwurf, den Sam dir **vorgelesen** hat.
Ungehörtes wird zuerst vorgelesen, nie blind verschickt.

Automatisch meldet Sam: neue Nachrichten („Soll ich vorlesen?“), abgewehrte Betrugsversuche,
selbst erledigte Antworten.

**Browser-Einschränkung:** Webbrowser erlauben Mikrofon und Ton erst nach *einer* Berührung
der Seite. Danach läuft alles per Sprache. In der Desktop-App entfällt das meist.

### Stimme

Sam nutzt das in `config.toml` konfigurierte TTS-Backend (`[digest] tts_backend`, `voice_id`)
und legt eine eigene Klangkette darüber (Präsenz, leichter Chorus, kurzer Raumhall) –
ruhig, warm, hörbar synthetisch. Für Deutsch eignen sich OpenAI-TTS oder Cartesia; die
lokalen Kokoro-Stimmen sind englisch. Ohne Backend spricht Sam mit der besten deutschen
Browser-Stimme (z.B. Edge „Katja Online (Natural)“).

Die Originalstimme der Spielfigur wird bewusst **nicht** nachgebildet: Sie gehört einem realen
Sprecher bzw. dem Rechteinhaber des Spiels. Wer eine individuelle Stimme möchte, kann
eine selbst gesprochene oder lizenzierte Stimme (mit Einwilligung) über ein Voice-Design-
oder Voice-Clone-Backend einbinden.

Einrichtung von OpenAI-Stimme und WhatsApp: **[SETUP.md](SETUP.md)**.

## Starten

```bash
uv sync --extra server
uv run jarvis serve                      # API inkl. /api/sam
cd frontend && npm ci && npm run dev     # → http://localhost:5173  (Sam ist die Startseite)
uv run pytest tests/sam                  # 34 Tests
```

## Roadmap

- [x] **Phase 1b — Nur Stimme:** Umbenennung auf Sam, knopfloses Dashboard, Sprachbefehle, Weckwort, automatische Ansagen
- [x] **Phase 1 — Kern:** Second Brain, Guardian, Autonomie + Freigabe-Queue, Persona/Kommentare, Nexus-Dashboard
- [x] **Phase 2a — WhatsApp & OpenAI-Stimme:** eigene Nummer oder Business-API, QR-Kopplung im Dashboard, Kontakte per Sprache, echtes Senden nach Freigabe
- [ ] **Phase 2b — weitere Kanäle:** Gmail, Telegram; Kontakte-Import aus Google
- [ ] **Phase 3 — Stimme:** eigene synthetische Stimme über Kokoro/Cartesia-TTS, Wake-Word + Spracheingabe (faster-whisper), Dialogmodus
- [ ] **Phase 4 — Gedächtnis lernt selbst:** Fakten aus Mails/Chats/Kalender extrahieren, semantische Suche, nächtliche „Reflexion“ (Muster, offene Versprechen, Geburtstage)
- [ ] **Phase 5 — Proaktiv:** Morgenbriefing im Sam-Charakter, Tagesplanung, Erinnerungen, Gesundheitsdaten
- [ ] **Phase 6 — Beschützer+:** Datenleck-Monitoring, Geräte-/Kontosicherheit, Notfallprotokoll an Vertrauenspersonen
- [ ] **Phase 7 — Überall:** Desktop-Overlay (Tauri), PWA am Handy, Push-Benachrichtigungen
