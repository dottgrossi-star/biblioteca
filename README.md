# Biblioteca

Programma per il catalogo dei libri. **Il catalogo è un file Excel**
(«Catalogo completo», «RICERCA LIBRI», «Titoli con più voci», «Legenda»): il programma lo legge e lo
aggiorna mantenendo colonne, ordine e formule, e lo si può sempre aprire con Excel o Numbers. Si usa dal browser, come la
Cartella Clinica.

## Installazione su un altro computer

Il programma è gratuito e chiunque può usarlo per la propria biblioteca: i dati restano sul suo
computer, non vengono mai inviati a GitHub né ad altri.

**Mac**: aprire il Terminale (Cmd + barra spaziatrice, scrivere «Terminale», Invio), incollare questa
riga e premere Invio:

```
curl -fsSL https://raw.githubusercontent.com/dottgrossi-star/biblioteca/main/installa_mac.sh | bash
```

Il programma viene messo in *Documenti → biblioteca* e si apre da solo. Installato così, macOS non
blocca il file di avvio. Se manca Python, il Mac propone di installare gli «strumenti per gli
sviluppatori»: accettare e poi incollare di nuovo la stessa riga.

**Windows**: installare Python da [python.org](https://www.python.org/downloads/); scaricare il
programma da GitHub (*Code → Download ZIP*), estrarre la cartella e fare doppio clic su
`avvia_windows.bat`.

Al primo avvio si sceglie se **iniziare con un catalogo vuoto**, con le stesse colonne, gli stessi
fogli e le stesse regole (inventario «progressivo-anno» che parte da 1, avviso dei doppioni,
controlli), oppure se caricare un file Excel che ha già la struttura del catalogo.

## Avvio

- **Mac**: doppio clic su `Avvia Biblioteca.command` (la prima volta installa i componenti: serve
  internet e Python 3).
- **Windows**: doppio clic su `avvia_windows.bat`.
- Si apre il browser su `http://127.0.0.1:8100/`. Finché il programma è aperto il Mac non va in stop,
  così iPad e telefoni possono raggiungerlo.

Il catalogo è il file `dati/catalogo.xlsx` (le altre biblioteche in `dati/biblioteche/2` e `3`), scaricabile da *Impostazioni → Scarica il catalogo Excel*.

## Aggiornamenti

*Impostazioni → Controlla aggiornamenti*: mostra le novità e con «Aggiorna ora» installa la nuova
versione e riavvia il programma (su Windows lo si chiude e riapre a mano). Quando c'è una versione nuova
compare l'avviso «aggiornamento» accanto a *Impostazioni* nel menu. La cartella `dati` (catalogo,
copie di sicurezza, chiavi, certificati) non viene mai toccata e prima di aggiornare si fa una copia
del catalogo; la versione precedente resta in `versione_precedente/`. Non serve nessun account GitHub.
Se il programma è stato scaricato con `git clone`, l'aggiornamento fa `git pull`.

## Cosa fa

- **Catalogo**: ricerca immediata in tutte le colonne; come in Excel si ordina cliccando sul nome di
  una colonna (con il tasto Maiuscole anche su più colonne: per esempio per Posizione e poi per
  Autore), si filtra colonna per colonna, si scelgono le colonne da vedere e si scarica la vista in
  Excel. Cambia solo la vista: il file del catalogo resta ordinato per autore e titolo. Clic su un
  libro per correggerlo o eliminarlo.
- **Fino a tre biblioteche** nello stesso programma (*Impostazioni → Biblioteche*), ognuna con il suo
  catalogo Excel, le sue copie di sicurezza e la sua numerazione d'inventario; si passa dall'una
  all'altra dal menu in alto a sinistra. Anche nell'app per iPad e telefoni si sceglie la biblioteca.
  Una biblioteca tolta dall'elenco non viene cancellata (resta in `dati/biblioteche_archiviate`).
- **Nuovo acquisto**, nello stesso formato delle voci esistenti:
  - **numero di inventario proposto da solo**: il progressivo successivo più l'anno di registrazione
    (dopo `2037-2024` viene `2038-2026`). Si può scrivere un altro numero, oppure lasciarlo vuoto e
    completarlo dopo (i libri senza numero si ritrovano in *Controlli*);
  - ordinamento per autore e titolo come nel foglio: il nuovo libro viene inserito al suo posto,
    le righe esistenti non si spostano;
  - colonne *N. voci con stesso titolo*, *Tipo relazione*, *Altre voci collegate* e il foglio
    *Titoli con più voci* aggiornati da soli; i conteggi della *Legenda* pure;
  - **avviso se il libro sembra già in catalogo** (stesso ISBN o stesso titolo) e blocco se il
    numero di inventario è già usato;
  - «Salva e inserisci un altro» tiene la stessa posizione e lingua, per inserire di seguito
    i libri di uno stesso scaffale.
