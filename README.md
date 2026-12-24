# QR2VR

Bekijk je bouwkundige constructie in VR of AR op de Meta Quest, zonder terminal, commando's of account.

QR2VR heette vroeger *VR-viewer starter*.

Kies je map met VR-modellen (HTML-pagina's), klik op **Start**, en scan de QR-code met je Quest.

## Downloaden

Ga naar **Releases** (rechts op deze pagina) en download `QR2VR-setup.exe`.

Windows toont bij de eerste keer misschien *"Windows heeft uw pc beveiligd"*. Klik dan op **Meer informatie → Toch uitvoeren**. Dat komt doordat de app niet digitaal ondertekend is. De Microsoft Store-versie heeft dat niet.

## Wat heb je nodig?

- Een Windows-computer
- Een Meta Quest 2, 3, 3S of Pro (met een QR-scanner-app, of je typt de link)
- Geen account: de app maakt een gratis Cloudflare-snellink

## Gebruik

1. Kies je hoofdmap met VR-modellen (bv. `C:\VR-modellen`). Modellen mogen elk in een eigen submap staan.
2. Klik op **Start**. De eerste keer downloadt de app eenmalig `cloudflared` (±55 MB).
3. Scan de QR-code met je Quest of typ de link, kies een model en druk op **Start VR** of **Start AR**.

Een vaste link (voor een afgedrukte QR-code of bladwijzer) kan ook: kies **Vaste link** bij *Soort link* (gratis ngrok-account nodig).

Om te testen klik je op **Probeer het voorbeeld**.

Is er een nieuwe versie, dan meldt de app dat zelf.

## Voor wie aan de app werkt

- `vr_starter.pyw` doet het werk: webserver, tunnel, QR-code, Samen.
- `venster/` is de interface (HTML, CSS, JavaScript). Ze draait op een aparte poort die enkel deze computer kan openen, met een sleutel per start. Via de link of QR-code kan niemand erbij.
- Met [pywebview](https://pywebview.flowrl.com) (zit in de installatieversie) krijgt de app een eigen venster. Zonder pywebview opent Edge een venster zonder adresbalk.
- Het lettertype Figtree valt onder de SIL Open Font License (`venster/OFL.txt`).

---

Ontwikkeld in het kader van de masterproef *VR als leerhulpmiddel in bouwkundig onderwijs*.
