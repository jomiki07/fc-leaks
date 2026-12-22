# EA FC Leaks

Web-App mit aktuellen Leaks zu EA FC und Ultimate Team, fürs iPhone gestaltet. Quelle sind öffentliche Beiträge bekannter Leaker auf X, jeder Leak verlinkt seinen Originalbeitrag. Bilder und Texte gehören ihren Urhebern. Kein Angebot von EA.

- `index.html`: die ganze App, ohne Fremdbibliotheken
- `posts.json`, `img/`: Beiträge der letzten 7 Tage
- `tools/update.py`: holt neue Beiträge (`fetch .`) und übernimmt sie (`finish .`)
- `sw.js`, `manifest.webmanifest`, `icons/`: Installation auf dem Home-Bildschirm