- **Controlli**: elenco di quello che non torna nel catalogo (numeri di inventario ripetuti o fuori
  sequenza, libri senza numero, ISBN incompleti, copie doppie nella stessa riga, numeri mancanti), con
  il collegamento per correggere e il pulsante per scaricarlo in Excel e usarlo davanti agli scaffali.
- **Copia di sicurezza** del file prima di ogni modifica (le ultime 60, in *Impostazioni*).

## Più libri insieme: eliminare o spostare

Nel Catalogo le caselle a sinistra scelgono più libri (quella in alto sceglie tutti i libri mostrati, anche con i
filtri; con il tasto Maiuscole si sceglie un intervallo). In basso compare una barra per **eliminarli** o
**spostarli in un'altra biblioteca**. Spostando, le colonne aggiunte compilate vengono aggiunte anche nell'altra
biblioteca, i file collegati (PDF…) vengono copiati, e per il numero di inventario si sceglie se tenere quello
attuale o dare i numeri nuovi della biblioteca di arrivo. Prima di ogni modifica resta una copia di sicurezza.
Se la biblioteca ha la colonna *Tipo*, la stessa barra serve anche a **cambiare il tipo** delle voci scelte (per
esempio da Libro ad Articolo, o viceversa): cambia solo il tipo, gli altri dati restano. Dalla linguetta «Libri» il
programma propone «Articolo», da «Articoli e capitoli» propone «Libro».

## Importa una cartella di PDF

*Importa PDF* nel menu: si sceglie una cartella del Mac (con *Scegli…* o scrivendone il percorso), anche con
sottocartelle tematiche, il cui nome diventa l'*Argomento*. Per ogni documento (PDF, ePub, Word, Pages…) la Biblioteca propone autore,
anno, titolo e il resto, cercando in quest'ordine:

- il **DOI** nelle prime pagine (quasi tutti gli articoli): i dati esatti arrivano da Crossref;
- l'**ISBN** (i libri): dai cataloghi in rete, come per i nuovi acquisti;
- il titolo e l'autore scritti **dentro il PDF**, se sensati;
- il **nome del file** («Rossi 2001 - Titolo», «Rossi (2001) Titolo»…).

