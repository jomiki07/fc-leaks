# EA FC Leaks

Web-App mit aktuellen Leaks zu EA FC und Ultimate Team, fürs iPhone gestaltet. Quelle sind öffentliche Beiträge bekannter Leaker auf X, jeder Leak verlinkt seinen Originalbeitrag. Bilder und Texte gehören ihren Urhebern. Kein Angebot von EA.

- `index.html`: die ganze App, ohne Fremdbibliotheken
- `posts.json`, `img/`: Beiträge der letzten 7 Tage
- `tools/update.py`: holt neue Beiträge (`fetch .`) und übernimmt sie (`finish .`)
- `sw.js`, `manifest.webmanifest`, `icons/`: Installation auf dem Home-Bildschirm, `icons/s-*.png` sind die Startbilder je iPhone-Größe, `icons/share.jpg` die Vorschau beim Teilen des Links

Neue Leaks kommen stündlich, der Lauf startet zur Minute 31, kurz nachdem die Quelle ihr 15-Minuten-Kontingent erneuert. Ändert sich das, in `index.html` auch `dueAt` anpassen, sonst stimmt die Angabe „Nächstes Update“ nicht.

Wer `posts.json` von Hand ändert, muss auch `checkedAt` (und `okAt` der Leaker) um mindestens 1 erhöhen. Geräte übernehmen nur Daten, die neuer sind als ihre eigenen.
