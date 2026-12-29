=========================================================================
STUTTERPULSE v5.1.0 - GUIDA RAPIDA
=========================================================================

COSA FA
StutterPulse misura i frametime di un gioco, cerca correlazioni con il
sistema, propone UNA modifica reversibile alla volta e confronta PRIMA e
DOPO con criteri di comparabilita'. Non promette FPS gratis e non puo'
eliminare stutter interno al motore del gioco (traversal/streaming),
shader mai visti prima o limiti fisici di CPU/GPU/disco.

PRIMO AVVIO
1. Estrai tutta la cartella StutterPulse in un percorso semplice,
   per esempio C:\StutterPulse\.
2. Fai doppio clic su 0_DOWNLOAD_EVERYTHING.bat: prepara Python se manca,
   ambiente isolato, PresentMon ufficiale verificato e componenti.
3. Apri l'app desktop con StutterPulse.bat.

CATTURA SIMULATA
Serve a imparare l'interfaccia. E' marcata SIMULATA: non dimostra che un
fix funzioni sul tuo PC e non deve essere usata per decidere un rollback.

CATTURA REALE CON PRESENTMON
1. Scarica PresentMon 2.x x64 dalla pagina ufficiale Intel:
   https://github.com/GameTechDev/PresentMon/releases
2. Copia l'eseguibile CLI, senza rinominarlo in modo ambiguo, in tools\.
   Esempio: tools\PresentMon-2.6.1-x64.exe
3. Avvia il gioco e raggiungi una scena ripetibile.
4. Chiudi StutterPulse normale e apri 3_START_APP_ADMIN.bat.
   L'elevazione serve a PresentMon per leggere eventi ETW.
5. Seleziona il processo esatto del gioco, modalita' Reale e almeno
   30 secondi. Torna subito nel gioco durante il countdown.
6. Ripeti la stessa scena, con stesse impostazioni e percorso, per DOPO.
   Per un verdetto serio servono piu' run: una sola coppia puo' restare
   INCONCLUSIVA se la variabilita' e' alta.

FIX E ROLLBACK
- DRY-RUN e' attivo di default: simula senza modificare il PC.
- Prima di un fix reale StutterPulse salva la transazione di rollback.
- Applica una sola modifica alla volta.
- Se il confronto peggiora o resta inconcludente, usa ROLLBACK.
- Non sospendere mai gioco, anti-cheat, driver, servizi hardware o tool
  che controllano ventole. StutterPulse li blocca, ma il controllo finale
  resta tuo.

ANTI-CHEAT E SHADER
"Nessun anti-cheat noto rilevato" non significa "sicuro al 100%".
StutterPulse non inietta DLL e non legge la memoria del gioco, ma alcuni
anti-cheat possono comunque bloccare strumenti esterni o overlay.
La pulizia cache shader non e' manutenzione ordinaria: puo' peggiorare
temporaneamente gli scatti perche' forza nuove compilazioni. Usala solo
se la diagnosi la indica, a gioco chiuso, e conserva la quarantena per
poter ripristinare. SCSKiller e' opzionale, esterno e non viene avviato
automaticamente; verifica sempre fonte, versione e regole del gioco.

FILE UTILI
- 0_DOWNLOAD_EVERYTHING.bat       prepara tutto la prima volta
- StutterPulse.bat          app desktop normale
- 3_START_APP_ADMIN.bat     app elevata per misura reale PresentMon
- BUILD_EXE.bat          build EXE non firmata con PyInstaller

PRIVACY
Diagnosi e log restano locali. I report sono redatti, ma controllali
sempre prima di condividerli: nomi gioco/processo e caratteristiche PC
possono comunque essere presenti.

LIMITI ONESTI
- La telemetria Python/psutil non equivale a un motore ETW nativo per
  DPC/ISR: le cause sono correlazioni con incertezza, non prove.
- AMD/Intel possono avere meno telemetria live di NVIDIA.
- Frame generation, VRR, cap FPS e overlay possono cambiare la lettura.
- Se il gioco compila shader nuovi o carica asset dal motore, nessuno
  strumento esterno puo' garantire zero scatti.


STATO REALE
- Anti-stutter universale: Minecraft e Roblox sono solo casi di prova;
  nome gioco ed engine non decidono causa o punteggio.
- Sono inclusi sorgenti helper ETW nativo, timeline, motore shader
  originale, benchmark ripetuto, aggiornamenti firmati e packaging.
- Non contiene EXE firmato o helper Windows gia' compilato finche'
  non viene eseguita la modalita' completa del downloader/build.
- La precompilazione shader non dichiara successo senza backend
  Windows nativo verificato, driver e gioco reali.

AVVIO RAPIDO V5.1
Estrai lo ZIP in una cartella normale e fai doppio clic su
StutterPulse.bat. Il launcher prepara l'ambiente isolato, esegue il
controllo rapido e apre l'app desktop. Se manca Python, il launcher richiama il downloader.
PresentMon e helper compilati non sono inclusi in questo ZIP sorgente:
la GUI dichiara il loro stato invece di fingere che siano pronti.


DOWNLOAD AUTOMATICO
Se Python o le dipendenze mancano, fai doppio clic su
0_DOWNLOAD_EVERYTHING.bat. Scarica Python 3.12 ufficiale tramite winget,
prepara .venv/psutil, scarica Intel PresentMon CLI 2.x ufficiale da
GitHub verificando SHA-256 e firma, e installa Visual C++ x64.
Con "0_DOWNLOAD_EVERYTHING.bat full" aggiunge anche CMake e Visual
Studio Build Tools C++ e compila helper ETW/backend shader.
StutterPulse.bat richiama automaticamente il downloader se il primo
controllo trova componenti mancanti.