Nella pagina di revisione si correggono le proposte e si tolgono i file da non importare; i file già presenti
nella biblioteca (identici) sono segnalati e non scelti. Con *Importa i file scelti* ogni file entra nella
cartella `documenti` con un nome uniforme, **«Cognome Anno - Titolo.pdf»** (due autori «Rossi e Bianchi», più di
due «Rossi et al.», solo il titolo prima dei due punti), copiato o spostato a scelta: spostando, l'originale
si toglie solo dopo che il catalogo è stato salvato. La voce va nel catalogo con *Dove si trova* «Mac», il
*Formato* (se la colonna c'è) e il collegamento al file. Serve una colonna di tipo collegamento, come
*Versione elettronica* del modello «Biblioteca personale». Le proposte restano salvate: si può chiudere
la pagina e riprendere dopo.

**Documenti Pages.** Entrano anche i file `.pages`. Il loro testo non si legge (salvo i documenti meno recenti,
che contengono un'anteprima PDF), quindi di solito si riconoscono dal nome del file e il resto si completa nella
revisione: per un riconoscimento migliore conviene esportarli prima in PDF (*File → Esporta in → PDF*). Un
documento Pages salvato come «pacchetto» (una cartella che il Finder mostra come un file) entra in `documenti`
nel formato a file unico di Pages, perché in `documenti` ci sono solo file. Il *Formato* è «altro», come per i
file Word.

**Articoli: rivista, volume e numero, DOI.** I dati della pubblicazione vanno nelle colonne *Tipo* (Libro,
Articolo, Capitolo di libro), *Rivista*, *Volume e numero* e *DOI* (con questi nomi le legge anche Cartella
Clinica). Se fra i documenti importati ci sono articoli e la biblioteca non ha ancora queste colonne, la Biblioteca
le aggiunge (dalla colonna R in poi, come tutte le colonne aggiunte) e compaiono nella scheda di ogni voce.

**Completa i dati dei documenti già importati:** vedi «Completa dal web i campi vuoti» qui sotto (dal DOI
scritto nel file, quando c'è).

## Completa dal web i campi vuoti

In **Controlli → Completa dal web i campi vuoti** (o dalla pagina Importa PDF) la Biblioteca cerca in rete le voci a
cui manca qualcosa: per i libri editore, ISBN, anno, pagine e lingua; per gli articoli rivista, volume e numero, DOI e
anno.

- **Libri:** dall'ISBN, se c'è; altrimenti per titolo e autore nel Servizio Bibliotecario Nazionale (OPAC SBN) e, se
  lì non ci sono, in Google Books. Le opere in più volumi («OPERE VOLUME PRIMO», «VOL. 2», «TOMO III») si cercano
  volume per volume. Un libro ha spesso molte edizioni: se editore e anno già scritti indicano una sola edizione la
  proposta è «sicura», altrimenti si sceglie l'edizione da un elenco (o nessuna).
- **Articoli e capitoli:** in Crossref, dal DOI se c'è, dal DOI scritto nel file collegato, altrimenti per titolo,
  autore e anno («sicura» se titolo e autore corrispondono bene, altrimenti «probabile», da controllare).

La ricerca va in sottofondo (due o tre secondi per voce; si può fermare) e alla fine le proposte si rivedono: le
sicure sono già spuntate. Si scrivono solo i campi vuoti: autore, titolo e quello che c'è già non cambiano, i file
non si toccano, e prima di salvare si fa la solita copia di sicurezza. Le voci già cercate o rivedute non si
ripropongono, salvo con «Cerca di nuovo anche le voci già cercate». Ai cataloghi in rete si mandano solo titolo, autore
e anno (o ISBN e DOI). Lo stato della ricerca è in `completamento.json`, nella cartella della biblioteca.

## Libri e articoli nello stesso catalogo

Quando una biblioteca ha la colonna *Tipo* (Libro, Articolo, Capitolo di libro), libri e articoli restano nello
stesso catalogo, ma ognuno si presenta a modo suo:

- **nella scheda** si vedono i campi del tipo scelto: per i libri editore, ISBN, pagine, serie e inventario; per gli
  articoli rivista, volume e numero e DOI; per i capitoli tutti. Cambiando il tipo i campi cambiano subito. Un campo
  già compilato si vede sempre, e i campi nascosti non perdono i dati. Le voci senza tipo contano come libri;
- **nel catalogo** ci sono le linguette **Tutti · Libri · Articoli e capitoli**, ognuna con le sue colonne
  (scelte con «Colonne» e ricordate per ciascuna linguetta). La ricerca vale nella linguetta aperta.

Il file Excel non cambia: stesse colonne, stessi nomi, letti come sempre da Cartella Clinica.

## Colonne di ciascuna biblioteca

In **Impostazioni → Colonne di questa biblioteca** ogni biblioteca ha le sue colonne:

- **nascondere** quelle che non servono (Autore, Titolo, Editore, ISBN, Anno, Lingua e Pagine ci sono sempre);
  una colonna nascosta non perde i dati;
- **cambiare il nome** con cui compaiono (per esempio «Posizione» → «Dove si trova»); nel file Excel le colonne di
  sempre mantengono il loro nome;
- **aggiungerne di nuove**, di tipo testo, testo lungo, sì/no, valutazione da 1 a 5, scelta da un elenco, data,
  numero o collegamento (indirizzo internet, DOI o file PDF/ePub copiato nella cartella `documenti` della
  biblioteca). Nel file Excel stanno dopo le colonne di sempre (dalla colonna R).

Senza la colonna Inventario il programma non propone numeri e i controlli riguardano solo gli ISBN.
Creando una biblioteca si può partire dal modello «Biblioteca personale (libri e articoli)»: senza inventario,
con tipo, rivista, volume e numero, DOI, argomento, letto, valutazione, sinossi/tema e versione elettronica.
Il modello «Libri e articoli» aggiunge invece solo tipo, rivista, volume e numero e DOI, senza nascondere né
rinominare niente: va bene per la biblioteca dello studio quando ci entrano anche articoli.

## Il numero di inventario

È «progressivo-anno»: il progressivo non ricomincia mai (nel 2012 è stato inventariato il fondo
esistente, numeri 2–1045; gli acquisti successivi proseguono da 1756), l'anno è quello in cui il libro è
stato registrato in biblioteca. Non è lo scaffale (colonna *Posizione*) né l'anno di pubblicazione.

## Inserimento automatico

| Come | Cosa serve | Note |
|---|---|---|
| **Lettore di codici a barre** USB o Bluetooth | un lettore qualsiasi (20–40 €) | si passa il codice sul libro: i dati compaiono nel modulo. Il più rapido per molti libri |
| **Scrivere l'ISBN** e premere Invio | – | |
| **Inquadrare il codice** con la fotocamera | webcam del computer | dal vivo funziona sul computer dove gira il programma |
| **Foto del codice a barre** | iPad o telefono | si scatta la foto del retro del libro; il codice viene letto nel browser |
| **Foto del libro** (frontespizio, colophon) | chiave API di Anthropic | per libri senza codice a barre o non trovati; vedi sotto |

Con l'ISBN i dati vengono cercati in internet: prima nel catalogo delle biblioteche italiane
(OPAC SBN), che conosce quasi tutti i libri pubblicati in Italia, poi in Google Books e Open Library.
Sono scritti nello stile del catalogo: autore «Winnicott D. W.» (o «Rinaldi L. - a cura di»), titolo
in maiuscolo con il sottotitolo dopo i due punti, editore nella forma già usata nel catalogo
(«Raffaello Cortina ed. Milano»), anno, pagine, lingua e, se c'è, «Traduzione a cura di …» in Note 2. **Posizione** e **inventario** restano da decidere a chi inserisce; i campi compilati in
automatico sono evidenziati in verde da controllare prima di salvare.

I libri vecchi senza ISBN e alcune piccole edizioni non si trovano: in quel caso si compila a mano
oppure si usa la foto del libro.

### Foto del libro (facoltativa)

I dati (autori o curatori, titolo, editore, città, anno, ISBN, collana, titolo originale e
traduttore, messi in *Note 1* e *Note 2* come nelle voci esistenti) vengono letti da Claude,
il servizio di intelligenza artificiale di Anthropic. Serve una chiave API (console.anthropic.com
→ API Keys) da incollare in *Impostazioni*; il costo è di pochi centesimi per libro. Le foto vengono
inviate ad Anthropic solo quando le si sceglie con «Foto del libro»; tutto il resto funziona senza.

## App per iPad e telefoni (anche lontano dal Mac)

iPad, iPhone e telefoni Android installano l'app della biblioteca sulla schermata Home. L'app tiene
sul dispositivo una copia del catalogo e funziona **anche senza il Mac**:

- consultazione e ricerca nel catalogo;
- inserimento dei nuovi acquisti con foto o inquadratura del codice a barre, oppure con l'ISBN. Se il
  dispositivo ha internet i dati si compilano da soli (dal Mac anche con il catalogo SBN; senza il Mac
  solo Google Books e Open Library, perché SBN non risponde direttamente alle app), altrimenti si
  scrivono a mano; numero di inventario proposto e avviso dei possibili doppioni anche offline;
- i libri inseriti restano in «Da inviare» e vengono **registrati nel catalogo Excel del Mac** appena
  l'app lo raggiunge (stesso Wi-Fi, programma aperto), oppure con «Sincronizza». Nello stesso momento
  l'app riceve la copia aggiornata del catalogo.

Se nel frattempo il numero di inventario scelto sul dispositivo è stato usato da un altro libro (inserito
sul Mac o da un altro dispositivo): se era il numero proposto dall'app, il libro riceve il primo numero
libero e l'app avvisa di correggere l'etichetta; se era stato scritto a mano, il libro viene registrato
senza numero, da assegnare dal Mac. Un libro salvato senza numero resta senza numero. Un libro inviato due volte (per esempio se la risposta del Mac si è persa) viene registrato
una volta sola. La foto del frontespizio funziona solo collegati al Mac, dove resta la chiave API.

**Configurazione, una volta per dispositivo:** con il programma aperto sul Mac, dal dispositivo collegato
allo stesso Wi-Fi apri l'indirizzo `http://…:8100/dispositivi` scritto nella finestra del Terminale
(oppure, sul Mac, il menu *iPad e telefoni*). La pagina guida a installare il certificato della
biblioteca (serve perché l'app funzioni senza il Mac) e ad aggiungere l'app alla schermata Home.

## Collegamento con Cartella Clinica

Cartella Clinica, sullo stesso Mac, **legge** il catalogo (senza mai scriverlo) per le fonti dei suoi
approfondimenti e apre i file di `documenti`. Gli accordi sono nel documento *COLLEGAMENTI.md* di Cartella
Clinica; in breve, restano com'erano: il foglio «Catalogo completo» con le intestazioni nella riga 1, i nomi
delle colonne (Autore, Titolo, Data, Editore, ISBN, Posizione, Tipo, Rivista, Volume e numero, DOI, Argomento,
Formato, Letto, Sinossi / tema, le colonne di tipo collegamento), i collegamenti `documenti/<nome>` e i nomi dei
file già assegnati, `biblioteche.json` e le cartelle delle biblioteche. Prima di cambiare uno di questi si
adegua Cartella Clinica.

## Note

- Si può aprire `dati/catalogo.xlsx` con Excel o Numbers, ma **non modificarlo mentre si
  inseriscono libri dal programma**: le modifiche dell'uno cancellerebbero quelle dell'altro. Se il
  file viene corretto a mano, ricaricarlo da *Impostazioni*.
- La cartella `dati/` non va nel repository.

## Prove automatiche

```
pip install -r requirements.txt pytest
python -m pytest tests
```
