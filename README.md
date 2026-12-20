# Opening Tree Builder (OTB)

![](screenshot.png)


## What is it?

The Acronym **OTB** (Opening Tree Builder) is a tribute to "Over The Board" chess.

OTB lets you build and train your opening repertoire - saved to a universal polyglot file.    
The polyglot format has many advantages over PGN: detection of transpositions, weigth of branches and many more: https://chessprogramming.org/PolyGlot

OTB offers a $\color{#00FF00}{\text{view-mode}}$, where moves that you enter in the chessboard are **NOT** saved.

In $\color{#FF0000}{\text{build-mode}}$ every move you enter is immediately saved to the polyglot file without additional user interaction.   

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

**<ins>Autoplay</ins>**: right-click a move in the current line to autoplay from that move to its end. Any click or key stops it.

**<ins>Drawing</ins>**: Draw arrows and mark squares with right mousebutton. It  disappears when you leave the position and is not saved.

**<ins>Book folder</ins>**: New books are created in the book folder, which you can change via <kbd>File</kbd> &rarr; <kbd>Set Book Folder</kbd> (persistent setting)

**<ins>View menu</ins>**: Set  autoplay-speed,  speed of piece-animation and the board coordinates (persistent settings).

## Install OTB

### Windows
**[⬇ Download the installer (OTB-Setup.exe)](https://github.com/malo1972/otb/releases/latest/download/OTB-Setup.exe)**

Run the downloaded file and follow the installer — no Python or admin rights needed. It adds OTB to the Start menu (and, if you like, to the desktop).   
To update, just run the new installer: it replaces the old version and keeps your books and settings.   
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
A blue arrow will indicate the engine's top choice, its current evaluation is shown leftmost in the statusbar.

**Windows and Linux (Snap):** Stockfish is included, nothing to set up.   
**Mac / running from source:** install Stockfish once, OTB finds it automatically:
```
brew install stockfish          # Mac
sudo apt install stockfish      # Ubuntu / Debian
```


## Features to wish for
* add comments to moves
* training mode using spaced repetition 
* store drawings
* You name it. please let me know features that you would like to see implemented
