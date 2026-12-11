
## Telefono (app Android)

Impostazioni → **Pulizia del telefono**. Codice: `data/PhoneCleanup.kt` (analisi) e
`ui/screens/PhoneCleanupScreen.kt` (schermata).

- **Permessi**: `READ_MEDIA_IMAGES` e `READ_MEDIA_VIDEO` da Android 13; `READ_EXTERNAL_STORAGE` fino ad
  Android 12. Li chiede solo quando premi «Analizza».
- **Doppioni**: raggruppa per dimensione, poi confronta l'impronta SHA-256 (tutto il file fino a 50 MB; per i
  file più grandi il primo e l'ultimo MB più la dimensione). Resta il più vecchio. Preselezionati.
- **Foto quasi uguali**: foto scattate a meno di 2 minuti l'una dall'altra con un dHash a 64 bit della miniatura
  che differisce al massimo di 6 bit. Resta la più grande. Non preselezionate: le guardi tu.
- **Video grandi** (oltre 300 MB): solo da guardare, non preselezionati.
- **Download vecchi e APK**: oltre 180 giorni, e ogni APK. Solo fino ad Android 12, perché da Android 13 le app
  non vedono i download delle altre.
- **Cancellare**: `MediaStore.createTrashRequest` (Android 11 e successivi). Android mostra la sua conferma e
  tiene i file nel suo cestino per 30 giorni. Su Android più vecchi l'app lo dice e non cancella.
- Tutto resta sul telefono: al server non arriva nessun file e nessun nome.
