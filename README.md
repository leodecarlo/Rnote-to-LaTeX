# Rnote to LaTeX 2.3

Applicazione desktop per Windows che converte una scheda `.rnote` in un sorgente LaTeX autonomo e un PDF. Puoi conservare la grafia originale in locale oppure usare Codex per ottenere testo, formule e diagrammi modificabili.

## Avvio dal repository

1. Scarica ed estrai lo ZIP da GitHub oppure clona il repository con `git clone https://github.com/leodecarlo/Rnote-to-LaTeX.git`.
2. Installa Python con Tkinter e rendi disponibili `python` e `pythonw.exe` nel `PATH`. La versione usata sul PC di sviluppo è Python 3.14. Installa Pillow con `python -m pip install Pillow`.
3. Per generare il PDF installa una distribuzione LaTeX come TeX Live con `pdflatex` nel `PATH`, i pacchetti standard, Latin Modern, `adjustbox`, TikZ e `titlesec`. Se la compilazione finale non riesce, l'app conserva il sorgente e segnala il problema.
4. Per le due modalità modificabili serve anche Codex con una sessione attiva. Per esportare offline scegli **Handwritten pages**.
5. Apri `Open Rnote to LaTeX.cmd` oppure esegui `python -B rnote_to_latex.py --choose` dalla cartella del progetto.

## Esportazione

Scegli una scheda `.rnote`. La finestra indica il numero di pagine e l'orientamento rilevato. Puoi cambiare scheda con **Open Rnote…**.

1. Lascia selezionato **Checked + TikZ** per controllare i calcoli e ottenere diagrammi modificabili.
2. Premi **Export .tex + .pdf…** e scegli la cartella e il nome. L'app propone il suffisso `_TikZ` per distinguere il risultato dalle altre esportazioni.
3. Conferma l'invio a OpenAI tramite il tuo account Codex. L'app elabora una pagina alla volta. In basso vedi la fase, la pagina e il tempo trascorso.
4. Usa **Open PDF** per leggere il risultato o **Open output folder** per accedere anche al sorgente LaTeX.

## Quale modalità scegliere

- **Checked + TikZ** trascrive la scheda e ricostruisce i disegni con codice TikZ. I disegni sono schematici. Per brevi passaggi illeggibili l'app può riprodurre i tratti di penna originali in TikZ, con uno spessore medio per tratto. Per figure complesse o frammenti che non si possono isolare in questo modo usa un ritaglio della pagina.
- **Editable LaTeX** segue le stesse regole di trascrizione e usa ritagli originali per i disegni.
- **Handwritten pages** incorpora le immagini delle pagine originali ed è interamente offline.

Le due modalità modificabili correggono i refusi e gli errori scientifici riconoscibili, direttamente nel testo e nelle formule. L'app conserva la lingua, la formulazione, le annotazioni originali e i passaggi scritti. Non aggiunge note editoriali. Le correzioni automatiche possono essere imprecise. Controlla in particolare segni, unità, indici e disegni. Solo i disegni ricostruiti in TikZ permettono di correggere le etichette. Le immagini incorporate conservano il contenuto originale.

Tutte le modalità salvano solo due file, il sorgente LaTeX e il PDF A4, in orizzontale o verticale secondo il formato della scheda. Il sorgente incorpora le immagini compresse e si può spostare e ricompilare con pdfLaTeX senza cartelle di supporto. Con pagine manoscritte o molte immagini il file può essere più grande. L'impaginazione può cambiare e una pagina molto densa può richiedere più di un foglio. Le vecchie esportazioni con immagini esterne richiedono ancora i loro file finché non vengono convertite.

## Impaginazione automatica

In **Checked + TikZ** e **Editable LaTeX** l'app cerca l'inizio della soluzione sulla pagina successiva a un esercizio. Prova in locale diverse impaginazioni con pdfLaTeX, tenendo conto delle formule e dei disegni. Riunisce le due pagine quando il contenuto occupa al massimo il 90% dell'altezza utile e non supera i margini. Per accorpare le pagine mantiene il corpo del testo ad almeno 11 punti. In orizzontale può usare due o tre colonne. Dove c'è spazio ingrandisce il testo e i diagrammi.

Se la soluzione è lunga o l'app non riconosce l'inizio della soluzione, le pagine restano separate. La numerazione nell'anteprima e negli avvisi si riferisce alla scheda Rnote. Le pagine vuote, quelle conservate come immagini e la modalità **Handwritten pages** mantengono le interruzioni originali.

## Interrompere e riprendere

- **Stop** o **Esc** interrompe il lavoro in corso. Se la scheda resta aperta, premi di nuovo **Export .tex + .pdf…** nella stessa modalità per riutilizzare le pagine completate. La pagina interrotta riparte dall'inizio.
- La **X** interrompe il lavoro e chiude la finestra. Le pagine tenute solo in memoria vanno rielaborate alla prossima apertura. I file già salvati restano disponibili. L'interruzione locale non ritira le richieste già inviate al servizio.
- Se Codex non riesce a convertire una pagina, l'app prova una seconda volta e, se necessario, conserva l'immagine originale con un avviso. Una nuova esportazione nella stessa sessione riprova le pagine mancanti.

Le due modalità modificabili usano la sessione del programma Codex e richiedono la connessione. Dopo la conferma, il programma invia a OpenAI l'immagine di ciascuna pagina da elaborare e il testo di un massimo di due pagine precedenti della stessa scheda, per verificare i dati degli esercizi che continuano su più pagine.

## Collegamento Windows e compatibilità

Sul PC di sviluppo puoi cercare **Rnote to LaTeX** nel menu **Start → Productivity**. Su un altro PC il collegamento è facoltativo e va creato manualmente.

Il lettore locale è stato provato sulle schede Rnote 0.13.1 delle settimane 4 e 11. Approssima il tratto della penna e omette la quadrettatura. Formati o tratti non supportati vengono segnalati all'apertura.
