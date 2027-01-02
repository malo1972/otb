# Opening Tree Builder (OTB)

![](screenshot.png)


## What is it?

The Acronym **OTB** (Opening Tree Builder) is a tribute to "Over The Board" chess.

OTB lets you build and train your opening repertoire - saved to a universal polyglot file.    
The polyglot format has many advantages over PGN: detection of transpositions, weigth of branches and many more: https://chessprogramming.org/PolyGlot

OTB offers a $\color{#00FF00}{\text{view-mode}}$, where moves that you enter in the chessboard are **NOT** saved.

In $\color{#FF0000}{\text{build-mode}}$ every move you enter is immediately saved to the polyglot file without additional user interaction.   

**<ins>Save a line</ins>**: moves that are not in your book are red in the move list. Right-click a move there and choose *Save line to book up to here*, in view-mode or build-mode: after a question, all moves up to this one that are missing are added. Moves already in the book stay as they are, and their weight doesn't change. *Undo* in the message below takes the new moves out again. In the Android app, the red moves are in the line above the board: a long press on a move there does the same, and when the position on the board is beyond your book, *Save line* appears in place of the book moves.

**<ins>Book color</ins>**: A polyglot repertoire-file is normally built for one side. When you create a book you choose **White**, **Black** or **Both**.   
The color is stored inside the book file and shown within its file name (`W_`, `B_` or `WB_`) and the statusbar.\
Change it via <kbd>File</kbd> &rarr; <kbd>Set Book Color</kbd>

**<ins>PGN-Import</ins>**: You can expand your opening tree by importing PGN-files via <kbd>File</kbd> &rarr;   <kbd>Import PGN</kbd>.
Before import you can tick one or more players and choose a color: then only these games are imported.

**<ins>Deletion</ins>** is done via right-click on a move (only in build-mode).   
CAUTION: all attached branches to follow behind that node will also be deleted.  

**<ins>Move-Weight</ins>**:
Is incremented with each import or entry in build-mode. Right-click also lets you edit a move's weight. It represents the players priority and the move-list is sorted by this value.   

**<ins>Transpositions</ins>** are chess positions, that can be reached by different move orders. A move that leads to a transposition gets a red merge mark in the score sheet.  
Right-click that move and choose *Transpositions* to see all move orders leading there.\
Left-click a transposed line or use the cursor up/down keys to load it to the editor, right-click to copy it as PGN.

**<ins>Opening names</ins>**: the status bar shows the name and ECO code of the opening the current line is in, e.g. *Ruy Lopez: Morphy Defense (C70)*. It follows the most specific name along the line, also after a transposition. Hovering a book move shows the opening that move leads to. In the Android app, view mode shows it below the board. Names from [Lichess' opening table](https://github.com/lichess-org/chess-openings) (public domain).

**<ins>Notes</ins>**: every position can have a note. It belongs to the position, whatever the move order, and is shown in every mode. Click into the note box and type, in any mode; it is saved by itself. On Android the note is in the field below the board, under the opening's name: tap it and type. Longer texts scroll. On short screens the field has one line, with a small mark if the position has a note: tap it to open the field, tap again to write. While you write during training, OTB waits with the next move.

**<ins>Training rounds</ins>**: Train starts from the position on the board and asks every line from there once. *3/17* means that 3 of 17 lines are trained. Go to any position of your book and switch to Train to practise just the lines after it; a green flag marks the move the training started after. The lines you know least come first. A line counts once you got through it without a mistake or a hint; otherwise it comes again at the end. If you have two moves of your own in a position, both are trained: when all lines after one of them are done, OTB asks for your other move. When several move orders reach the same position, the lines after it are asked once, and the other move orders end there. A trained line counts from every position it can be reached from, in Train and in Stars. When all lines are trained, *New Round* starts them again. The round is kept on each device when you close OTB; it is not synced.

**<ins>Star lines</ins>**: mark lines you tend to forget. Right-click one of your own moves (the book's color) in the book list and switch *★-move* on or off. The move gets a filled star at the right of its field; every move after it is on the star line and shows an outlined star. On Android, the star button (next to the engine button) stars the move that led to the position on the board, in any mode: the star is solid gold on a starred move, gold and hollow further along a star line, and white otherwise; moves on star lines get a golden frame in the book strip. Train mode asks star lines early in a round, even once you know them well. When you find the first move of a star line in train mode, a star flashes on the board. The mode *Stars* (with a lime star) trains nothing but your star lines: in training rounds of their own, and your moves count as right only if they stay on the way to a star. Stars are saved in the book file and kept when you reset the training progress.

**<ins>Sync Books</ins>**: keep your White and Black books the same on all your devices (desktop and Android) through your Google Drive. Choose <kbd>File</kbd> &rarr; <kbd>Sync Books</kbd> (<kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>S</kbd>; Android: Menu &rarr; Books &rarr; Sync Books). The first time, OTB opens Google's page in your browser: choose your Google account and allow access (on Android, Google's own window asks). Do this once on each device. On a device that doesn't have your books yet, choose <kbd>File</kbd> &rarr; <kbd>Open from Google Drive…</kbd> (Android: Menu &rarr; Books &rarr; Open from Google Drive): it lists the books in your Drive, and the one you pick is copied to the device with its notes and stays in sync. OTB also offers this list by itself when you sign in on a device without books. If you run OTB from source, signing in needs a Google client secret of its own, which isn't in the repository (see `core/otb_sync.py`); the installer and the snap include it. Once signed in, OTB syncs by itself: at startup, about 10 seconds after your last change (during a long training once a minute), when you close it, and on Android also when you leave the app and come back to it. You can go on working meanwhile. The cloud next to the book symbol (in the status bar; on Android at the top right) always tells the state: a green cloud with a tick when synced, a turning circle while syncing, an amber cloud with an arrow when something changed and is not synced yet, a grey crossed-out cloud when offline, and a red cloud with an exclamation mark when a sync failed or OTB has a question for you (then sync by hand). On the desktop, hover it to read the state in words; syncing by hand shows the details of a problem. OTB uses only a hidden folder of its own in your Drive: it can't see your other files, and the books don't clutter your Drive (they count towards its storage, a few hundred kilobytes). Changes from both sides are merged move by move: new and deleted moves, weights, stars, training progress and notes. Where both devices changed the same thing, the higher weight, the more recent training and both note texts are kept (only the longer text if it contains the other). If one device deleted a line while the other worked on part of it (e.g. the Sicilian deleted on the PC, the Najdorf trained on the phone), the part worked on is kept together with its moves from the start; the rest of the line stays deleted. If the book on Drive is a different book than yours, OTB asks whether to merge them, keep yours or take Drive's. If a sync would delete unusually many moves on all your devices (more than 20 and over 5% of the book, or more than 100), e.g. because you put an old copy of the book in its place, OTB asks first whether to keep them or delete them everywhere. Such questions wait until you sync by hand; until then the cloud is red. <kbd>File</kbd> &rarr; <kbd>Google Drive…</kbd> (Android: Menu &rarr; Books &rarr; Google Drive) shows whether you are signed in and signs you out; you can also withdraw the access in your Google account (*Security* &rarr; *Third-party apps*).

**<ins>Keyboard</ins>** (desktop): <kbd>V</kbd> view mode, <kbd>B</kbd> build mode, <kbd>T</kbd> train mode, <kbd>S</kbd> Stars mode, <kbd>F</kbd> flip the board, <kbd>E</kbd> engine on/off, <kbd>H</kbd> hint in train mode, <kbd>&larr;</kbd> <kbd>&rarr;</kbd> one move back or forward, <kbd>Home</kbd> <kbd>End</kbd> to the start or end of the line. Click into the note box to write a note: the keys then go to the note until you click anywhere else or press <kbd>Esc</kbd>.

**<ins>Board without arrow</ins>** (Android): slide the book moves below the board one step to the right, into the empty space in front of the first move (or tap there): the window is empty and the book move's arrow is gone, until you slide back or go to another position.

**<ins>Report a problem</ins>**: if anything looks wrong, choose <kbd>Help</kbd> &rarr; <kbd>Report a Problem</kbd> (Android: Menu &rarr; Report a Problem) right away. OTB puts a picture of its window, its complete state, your last steps, the error messages and what the operating system knows about a crash into one file, with your books and notes only if you tick that. On Android your mail app opens with the file attached; on the desktop you find it in your Downloads folder (Snap: Documents/OTB) and attach it to a mail yourself. OTB sends nothing by itself. After a crash OTB offers the report at the next start.

**<ins>Check for update</ins>** (desktop): <kbd>Help</kbd> &rarr; <kbd>Check for Update</kbd> looks for a newer version and asks whether to install it. On Windows, OTB downloads the installer, closes, and starts again with the new version. The Linux snap opens your software store on its page; Linux also updates it by itself. On a Mac or from source, the download page opens. OTB looks only when you ask.

**<ins>Autoplay</ins>**: right-click a move in the current line to autoplay from that move to its end. Any click or key stops it. In the Android app, the play button plays the current line from the position on the board and turns into a pause button; at the end of the line, it plays the line again from the beginning.

**<ins>Drawing</ins>**: Draw arrows and mark squares with right mousebutton. It  disappears when you leave the position and is not saved.

**<ins>Book folder</ins>**: New books are created in the book folder, which you can change via <kbd>File</kbd> &rarr; <kbd>Set Book Folder</kbd> (persistent setting)

**<ins>View menu</ins>**: Set  autoplay-speed,  speed of piece-animation and the board coordinates (persistent settings).

## Install OTB

### Windows
**[⬇ Download the installer (OTB-Setup.exe)](https://github.com/malo1972/otb/releases/latest/download/OTB-Setup.exe)**

Run the downloaded file and follow the installer — no Python or admin rights needed. It adds OTB to the Start menu (and, if you like, to the desktop).   
To update, choose <kbd>Help</kbd> &rarr; <kbd>Check for Update</kbd> or run the new installer: it replaces the old version and keeps your books and settings.   
Windows may show *"Windows protected your PC"*: click **More info** &rarr; **Run anyway**.

---

### Linux
Install OTB from the Snap Store, e.g. in Ubuntu's App Center (search for *Opening Tree Builder*), or in a terminal:
```
sudo snap install opening-tree-builder
```
Stockfish is included.

---

### Mac (and Linux from source)
OTB runs directly from source, managed by [`uv`](https://docs.astral.sh/uv/):

**1.** **[⬇ Download OTB (zip)](https://github.com/malo1972/otb/archive/refs/heads/main.zip)** and unzip it into a folder of your choice.

**2.** Install `uv` (one-time setup) in your terminal:
```
curl -LsSf https://astral.sh/uv/install.sh | sh
```

**3.** Open a terminal in the OTB folder and run:
```
uv run otb.py
```

*(This automatically downloads Python if needed, creates a virtual environment, installs PyQt6 and python-chess, and launches the app.)*

---

### Engine evaluation

OTB uses [Stockfish](https://stockfishchess.org/) as its engine. Toggle the engine-switch to turn it on.     
A blue arrow will indicate the engine's top choice (up to three moves, see below), its current evaluation is shown next to the engine symbol in the status bar. On Android, the button with the engine symbol turns it on, and the evaluation is in the middle of the top line. Click (or tap) the evaluation to play the top choice on the board (in build mode it is saved to the book, like any move you play). The engine works in every mode; in the train modes, keep in mind that its arrow may give the answer away.

Two settings (desktop: the <kbd>Engine</kbd> menu; Android: Menu &rarr; Settings &rarr; Engine):
- **Multiple Engine Lines**: 1, 2 or 3 moves get an arrow at the same time; with 0 there is no arrow, only the evaluation. The best move has the thickest one; the more of the winning chances another move gives away, the thinner its arrow, calculated as in the [Lichess app](https://github.com/lichess-org/mobile) (GPL-3.0).
- **Engine Search Time**: how long Stockfish thinks about a new position, 2 to 12 seconds.

**Windows and Linux (Snap):** Stockfish is included, nothing to set up.   
**Mac / running from source:** install Stockfish once, OTB finds it automatically:
```
brew install stockfish          # Mac
sudo apt install stockfish      # Ubuntu / Debian
```


## Features to wish for
* add comments to moves
* training mode using rounds and spaced repetition
* store drawings
* You name it. please let me know features that you would like to see implemented
