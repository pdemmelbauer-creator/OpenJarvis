# Sam einrichten — Stimme (OpenAI) & WhatsApp

Alle Einstellungen sind Umgebungsvariablen. Am einfachsten in eine Datei
`~/.openjarvis/sam.env` schreiben und vor dem Start laden:

```bash
set -a; source ~/.openjarvis/sam.env; set +a
uv run jarvis serve
```

> Die Datei enthält Schlüssel: `chmod 600 ~/.openjarvis/sam.env`, nie committen.

## 1. Stimme — OpenAI

```bash
OPENAI_API_KEY=sk-...                 # platform.openai.com → API keys
SAM_TTS_BACKEND=openai_tts            # automatisch, sobald OPENAI_API_KEY gesetzt ist
SAM_TTS_MODEL=gpt-4o-mini-tts         # steuerbares Modell (Sprechstil per Anweisung)
SAM_TTS_VOICE=sage                    # Alternativen: marin, cedar, coral, nova, ash, verse …
# SAM_TTS_INSTRUCTIONS="…"            # optional: eigener Sprechstil
```

Standard-Sprechstil (in `src/openjarvis/sam/core.py`): ruhig, präzise, warm,
gleichmäßiges Tempo, klares Deutsch. Im Browser kommt noch Sams Klangkette dazu
(Präsenz, leichter Chorus, kurzer Raumhall). Wiederholte Sätze werden zwischengespeichert,
das spart API-Kosten.

**Kosten:** `gpt-4o-mini-tts` kostet nur Bruchteile eines Cents pro Satz. Bei normaler
Nutzung bleibt das im niedrigen Euro-Bereich pro Monat.

Ohne Schlüssel oder bei einem Fehler spricht Sam automatisch mit der Browser-Stimme weiter.

## 2. WhatsApp

### Variante A — deine eigene Nummer (`linked`)  ← damit Sam *deine* Chats sieht

```bash
SAM_WHATSAPP_MODE=linked
# SAM_WHATSAPP_AUTH_DIR=~/.openjarvis/whatsapp-auth   (optional)
```

Voraussetzung: Node.js 22+. Beim ersten Start baut OpenJarvis die Bridge selbst.
Im Dashboard erscheint ein QR-Code, und Sam sagt dir, was zu tun ist:
**WhatsApp → Einstellungen → Verknüpfte Geräte → Gerät hinzufügen → Code scannen.**
Die Kopplung bleibt gespeichert.

⚠️ **Inoffiziell.** Das läuft über das Web-Protokoll (Baileys). WhatsApp kann Konten
einschränken, die automatisiert wirken. Sam hält das Risiko klein:

- antwortet nur in bestehenden Chats, schreibt niemanden von selbst an
- Gruppen: nur mitlesen (Stufe 0)
- unbekannte Nummern: nur melden
- Standard ist **Entwurf**: nichts geht ohne dein „Senden“ raus

Wenn du selbst am Handy in einem Chat antwortest, verwirft Sam seinen Entwurf für
diesen Chat automatisch.

### Variante B — offizielle Business-API (`cloud`)

Robust und regelkonform, aber eine **eigene Nummer**: Leute müssen *diese* Nummer anschreiben.

```bash
SAM_WHATSAPP_MODE=cloud
WHATSAPP_ACCESS_TOKEN=...          # Meta App → WhatsApp → API Setup (dauerhaft: System-User-Token)
WHATSAPP_PHONE_NUMBER_ID=...
WHATSAPP_VERIFY_TOKEN=<frei gewählt>
WHATSAPP_APP_SECRET=...            # App-Einstellungen → Allgemein → App-Geheimschlüssel
```

Webhook in der Meta-App: `https://<deine-öffentliche-adresse>/webhooks/sam/whatsapp`,
Feld `messages` abonnieren. Für eine öffentliche HTTPS-Adresse zum Beispiel
`cloudflared tunnel --url http://localhost:8000`.

Nicht gleichzeitig den alten Webhook `/webhooks/whatsapp` verwenden, sonst antwortet der
normale Chat-Agent an Sams Sicherheitsregeln vorbei.

## 3. Kontakte

Sam behandelt nur **bekannte Kontakte** nach deinen Autonomiestufen. Unbekannte werden
gemeldet. Wenn Sam eine unbekannte Nummer ansagt, sag:

> „Sam, speichere den Kontakt als Markus.“

Als Betrug eingestufte Nummern lehnt Sam dabei ab.

## 4. Empfohlener Start

1. Eine Woche auf Stufe 2 (Entwurf) lassen und Sams Entwürfe prüfen.
2. Danach: „Sam, Autonomie für WhatsApp auf drei.“ Dann erledigt Sam Routine selbst.
