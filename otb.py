#!/usr/bin/env python3


# Copyright (C) 2026 [www.gambitgear.ch]
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.

from __future__ import annotations

import base64
import datetime
import hashlib
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time

import chess
import chess.engine
import chess.pgn
import chess.polyglot
import chess.svg

import otb_diagnostics as diagnostics  # next to this file
import otb_update as update  # next to this file

# The book logic lives in core/otb_core.py, shared with the mobile app.
# Packaged builds put otb_core.py next to otb.py instead; both work.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "core"))
from otb_sync import (  # noqa: E402
    AutoSync,
    Decision,
    GoogleDrive,
    NotSignedIn,
    Offline,
    SyncError,
    SyncState,
    DriveBook,
    Occupied,
    browser_sign_in,
    list_books,
    open_book,
    sign_out,
    sync_book,
)
from otb_core import (  # noqa: E402
    BOOK_COLOR_PREFIXES,
    BOOK_COLORS,
    MAX_WEIGHT,
    PACKAGE_EXTENSION,
    OpeningNames,
    Book,
    BookEntry,
    TrainedLines,
    TrainingSession,
    decode_move,
    notes_path,
    parse_book,
    read_package,
    scan_pgn_players,
    unpack_package,
)

from PyQt6.QtCore import (
    QBuffer,
    QByteArray,
    QEasingCurve,
    QEvent,
    QEventLoop,
    QObject,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSettings,
    QStandardPaths,
    QSize,
    Qt,
    QUrl,
    QUrlQuery,
    QTimer,
    QVariantAnimation,
    QtMsgType,
    pyqtSignal,
    qInstallMessageHandler,
    QT_VERSION_STR,
)
from PyQt6.QtGui import (
    QAction,
    QActionGroup,
    QBrush,
    QColor,
    QCursor,
    QDesktopServices,
    QFont,
    QFontMetricsF,
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPalette,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
    QShortcut,
    QImage,
)
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtSvgWidgets import QSvgWidget
from PyQt6.QtWidgets import (
    QAbstractButton,
    QAbstractScrollArea,
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFrame,
    QDialog,
    QCheckBox,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressDialog,
    QProxyStyle,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QSlider,
    QStatusBar,
    QStyle,
    QStyledItemDelegate,
    QStyleOption,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QToolTip,
    QVBoxLayout,
    QWidgetAction,
    QWidget,
    QStackedWidget,
    QGraphicsBlurEffect,
    QGraphicsDropShadowEffect,
    QGraphicsScene,
)

MIN_BOARD_SIZE = 320   # smallest the board will shrink to
# "Autoplay from here": time per move for each View > Autoplay Speed setting
PLAY_SPEEDS_MS = {"Slow": 2000, "Medium": 1000, "Fast": 500}
DEFAULT_PLAY_SPEED = "Medium"
# View > Coordinates: setting value -> menu text
COORDINATE_MODES = {"inside": "Inside the Board", "outside": "Outside the Board", "off": "None"}
DEFAULT_COORDINATES = "off"
# How long a piece glides to its square, for each View > Animation Speed
# setting; the same as Lichess' slow / normal / fast.
ANIMATION_SPEEDS_MS = {"Slow": 500, "Medium": 250, "Fast": 120}
DEFAULT_ANIMATION_SPEED = "Medium"
RIGHT_PANEL_WIDTH = 280  # constant width for the nav+list panel, before LIST_TRIM_CHARS
LINE_PANEL_WIDTH = RIGHT_PANEL_WIDTH  # current-line score sheet + nav buttons, same width as the right panel
NOTE_SAVE_DELAY_MS = 600  # a note is written this long after the last keystroke
LIST_TRIM_CHARS = 3  # each list this many characters (of the list font) narrower than the panel width
DRAG_THRESHOLD = 6  # px of mouse movement before a press counts as a drag

# The engine's moves, drawn like Lichess' pale blue engine arrow (#003088 at
# 24%); the width is the best move's, see engine_arrow_scales for the others.
# Sizes in squares: a shaft of 15/512 of the board with round ends, a head 4
# shaft widths wide and 3 long, the shaft stopping 10/64 before the target
# square's center so that the tip ends just past it.
ENGINE_ARROW_COLOR = QColor(0, 48, 136, 61)
ENGINE_ARROW_WIDTH = 15 / 512 * 8
ENGINE_ARROW_MARGIN = 10 / 64
# Arrows and circles drawn by hand with the right mouse button, as on Lichess:
# its green (#15781b; Lichess shows all its shapes at 60%), a thinner shaft,
# and a ring just inside the square. They live only in memory and only while
# the position they were drawn on is shown.
USER_SHAPE_COLOR = QColor(0x15, 0x78, 0x1B, 153)
USER_ARROW_WIDTH = 10 / 512 * 8
USER_CIRCLE_WIDTH = 4 / 64
BOOK_ARROW_WIDTH = 7 / 512 * 8  # the book moves' arrows, in lime, as in the Android app
DRAG_SOURCE_COLOR = "#ffff0088"       # semi-transparent yellow for start square (hovering)
SELECTED_SQUARE_COLOR = "#14551e80"   # clicked start square: Lichess' translucent green, rgba(20, 85, 30, 0.5)
APP_VERSION = "1.8"
APP_ORG = "GambitGear"  # shared by all GambitGear apps: data/settings live under GambitGear/<app>
APP_NAME = "OTB"
USER_GUIDE_URL = "https://github.com/malo1972/otb#readme"

# The main window in greens, in light and dark mode alike (see _apply_theme);
# the menus share the menu bar's green, dialogs the window's; the About box stays black.
GREEN_BACKGROUND = QColor("#0e1f14")  # the window around the board
GREEN_PANEL = QColor("#17301f")  # lists, note box
ANTHRACITE = QColor("#1d1f22")  # buttons and the status bar's fields
ANTHRACITE_HOVER = QColor("#40444a")  # clearly lighter: the button under the mouse
BUTTON_SYMBOL_COLOR = QColor("#ffffff")  # symbols and text on them
# the thin frame around buttons, lists, the note box and the board: one
# pixel already, so it looks finer by being partly transparent
FRAME_COLOR = QColor(255, 255, 255, 140)
GREEN_SEPARATOR = QColor("#4a7a57")  # list lines and frames
GREEN_HOVER_ROW = QColor(0x7f, 0xc0, 0x8e, 60)  # a list row under the mouse

HOVER_ROW_COLOR = QColor(0x88, 0x88, 0x88, 90)  # same mid-grey as button hover
                                        # (#888888); translucent because the delegate
                                        # paints this over the already-drawn move text,
                                        # not behind it like a button's own background
TRANSPOSITION_COLOR = QColor("#e05555")  # the merge mark after a move in the score sheet
                                         # whose position is also reached by another move
                                         # order of the book (same red as in the Android app)
# Where the selected piece can go, marked as on Lichess: a small dot on an
# empty square, more faintly shaded corners (a circle cut out of the square) on a capture.
TARGET_MARK_COLOR = QColor(20, 85, 30, 128)  # Lichess' translucent green, as the selected square
TARGET_CAPTURE_COLOR = QColor(20, 85, 0, 77)   # Lichess: rgba(20, 85, 0, 0.3)
TARGET_DOT_RADIUS = 0.135       # of the square's side
TARGET_CAPTURE_RADIUS = 0.565   # of the square's side: wider than the square, only the corners stay shaded

NAV_BUTTON_ICON_COLOR = BUTTON_SYMBOL_COLOR  # the symbols on the anthracite FlatButtons
NAV_BUTTON_STYLE = "QPushButton { padding: 10px 18px; font-size: 12pt; }"  # size only, FlatButton paints itself
NAV_ICON_SIZE = 22


def _icon_color() -> QColor:
    """Current theme's text color, so hand-drawn icons stay visible in
    both light and dark mode instead of using a fixed color. Also used
    for the move-list text, so button symbols and move text match."""
    return QApplication.palette().color(QPalette.ColorRole.WindowText)


def _build_dual_icon(draw_fn, size: int, color: QColor | None) -> QIcon:
    """Build a QIcon with an explicit, faint ('shallow') Disabled-mode
    pixmap alongside the normal one. Qt's automatic disabled-icon
    generation doesn't fade a solid custom silhouette very noticeably, so
    a disabled nav button doesn't read as clearly inactive without this."""
    color = color or _icon_color()
    icon = QIcon()
    icon.addPixmap(draw_fn(size, color), QIcon.Mode.Normal)
    faint = QColor(color)
    faint.setAlpha(60)
    icon.addPixmap(draw_fn(size, faint), QIcon.Mode.Disabled)
    return icon


def _make_nav_icon(name: str) -> QIcon:
    """An ICON_PATHS arrow for the buttons below the board. The arrows fill
    only half of their 24 x 24 box: enlarged, so they are as easy to see as
    in the Android app without a larger button."""
    def draw(size: int, color: QColor) -> QPixmap:
        ratio = 2  # sharp on HiDPI
        pixmap = QPixmap(size * ratio, size * ratio)
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = size * 1.45
        _paint_icon(painter, name, QRectF((size - box) / 2, (size - box) / 2, box, box), color)
        painter.end()
        return pixmap
    return _build_dual_icon(draw, NAV_ICON_SIZE, NAV_BUTTON_ICON_COLOR)


ENGINE_ICON_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAIAAAACACAYAAADDPmHLAAALh0lEQVR42u2da6wdVRXHfzP33Hvb2pbU0tZnsRFFFKxUAq3G+kBB"
    "Mcb4aPwgMQr4RNEgQYyJoomRggYLxlSMgn4wKorvCCQqgomIYqUIjRKUKJSH0tLWFs6958z4Ya+dszud95k558zc9U927j33nnnt"
    "9d/rtfesDQqFQqFQKBQKhUKhUCgUCoVCoVAoFIrWwlvg168KYVNvfGrM1w1bNJCmVAPkv6YV/HRLtMCcmoD81wqBc4CzgGc0deRE"
    "1P+jwA+AK4F+hOQKgS8/t0vntLH9COjIs3oq8iNt/pnSUXNAT0ZLG1oP6MqznSvP2lGxD2A74xrpsPkWjv55ebYbIxqvEWp5VGHS"
    "8harRk/asiZFOP4IOwfgTvk9aCEBrPP31zGH2BMZBfgyIp4uJDha7GbV3nKeeLxfwzVDMXNdYANwj9xHX63/kdrmVODuFvoA94uT"
    "2xj7P45EkC/qfxHwKmBtRZ1lzcpq4DMZWuBy4D75TlWm6CHgZmCf84yKMfgdqyTEDEUI7gi1n09sgU9VeXg2SgQy+jo1aJZVOb67"
    "EpitwUb3mmjzO2PSAP2aOuuxHN/ZI85anSZOCZDRQccDW4BjKgqXrA9wlHM+L8HfuRR4xIlMqshxPIhJA9+hPkC2fXw38EQLo4A+"
    "cJFGAekj/8XADvk8X8P1x5EHwEn8eMBrgV9pHiDe1FzBYDKojXMBAXCdQ4gFHZJF7STAOvndbyHJ7VzAWifaaZwT6EUEVpUpsZ2z"
    "EObJG/V8HUcTeI7N8pxwLUuDeDm+18s5KsIGjByvTRqsEwlbngLMAHtFqGkhjTurt0Sal+IgzWNSwMM6cYqKCRAAzwE+B7waWAzs"
    "BC4DbkgggZ0BW+sctzxjZIRCsDgHKZRz3g/8qcIYveqRHwAvkjxG2BZztk46Ps6zfUeMwKzaf1bKcWU86BD4agP665ORe7atJz9v"
    "b5Iv0AG+hMnIzWGWaVubPQ1sEy2w3xn1diR8Vo7ritmowkGaYTBP0JvAvurlMGONMwGvE8G6QpwWIa/BLHD4DYPp07589zXyucq1"
    "/TajlsexHIcJqCuJNFYCLE0RRgisiPnfIrHnVdrqgPomadqAoiF0roiqk4P1o2B8IPfy+5YJKyzw/GnnCoYIj1Mnpzo1CzVPB3hi"
    "Uv4IXJ8z/zDJKCMsj/jFsq7wNgBPyxkm94HdwF/k+EQSdGoeBeS82Z8C78fMEjb1tSrPyaW8MOdzeOJg/5tBijyICP9E4GvAphL3"
    "dBvwQSFCLAk6NY0AH9iKWSc3nTIievLw94zY5NRJ+BOAuwoc94Rov4uBPzh+VYh5d/ImGflBwb7xgI2YF1VOAh5OIkFSbG7j2rc4"
    "uQDL8uWYFyLj1t7Z495UQgVOusMMcElCHmDYdlDUPE5E9nn5X7fkObuR/MpUWTVdBkvlgja2T2ou49uCooKaw6TSvxBxCk+V/5dN"
    "j1vt+05Hi/ijIoDNGWS1pi2f8gpotLxtWgT9UtGuPUcTeEPeayDnfA8xU/FtnJevG/+rSVvZaGjxENomyTcJxclezCDRpgQoodEA"
    "bnU6cBK0l6tJwpQ8wDHAW6MmRQlQPLq5DbiWwVQ6Tscn2fi60MVM3e8DDmSYixA4n0iaXQlQXN36wHslzH0k4hck2fgisJNhnZRj"
    "rY9wNfBc4Djg+RJ+xqWAp+TvpwCb3YhAq1iUs7eBxO1bRbV2SF8fYLObm4Cr4rxx5/x7HAHPZ9zPQdEAdgXyVUKKIEWDfRT4rdVM"
    "SoDydteXzt9bMDQmxixY4iySmP2QfOcFGZra5mbsCP8eZpo+LuSzJH2jaIy/A74SoLwm6Mc4YFkaYEnGeWckXMsberoayceklb8J"
    "fIrBkj4Xdir/PPEHptQHGJ4IgZPPSMt15J0k6jmtiAMZCFGuFg0yFXO8/dtZmJdk+0qAyUMnhxOYFqX8C/gh8Ytq7N9WAO8CQiXA"
    "eLRGlQ5pnLm4kuQUsk0MvQ+YVQKMVui7qW7iy8PMpEZtvIdZWX1zghbwHQdzixJgtEmkuzGZRB8zAVSmKOW8mIcDwI8dwUdzO9ty"
    "OJAfhuzp4LfLBWcxkxYd4KlkTwfHLSlfyLCCeR5wL8NNHR9iME3vJ2iHaWCXE7HEThfnCQP3OV6pxR60GHIZLeCJ8E/BlJTdyOBl"
    "mTzoYRbPfEu0SdJSL/sm1nbgyymJp5lODsZ+BDjDSSSEog2WZagYRbzatQmkyyvQKEGGz/GPLBl1MpwMKLayR5FfE0yV1KJegZzC"
    "dJ6YMwtJL0NoFnE4TdAb0XWGJoA6cQvAM1UoARQLEXlMQNJ6dDUNC4QAqiUWKAHs/PZdwH9jRv+mPGGGorkEsEWdPwH8MoYAuzHl"
    "2VtTKkUJEI8lYgamHH9gmQp9YTmBNntlCaDFkDUMVCgBFEoAhRJAoQRQKAEUSgCFEkChBFAoARRKAEUzoAs7x4syE2phUwhgiygU"
    "rSjetpqBSZq3bEn8Isd64yTAHOWrXFvTFLRU+O5zzVCsqng/4Txxwp8fJwGejSlg1CnAdFs82RZfatvum24B6I9javguIXtRTegI"
    "9D5M8eifp5DAVizZkMdsVF0r2D2+K5ogb+sCjwO/wGwz2yY/xWq1V2De7B22tvAFjlyiwvcw9YgeIP3l0IN1EmDYth94W8y1m+zw"
    "zTJ4Y7dL+dfD7e9xRaTsgDk7Isc42d5YNwGCks2txH1RxKlsIuwoPTljRBbdZe3CGC1p+2mH9GUvQS4h8PqsDk2yTV4B1pdpHedG"
    "twJfZ7AmscnvI6ysMMoJgVUxRAuB04CXEF8mxvpUtwM3+cCTKTfkWTsRQZfDa9jXpTI9YfC5mO3rVssDNNkv8Go8j5XFxzKiKA/4"
    "ChD4wB0xIYNlySHgzoizOCWk+bMjoDo7y+7XdxrwO2C9fG5rEqtPuTJxdvSfAJwuv3diwsgpcQ6vtyTaxKAyZdSmXxzjaVpf4KSY"
    "44ZpvQx/wtq9x4E3O7avCc6h7b8zUhyzMj7AVqcf7DW2k7yjif3bp6O+wysxlaXsjT3ghBl+SkizWWxJldun9HP+74IGOYd5CfCk"
    "DLoPYTZ7ujehT2x/XybnXiQ/18gACWIGk/3bfsxeRB5SKtbHFA8+GbMx8mLgbwzKj6cVHr4FU+/meOI3mCySHFmPqWczIw+cVuMu"
    "xGx5eyymhE2/4Ukj62x3gSsYbKC5RZ4xTMm29p3nPhs4KsFEWt/p+5i3ug7rLz+FtXmSG1VhM/Ag2ZsyueHNDcDRE540ytIAgZP7"
    "eCaDSqG3Jnzffv62DNyNwMswm3kHCVrU9tl6BiVqjnC4/BJJF/e4YZp90XQdZhu1PDtz2f/vEu01qSQoQoA1znG3VOQzuIOljoFb"
    "GazwlgLXOTefxzncgymFPonOYZ0EiDrTab7TGwpo97HnzMFsoxamqLUowwNMGXR7ns6EtFn5eeYYNIAdQDsbFDUd5tmfI85OVkf0"
    "HZJsm9AHffmYCGCLQx9hIifVaQqd+/sG8E/gO9I5SUkg33ng8zF76PyE7HnzUWm1vuOn5CXnoSHv3b7V/TDwXcovQpkIv+BYzARH"
    "HudwWKdp1M3VAKudZ7/QyQ+USa7ZNP8lTbD9eUiwHFMh25IgyCDB/IS1XgEC+PK8O4Yk105MQQ+fhk+pu87hF3M6h03WAHa0rsbs"
    "U/gfh0RZbQ4zXX+t41N4Sc5Wk+A52ckPYGa0plIyh03LBB4QU/eoIxvrD63ETP/mkVkg59jr9FtrFtp6jkk4XUZGHdu5j7LZCOYh"
    "BjuLuZtRliV3G1ZSZfoFxzHYMdOqyH7DmnXWrklx1txl9nnagijiZUmwAvhZw/2AXZgNH0c6u9kGlrhx/nmYrWrWUN3mTHXnOg4A"
    "vwYuBR4btb1ui5qIdtp0g+57LuU5FAU7s6lOz9ju22sxGZoUAioUCoVCoVAoFAqFQqFQKBQKhUKhUCgU1eP/+W52OWpkmYoAAAAA"
    "SUVORK5CYII="
)


ENGINE_ON_ICON_PNG_B64 = (  # the same, filled: the engine is on
    "iVBORw0KGgoAAAANSUhEUgAAAIAAAACACAYAAADDPmHLAAAACXBIWXMAAA9hAAAPYQGoP6dpAAAHl0lEQVR4nO2dX6hURRzHP2fv"
    "9WqaN0S8ioUlBGZhkUESiJVBkT0ViA9JFElZ9gd6iIIo6CWpoIiIfJB8LyroISmxMILov1ZERRCUXc1UvFr5Z3dPD7/53T2uu3vP"
    "3T3/5/eBYffuPWfmzMx3Zn4zZ/6AYRiGYRiGYRiGYRiGYRiGYRiGUVkCz8NPijDvB+iXoZzDLW3CtRGQX1oORB4lMKCV8TNyeoak"
    "OZ33A/RLlomvYYXAvcBGYDElLTkRQuAv4C3gFaDB2SI3HDX3+TqSOFV07wDDLq5VqNkSQ0v5OvLPpLTdJhfX4QHTLBNqU1+SCFoa"
    "1gPNjMLMgyYSR/1eeLISgLaHo1S7aqwBc933UtgAWdcAe6m2AAC+d59lN24TRY2ixcAh8m+n03IngctdnE0AbWhtswr4gfwzK2n3"
    "G2LkRuNaeLKujmuIcTQLuAFYQjKJFTh/x4Bn6F36XgB+ddckZaiNAx8Dx2jF0ehCmqVjATIq16ukrkgx/NKUfCWPvmoTKX1Jhq2l"
    "bkGMa+cDM90zNBJ8hnrC/mVCHgKoIQmVRmIdjnHNEeBUCmFDCav/rAWgCbQcGTC5mGSsZbUBLojh31bgoHuWJPrqIbAfGQb+ihKK"
    "ICu0fbwb+I/8rfakXQN4vC2uhkMT5EokofLOrDRc033e5OJainGArJSq4dyTYZhZo6+AN+f9INMh63cBSzMKLy8CZGwDSmIHtBuB"
    "0Ukb02GqAaXAuaqW/iiletehAtCxeu2aaWZN1VVrv68bdfdZilLhEzp7RTNmDjACHEUytVeXJoj8b7Zz3dQ/BJxBhoCNAjGMZOIl"
    "wLPAjcB5wD7geWAnnUWgBs+SyH2j9K7iQ0RgRsFYirzJ6tS12eCuiXZptNq/qMd9PrvPXTqVxhZ4m+6ROYCMrqkRBy0xbO9xn8+u"
    "VAKoAbf3+P9CYCUSsajBNwKsTf3pjNSZ6l1ACMzr8PssrD3PmulONQ+J0euaSgC2wKE/NLPipl2vjFIjvN8udM+XU6WYu14y+sks"
    "tbHa74tm3kpgEfHeMTSAP4Fv3f1dRWACSJ45yMTQODVAAEwAv9OyszSj9PsKYBtwXR/P8hnwACKEriKYyqpVI3GIVhs0iqyHy9vi"
    "LqprTMOdAD5CJstCq/nQWdTjAz7LQedPjQ7jND6MzedBbRpuDjJBdjdSzTeRVdMhsAWp9gdhDHjK+XuOEWkCKA6zgefcd62qV3W5"
    "drrciQhJ7YFJTADF4hqkedWXZyMJ+TuKzMVQO2MSE0CxGEHexSRNCNzv/Nb9CwATgC8EyATcOxAxTHYlTQD+EAKP0DZ/wwRQPHTR"
    "zDDJvlAKgGuBNZFwTAAFI0QWrtSdO5NCGI/SGiOwkcCCMQt4DfgXyaDLUgjjNmAZ8DNQMwEUixGku5Z2GFsQe2DImgA/2Ygskm2Y"
    "APxkHnAXEJoA/CQE7gNmmgD8JEAMzPUmAH8JgYfi9AJ0YEL31Amx7mMVCIBVcTLyGK2BCeUINlewEsQRwMPALe5aHUGaSWtHTKPE"
    "2KxfzzEj0HNMAJ5jAvAcE4DnmAA8xwTgOXHGAb4D/m77bQhZqjQj8ScyMiXOOMA64P2234aQxYdjaTyUkR1xaoDZSFMRfRcwl5Ls"
    "gGH0Jo4AdLmzLl+OtfGAUQ7MCPQcE4DnmAA8xwTgOSYAzzEBeI4JwHNMAJ5jAvAcE4DnmAA8xwTgOSYAzzEBeI4JwHNMAJ5jAvCb"
    "D0wAfvNSnDODOs39s/mA5SYEviBGDRAA/3T4/ZRzRjkJgFeBZg34tMtFDWTDwr3ub90bYAg4CXyd8kMa6fEHcl5kALLAQ3embHdP"
    "uBuiBxXp0TFX97jPXLHd0y4vJ02A64EvkW1gQkQhj7n/dWom9Lc1yEmZZwoQqSq4k0ihexA57OmXFMKYQM4QCoCaHhOv8/yvQA4V"
    "+Ak4Tu+VQ9H7ltP5gMk4qD9XAS+T3CkZZWQCWW2l9tVu5GDuJNkObEJq8p7bxsc5ny7pbuQaYD/5l8S83ARwIa3t4j9J2P86UtAC"
    "2raL15U/ugTsrEMFetB+3yBuBrAHWI00R75Sj7hutW+/7EKM+rj5mzlqlJwPvEn+JTKPGmBhJD32JOz/rc7fwh4ZU0ee6QSwHtjq"
    "fk+6JPhGiCzz/5ASHBkTbVaeRAyWes87jKnQgZ868Wy7QhDQahLWAgfIv4rOugnYiZTWQf0dR84O1CNpJyliDaCEiGKHke7QauQQ"
    "5KoTbe52kUwebUPEVWvzvzRoTTAKvEv+JTXNGkB3Xam5+H4zoJ/7kA099FDq0hItCS8ikdMNK6riogLQtnoM2AEcQkZc6zHcaeR0"
    "9x20mpSOmV82RWgb1gQ2I4ZNaYyaGBwHLkUyT/NGq+z5wALi5VnT+XHU/V2pPaGjxuHNSMnIu+Qm5caRPZk0nvrZr8h1UK+SqAiW"
    "IX3cvDMvCfeGi1OnDNeucVxX2YyPoiKYB7xH/hk4iPsRWEQrozOhCiqJvpXcAmxADJ9z+rwFI3Sfx5Fu7lbgMBm310VOoOnQnmhl"
    "2cE0QCz26N+ZZX7VUGOpjKLO7bnLmFhxKFO8rMQbhmEYhmEYhmEYhmEYhmEYhmEY6fA/KOtLk6vRVicAAAAASUVORK5CYII="
)


def _make_engine_icon(size: int = NAV_ICON_SIZE, color: QColor | None = None, filled: bool = False) -> QIcon:
    """The standard automotive 'check engine' dashboard warning light
    glyph (embedded PNG artwork, recolored at paint time), rather than a
    hand-drawn approximation. Recoloring uses CompositionMode_SourceIn:
    draw the source artwork, then fill with the target color -- the fill
    only lands where the artwork's own alpha is non-zero, so its exact
    silhouette (including antialiased edges) is preserved, just tinted
    to whatever _icon_color() says for the current light/dark theme.
    filled: the solid shape (engine on) instead of the outline."""
    color = color or _icon_color()

    src = QPixmap()
    src.loadFromData(base64.b64decode(ENGINE_ON_ICON_PNG_B64 if filled else ENGINE_ICON_PNG_B64), "PNG")
    src = src.scaled(
        size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
    )

    result = QPixmap(src.size())
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.drawPixmap(0, 0, src)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(result.rect(), color)
    painter.end()

    return QIcon(result)


# The symbols of the Android app, taken from Google's Material Icons and
# Material Symbols (Apache License 2.0) as outlines in a 24 x 24 box, so that
# no icon font has to be shipped: the modes (Train: the dumbbell "exercise"
# Lichess shows for Practice), the book, the train mode's marks and hint, the
# arrows of the buttons below the board.
# View's eye and Build's double-ended wrench are drawn for OTB.
ICON_PATHS = {
    "view": "M-1.24,11.50 C2.80,6.67 7.37,4.00 12.00,4.00 C16.63,4.00 21.20,6.67 25.24,11.50 C21.20,16.33 16.63,19.00 12.00,19.00 C7.37,19.00 2.80,16.33 -1.24,11.50 M0.78,11.50 C3.04,13.89 5.52,15.61 8.22,16.65 C6.58,15.45 5.61,13.53 5.61,11.50 C5.61,9.47 6.58,7.55 8.22,6.35 C5.52,7.39 3.04,9.11 0.78,11.50 M23.22,11.50 C20.96,9.11 18.48,7.39 15.78,6.35 C17.42,7.55 18.39,9.47 18.39,11.50 C18.39,13.53 17.42,15.45 15.78,16.65 C18.48,15.61 20.96,13.89 23.22,11.50 M16.83,11.50 C16.83,8.83 14.67,6.67 12.00,6.67 C9.33,6.67 7.17,8.83 7.17,11.50 C7.17,14.17 9.33,16.33 12.00,16.33 C14.67,16.33 16.83,14.17 16.83,11.50 M11.48,8.88 C12.69,8.63 13.92,9.26 14.43,10.39 C14.95,11.51 14.62,12.85 13.64,13.61 C12.66,14.37 11.29,14.36 10.32,13.58 C9.36,12.80 9.05,11.46 9.59,10.35 C9.82,10.75 10.27,10.98 10.74,10.94 C11.21,10.90 11.61,10.59 11.77,10.14 C11.92,9.70 11.81,9.21 11.48,8.88",
    "build": "M8.52,12.87 L12.87,8.52 L12.83,8.47 L12.47,6.63 L12.83,4.78 L13.91,3.16 L15.53,2.08 L17.37,1.73 L19.22,2.08 L20.07,2.65 L16.54,4.68 L16.59,7.08 L18.64,8.32 L22.20,6.26 L22.27,6.63 L21.92,8.47 L20.84,10.09 L19.22,11.17 L17.37,11.53 L15.53,11.17 L15.48,11.13 L11.13,15.48 L11.17,15.53 L11.53,17.37 L11.17,19.22 L10.09,20.84 L8.47,21.92 L6.63,22.27 L4.78,21.92 L3.93,21.35 L7.46,19.32 L7.41,16.92 L5.36,15.68 L1.80,17.74 L1.73,17.37 L2.08,15.53 L3.16,13.91 L4.78,12.83 L6.63,12.47 L8.47,12.83 L8.52,12.87",
    "train": "M20.65,9.38 L19.25,7.97 L20.00,7.20 L16.80,4.00 L16.02,4.75 L14.60,3.33 L15.35,2.55 C15.73,2.17 16.21,1.98 16.77,1.99 C17.34,2.00 17.82,2.19 18.20,2.58 L21.43,5.80 C21.81,6.18 22.00,6.65 22.00,7.21 C22.00,7.77 21.81,8.24 21.43,8.62 L20.65,9.38 L20.65,9.38 M8.65,21.40 C8.27,21.78 7.80,21.98 7.24,21.98 C6.68,21.98 6.21,21.78 5.83,21.40 L2.60,18.18 C2.22,17.79 2.02,17.32 2.02,16.76 C2.02,16.20 2.22,15.73 2.60,15.35 L3.35,14.60 L4.78,16.02 L4.00,16.77 L7.22,20.00 L7.97,19.23 L9.40,20.65 L8.65,21.40 L8.65,21.40 M18.57,13.00 L20.00,11.57 L12.43,4.00 L11.00,5.42 L18.57,13.00 L18.57,13.00 M11.57,20.00 L13.00,18.55 L5.45,11.00 L4.00,12.43 L11.57,20.00 L11.57,20.00 M11.43,14.15 L14.18,11.43 L12.57,9.82 L9.85,12.57 L11.43,14.15 L11.43,14.15 M13.00,21.40 C12.62,21.78 12.14,21.98 11.57,21.98 C11.01,21.98 10.53,21.78 10.15,21.40 L2.60,13.85 C2.22,13.47 2.02,12.99 2.02,12.43 C2.02,11.86 2.22,11.38 2.60,11.00 L4.03,9.57 C4.41,9.19 4.88,9.00 5.44,9.00 C6.00,9.00 6.47,9.19 6.85,9.57 L8.43,11.15 L11.18,8.40 L9.60,6.85 C9.22,6.47 9.03,5.99 9.03,5.42 C9.03,4.86 9.22,4.38 9.60,4.00 L11.03,2.58 C11.41,2.19 11.88,2.00 12.44,2.00 C13.00,2.00 13.47,2.19 13.85,2.58 L21.43,10.15 C21.81,10.53 22.00,11.00 22.00,11.56 C22.00,12.12 21.81,12.59 21.43,12.97 L20.00,14.40 C19.62,14.78 19.14,14.97 18.57,14.97 C18.01,14.97 17.53,14.78 17.15,14.40 L15.60,12.82 L12.85,15.57 L14.43,17.15 C14.81,17.53 15.00,18.00 15.00,18.56 C15.00,19.12 14.81,19.59 14.43,19.98 L13.00,21.40 L13.00,21.40",
    "book": "M12.60,6.20 C15.00,4.40 19.00,4.20 22.50,5.00 L22.50,18.60 C19.00,17.80 15.00,18.00 12.60,19.80 L12.60,6.20 M11.40,6.20 C9.00,4.40 5.00,4.20 1.50,5.00 L1.50,18.60 C5.00,17.80 9.00,18.00 11.40,19.80 L11.40,6.20",
    "cloud_done": "M19.36,10.03 C18.66,6.61 15.66,3.98 12.00,3.98 C9.09,3.98 6.61,5.62 5.34,8.06 C2.34,8.34 0.00,10.92 0.00,14.02 C0.00,17.30 2.67,20.02 6.00,20.02 L18.98,20.02 C21.75,20.02 24.00,17.77 24.00,15.00 C24.00,12.38 21.94,10.22 19.36,10.03 M9.98,17.02 L6.52,13.50 L7.92,12.09 L9.98,14.16 L15.19,9.00 L16.59,10.41 L9.98,17.02",
    "cloud_upload": "M19.36,10.03 C18.66,6.61 15.66,3.98 12.00,3.98 C9.09,3.98 6.61,5.62 5.34,8.06 C2.34,8.34 0.00,10.92 0.00,14.02 C0.00,17.30 2.67,20.02 6.00,20.02 L18.98,20.02 C21.75,20.02 24.00,17.77 24.00,15.00 C24.00,12.38 21.94,10.22 19.36,10.03 M14.02,12.98 L14.02,17.02 L9.98,17.02 L9.98,12.98 L6.98,12.98 L12.00,8.02 L17.02,12.98 L14.02,12.98",
    "cloud_off": "M19.36,10.03 C18.66,6.61 15.66,3.98 12.00,3.98 C10.50,3.98 9.14,4.45 7.97,5.16 L9.47,6.61 C10.22,6.23 11.06,6.00 12.00,6.00 C15.05,6.00 17.48,8.44 17.48,11.48 L17.48,12.00 L18.98,12.00 C20.67,12.00 21.98,13.36 21.98,15.00 C21.98,16.12 21.38,17.11 20.44,17.62 L21.89,19.08 C23.16,18.14 24.00,16.69 24.00,15.00 C24.00,12.38 21.94,10.22 19.36,10.03 M3.00,5.25 L5.77,8.02 C2.58,8.16 0.00,10.78 0.00,14.02 C0.00,17.30 2.67,20.02 6.00,20.02 L17.72,20.02 L19.73,21.98 L21.00,20.72 L4.27,3.98 L3.00,5.25 M7.73,9.98 L15.75,18.00 L6.00,18.00 C3.80,18.00 2.02,16.22 2.02,14.02 C2.02,11.81 3.80,9.98 6.00,9.98 L7.73,9.98",
    "cloud_problem": "M19.36,10.03 C18.66,6.61 15.66,3.98 12.00,3.98 C9.09,3.98 6.61,5.62 5.34,8.06 C2.34,8.34 0.00,10.92 0.00,14.02 C0.00,17.30 2.67,20.02 6.00,20.02 L18.98,20.02 C21.75,20.02 24.00,17.77 24.00,15.00 C24.00,12.38 21.94,10.22 19.36,10.03 M11.05,9.30 C11.05,8.80 11.45,8.40 11.95,8.40 L12.05,8.40 C12.55,8.40 12.95,8.80 12.95,9.30 L12.95,12.90 C12.95,13.40 12.55,13.80 12.05,13.80 L11.95,13.80 C11.45,13.80 11.05,13.40 11.05,12.90 L11.05,9.30 M13.15,16.10 C13.15,16.74 12.64,17.25 12.00,17.25 C11.36,17.25 10.85,16.74 10.85,16.10 C10.85,15.46 11.36,14.95 12.00,14.95 C12.64,14.95 13.15,15.46 13.15,16.10",
    "flag": "M14.40,6.00 L14.00,4.00 L5.00,4.00 L5.00,21.00 L7.00,21.00 L7.00,14.00 L12.60,14.00 L13.00,16.00 L20.00,16.00 L20.00,6.00 L14.40,6.00",
    "check": "M9.00,16.17 L4.83,12.00 L3.42,13.41 L9.00,18.98 L21.00,6.98 L19.59,5.58 L9.00,16.17",
    "cross": "M18.98,6.42 L17.58,5.02 L12.00,10.59 L6.42,5.02 L5.02,6.42 L10.59,12.00 L5.02,17.58 L6.42,18.98 L12.00,13.41 L17.58,18.98 L18.98,17.58 L13.41,12.00 L18.98,6.42",
    "hint": "M11.06,12.84 C11.86,11.44 13.31,10.64 14.20,9.42 C15.09,8.11 14.58,5.72 12.00,5.72 C10.31,5.72 9.47,6.98 9.14,8.06 L6.56,6.94 C7.27,4.83 9.19,3.00 12.00,3.00 C14.34,3.00 15.94,4.08 16.78,5.39 C17.48,6.56 17.86,8.72 16.78,10.31 C15.61,12.09 14.44,12.61 13.83,13.78 C13.59,14.20 13.50,14.53 13.50,15.98 L10.59,15.98 C10.59,15.23 10.45,13.97 11.06,12.84 M14.02,20.02 C14.02,21.09 13.08,21.98 12.00,21.98 C10.92,21.98 9.98,21.09 9.98,20.02 C9.98,18.89 10.92,18.00 12.00,18.00 C13.08,18.00 14.02,18.89 14.02,20.02",
    "first_page": "M18.42,16.59 L13.83,12.00 L18.42,7.41 L17.02,6.00 L11.02,12.00 L17.02,18.00 L18.42,16.59 M6.00,6.00 L8.02,6.00 L8.02,18.00 L6.00,18.00 L6.00,6.00",
    "chevron_left": "M15.42,7.41 L14.02,6.00 L8.02,12.00 L14.02,18.00 L15.42,16.59 L10.83,12.00 L15.42,7.41",
    "chevron_right": "M9.98,6.00 L8.58,7.41 L13.17,12.00 L8.58,16.59 L9.98,18.00 L15.98,12.00 L9.98,6.00",
    "last_page": "M5.58,7.41 L10.17,12.00 L5.58,16.59 L6.98,18.00 L12.98,12.00 L6.98,6.00 L5.58,7.41 M15.98,6.00 L18.00,6.00 L18.00,18.00 L15.98,18.00 L15.98,6.00",
    "star": "M12,17.27 L18.18,21 L16.54,13.97 L22,9.24 L14.81,8.63 L12,2 L9.19,8.63 L2,9.24 L7.46,13.97 L5.82,21 L12,17.27",
}
_icon_path_cache: dict[str, QPainterPath] = {}


def _star_path(center: QPointF, radius: float) -> QPainterPath:
    """A five-pointed star, point up."""
    path = QPainterPath()
    for i in range(10):
        r = radius if i % 2 == 0 else radius * 0.45
        angle = math.radians(-90 + i * 36)
        point = QPointF(center.x() + r * math.cos(angle), center.y() + r * math.sin(angle))
        if i == 0:
            path.moveTo(point)
        else:
            path.lineTo(point)
    path.closeSubpath()
    return path


def _icon_path(name: str) -> QPainterPath:
    """ICON_PATHS[name] as a path in the 24 x 24 box."""
    path = _icon_path_cache.get(name)
    if path is None:
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.WindingFill)
        for op, numbers in re.findall(r"([MLC])([^MLC]*)", ICON_PATHS[name]):
            v = [float(n) for n in re.split(r"[ ,]+", numbers.strip())]
            if op == "M":
                path.moveTo(v[0], v[1])
            elif op == "L":
                path.lineTo(v[0], v[1])
            else:
                path.cubicTo(v[0], v[1], v[2], v[3], v[4], v[5])
        _icon_path_cache[name] = path
    return path


def _paint_icon(painter: QPainter, name: str, rect: QRectF, color: QColor):
    """Paints an ICON_PATHS symbol filling the square rect."""
    painter.save()
    painter.translate(rect.topLeft())
    painter.scale(rect.width() / 24, rect.height() / 24)
    painter.fillPath(_icon_path(name), color)
    painter.restore()


def _material_icon(name: str, color: QColor, size: int = 24) -> QIcon:
    """An ICON_PATHS symbol as a QIcon (menus, buttons), sharp on HiDPI."""
    ratio = 2
    pixmap = QPixmap(size * ratio, size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    _paint_icon(painter, name, QRectF(0, 0, size, size), color)
    painter.end()
    return QIcon(pixmap)


# The modes, as in the Android app: menu
# text, symbol, description, and the text color on a dark and on a light
# window background.
MODES = {
    "VIEW": ("View", "view", "Explore the book, moves are not saved", "#3da5ff", "#0064d2"),
    "BUILD": ("Build", "build", "Every move you play is saved to the book", "#ff4545", "#d01616"),
    "TRAIN": ("Train", "train", "Play your book moves from memory", "#2ee65c", "#0a8a2c"),
    "STAR": ("Stars", "star", "Train only your star lines", "#d1fe17", "#6b7f00"),
}
TRAIN_MODES = ("TRAIN", "STAR")
STAR_COLOR = QColor("#ffc31f")  # stars: moves marked as important
STAR_FLASH_MS = 1400
EXIT_SYNC_S = 10  # closing OTB: how long sending the last changes may take, the window is gone already
SYNC_WATCH_MS = 2000  # how often the status bar checks whether the books changed since the sync
RIGHT_COLOR = QColor("#22ad38")  # train mode: a right move's tick
WRONG_COLOR = QColor("#e05555")  # train mode: a wrong move's cross
SYNCED_COLOR = QColor("#2ed649")
SYNC_MARKS = {  # the cloud next to the book, as in the Android app: symbol, color
    "synced": ("cloud_done", SYNCED_COLOR),
    "unsynced": ("cloud_upload", QColor("#ffb020")),  # changed, goes along soon
    "offline": ("cloud_off", QColor("#9e9e9e")),
    "problem": ("cloud_problem", QColor("#ff3b30")),  # needs the user
}
MODE_KEYS = {"VIEW": "V", "BUILD": "B", "TRAIN": "T", "STAR": "S"}


def _is_dark(widget: QWidget) -> bool:
    return widget.palette().color(QPalette.ColorRole.Window).lightness() < 128


def _is_green(widget: QWidget | None) -> bool:
    """Whether the widget is in the app's greens (not the black About box). Asks its
    window: a style sheet (status bar, buttons) resets a widget's palette."""
    return widget is not None and widget.window().palette().color(QPalette.ColorRole.Window) == GREEN_BACKGROUND


def _hover_row_color(widget: QWidget | None) -> QColor:
    return GREEN_HOVER_ROW if _is_green(widget) else HOVER_ROW_COLOR




def _mode_color(mode: str, widget: QWidget) -> QColor:
    """The mode's color, readable on the widget's background."""
    return QColor(MODES[mode][3] if _is_dark(widget) else MODES[mode][4])


# Mode board color schemes: {"square light": ..., "square dark": ...}, as in
# the Android app: View Lichess' blue-grey, Build light red, Train green-grey
BOARD_COLORS = {
    "BUILD": {"square light": "#f6c4c4", "square dark": "#c86a6a"},
    "TRAIN": {"square light": "#dee4de", "square dark": "#8fa48c"},
    "STAR": {"square light": "#dee4de", "square dark": "#8fa48c"},
    # Lichess' blue-grey board; the previous move is its translucent
    # yellow-green (rgba(155, 199, 0, 0.41)) laid over the square color
    "VIEW": {
        "square light": "#d2d7db",
        "square dark": "#7b949d",
        "square light lastmove": "#bbd081",
        "square dark lastmove": "#88a95d",
    },
}

def _settings() -> QSettings:
    return QSettings(APP_ORG, APP_NAME)


def _default_book_path() -> str:
    """book.bin in the per-user data folder, which is always writable (an
    installed copy's own folder, e.g. under Program Files, is not):
    Linux ~/.local/share/GambitGear/OTB, Windows %APPDATA%\\GambitGear\\OTB,
    macOS ~/Library/Application Support/GambitGear/OTB.
    Inside a Snap or Flatpak that folder is a private one of the sandbox,
    hidden from the user, so books go to Documents/OTB there instead."""
    folder = _sandbox_documents_dir()
    if folder is not None:
        folder = os.path.join(folder, "OTB")
    else:
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "book.bin")


def _sandbox_documents_dir() -> str | None:
    """The user's real Documents folder when running inside a Snap or a
    Flatpak, None otherwise. A Snap replaces HOME with a folder of its own
    (the real one is in SNAP_REAL_HOME); a Flatpak keeps it. The folder's
    name depends on the language (e.g. "Dokumente"): it is read from
    ~/.config/user-dirs.dirs if the sandbox lets OTB read that file."""
    if os.environ.get("SNAP"):
        home = os.environ.get("SNAP_REAL_HOME") or os.path.expanduser("~")
    elif os.environ.get("FLATPAK_ID"):
        home = os.path.expanduser("~")
    else:
        return None
    name = "Documents"
    try:
        with open(os.path.join(home, ".config", "user-dirs.dirs"), encoding="utf-8") as f:
            for line in f:
                match = re.match(r'\s*XDG_DOCUMENTS_DIR="\$HOME/([^"]+)"', line)
                if match:
                    name = match.group(1)
    except OSError:
        pass
    return os.path.join(home, name)


def _desktop_file_name() -> str:
    """Name of the launcher (desktop file, without .desktop) that belongs to
    this OTB. The desktop uses it to connect the window to that launcher, so
    a pinned OTB icon is the one that lights up instead of a second, generic
    one appearing next to it."""
    if os.environ.get("FLATPAK_ID"):
        return os.environ["FLATPAK_ID"]  # ch.gambitgear.OTB
    if os.environ.get("SNAP_NAME"):
        # snapd installs the launcher as <snap>_<app>.desktop; the app is named like the snap
        return f"{os.environ['SNAP_NAME']}_{os.environ['SNAP_NAME']}"
    return "otb"  # running from source: a launcher made by hand (otb.desktop)


def _migrate_old_settings() -> None:
    """One-time copy of the settings stored under the app's former name
    (ChessRepertoire/ChessRepertoireApp). Before the data folder existed,
    the default book was ./book.bin -- keep using it if it is there, so an
    existing book doesn't seem to vanish."""
    new = _settings()
    if new.value("migrated_old_settings", False, type=bool):
        return
    old = QSettings("ChessRepertoire", "ChessRepertoireApp")
    for key in old.allKeys():
        if not new.contains(key):
            new.setValue(key, old.value(key))
    if not new.contains("book_path") and os.path.exists("book.bin"):
        new.setValue("book_path", os.path.abspath("book.bin"))
    new.setValue("migrated_old_settings", True)


# --------------------------------------------------------------------------
# Engine analysis: runs on a background thread, capped to a few seconds
# and 1 thread/light hash per position to keep system load down.
# --------------------------------------------------------------------------

# The Engine menu: how many moves get an arrow (0: only the evaluation is shown), and the seconds of thinking per position
ENGINE_LINES = (0, 1, 2, 3)
DEFAULT_ENGINE_LINES = 1
ENGINE_SECONDS = (2, 4, 6, 8, 10, 12)
DEFAULT_ENGINE_SECONDS = 4


def winning_chances(score: chess.engine.Score) -> float:
    """From -1 (lost) to 1 (won), for the side the score is for; as Lichess
    (github.com/lichess-org/mobile, lib/src/model/common/eval.dart, GPL-3.0)."""
    if score.is_mate():
        mate = score.mate()
        centipawns = (21 - min(10, abs(mate))) * 100
        if mate < 0 or (mate == 0 and score != chess.engine.MateGiven):
            centipawns = -centipawns
    else:
        centipawns = max(-1000, min(1000, score.score()))
    return 2 / (1 + math.exp(-0.00368208 * centipawns)) - 1


def engine_arrow_scales(chances: list[float]) -> list[float]:
    """How wide each move's arrow is compared with the best (first) move's:
    the more of the winning chances a move gives away, the thinner; as
    Lichess (same file, computeBestMoveShapes)."""
    def scale(loss: float) -> float:
        return 0.15 if loss > 0.3 else min(1.0, 1 - 2.5 * loss)
    return [scale(chances[0] - c) for c in chances]


class EngineWorker(QObject):
    # Both with the position they are for: signals still queued when the
    # board moves on must not be taken for the new position.
    moves_found = pyqtSignal(object, object)  # chess.Board, [(chess.Move, winning chances)], the best first
    evaluation_updated = pyqtSignal(object, str)  # chess.Board; e.g. "+0.35 (18)", "-1.20 (22)", "+M3 (30)" -- (search depth)
    error = pyqtSignal(str)

    def __init__(self, engine_path: str):
        super().__init__()
        self.engine_path = engine_path
        self.lines = DEFAULT_ENGINE_LINES  # both for the next start
        self.seconds = DEFAULT_ENGINE_SECONDS
        self._engine: chess.engine.SimpleEngine | None = None
        self._analysis = None
        self._thread: threading.Thread | None = None

    def start(self, board: chess.Board):
        """Stop any running analysis and analyse `board` for self.seconds."""
        self.stop()
        self._thread = threading.Thread(target=self._run, args=(board.copy(), self.lines, self.seconds), daemon=True)
        self._thread.start()

    def stop(self):
        """Stop the current analysis (if any) and wait for the thread to exit."""
        if self._analysis is not None:
            try:
                self._analysis.stop()
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2)
        self._thread = None

    def quit_engine(self):
        self.stop()
        if self._engine is not None:
            try:
                self._engine.quit()
            except Exception:
                pass
            self._engine = None

    THREADS = 1                # keep CPU load light
    HASH_MB = 32                # keep memory footprint light

    @staticmethod
    def _ranked(found: dict) -> list[tuple[chess.Move, float]]:
        """The engine's choices in order. While it reports a new search depth,
        the lower ranks are still the last depth's: a move that has moved up
        counts once (also if only the promotion differs: one arrow)."""
        moves, seen = [], set()
        for _rank, (move, chances) in sorted(found.items()):
            squares = (move.from_square, move.to_square)
            if squares not in seen:
                seen.add(squares)
                moves.append((move, chances))
        return moves

    @staticmethod
    def _format_score(score: chess.engine.PovScore) -> str:
        """Evaluation from White's point of view, always with an explicit
        sign: '+0.35' / '-1.20' in pawns, or '+M3' / '-M3' for forced mate."""
        white = score.white()
        if white.is_mate():
            mate = white.mate()
            if mate == 0:
                return "M0"
            return f"{'+' if mate > 0 else '-'}M{abs(mate)}"
        return f"{white.score() / 100:+.2f}"

    def _run(self, board: chess.Board, lines: int, seconds: float):
        try:
            if self._engine is None:
                # Windows: the engine is a console program; without this flag
                # it opens its own console window next to OTB (a --windowed
                # app has no console to share). No-op elsewhere.
                popen_args = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
                self._engine = chess.engine.SimpleEngine.popen_uci(self.engine_path, **popen_args)
                self._engine.configure({"Threads": self.THREADS, "Hash": self.HASH_MB})
            limit = chess.engine.Limit(time=seconds)
            found: dict[int, tuple[chess.Move, float]] = {}  # the engine's 1st, 2nd, 3rd choice
            with self._engine.analysis(board, limit, multipv=lines) as analysis:
                self._analysis = analysis
                for info in analysis:
                    score = info.get("score")
                    rank = info.get("multipv", 1)
                    if score is not None and rank == 1:
                        text = self._format_score(score)
                        depth = info.get("depth")
                        if depth is not None:
                            text += f" ({depth})"
                        self.evaluation_updated.emit(board, text)
                    pv = info.get("pv")
                    if pv and score is not None:
                        found[rank] = (pv[0], winning_chances(score.pov(board.turn)))
                        self.moves_found.emit(board, self._ranked(found))
        except Exception as exc:  # noqa: BLE001
            diagnostics.log_error("Engine", exc, board.fen())
            self.error.emit(str(exc))
        finally:
            self._analysis = None


# --------------------------------------------------------------------------
# Board widget: drag-and-drop, legal-squares-only, square highlights.
# --------------------------------------------------------------------------

class BoardWidget(QWidget):
    def __init__(self, get_board, get_mode, on_move):
        super().__init__()
        self.get_board = get_board
        self.get_mode = get_mode
        self.on_move = on_move

        self.hover_arrow: tuple[int, int] | None = None  # the book move under the mouse
        self.engine_arrows: list[tuple[int, int, float]] = []  # from, to, width; the best move first
        self.hint_arrows: list[tuple[int, int]] = []  # train mode's hint: the user's book moves
        self.mark: tuple[int, bool] | None = None  # train mode: (target square, right)
        self.orientation: bool = chess.WHITE

        self.selected: int | None = None
        self.hover_square: int | None = None
        self.dragging = False
        self.press_pos: QPoint | None = None
        self._deselect = False  # pressed on the selected piece: a click deselects it, a drag moves it
        self.drag_label: QSvgWidget | None = None
        self._drag_label_size = 0

        # Piece animation: while it runs, the gliding pieces are left out of
        # the board image and painted on top of it at their current spot.
        self._shown_pieces: dict[int, chess.Piece] | None = None  # position last handed to animate_to_position
        self._gliding: list[tuple[chess.Piece, int, int]] = []    # piece, from square, to square
        self._glide_cover: dict[int, chess.Piece | None] = {}     # what the target squares show meanwhile
        self._glide_progress = 1.0
        self._dropped_square: int | None = None  # a piece dragged here is already in place
        self._piece_renderers: dict[str, QSvgRenderer] = {}
        self._animation = QVariantAnimation(self)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.setDuration(ANIMATION_SPEEDS_MS[DEFAULT_ANIMATION_SPEED])
        self._animation.setEasingCurve(QEasingCurve.Type.InOutCubic)  # as Lichess (chessground)
        self._animation.valueChanged.connect(self._on_glide_step)
        self._animation.finished.connect(self._end_glide)

        # train mode: a star that flashes over the board when the user finds a star line
        self._star_flash = QVariantAnimation(self)
        self._star_flash.setStartValue(0.0)
        self._star_flash.setEndValue(1.0)
        self._star_flash.setDuration(STAR_FLASH_MS)
        self._star_flash.valueChanged.connect(self.update)
        self._star_flash.finished.connect(self.update)

        self._target_marks: dict[int, bool] = {}  # see redraw
        # drawn with the right mouse button: (from square, to square); the
        # same square twice is a circle
        self._user_shapes: list[tuple[int, int]] = []
        self._drawing_shape: tuple[int, int] | None = None  # while the button is held
        self.coordinates = DEFAULT_COORDINATES  # a COORDINATE_MODES key
        self.renderer = QSvgRenderer()
        self.setMinimumSize(MIN_BOARD_SIZE, MIN_BOARD_SIZE)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.redraw()

    def set_hover_arrow(self, arrow: tuple[int, int] | None):
        if arrow == self.hover_arrow:
            return
        self.hover_arrow = arrow
        self.redraw()

    def set_engine_arrows(self, arrows: list[tuple[int, int, float]]):
        if arrows == self.engine_arrows:
            return
        self.engine_arrows = arrows
        self.redraw()

    def set_hint_arrows(self, arrows: list[tuple[int, int]]):
        self.hint_arrows = arrows
        self.update()

    def set_mark(self, mark: tuple[int, bool] | None):
        self.mark = mark
        self.update()

    def flash_star(self):
        """Train mode: the user found a star line -- a big star pops up over
        the board and fades away."""
        self._star_flash.stop()
        self._star_flash.start()

    def flip(self):
        self.orientation = not self.orientation
        self.redraw()

    def animate_to_position(self):
        """Call when the position on the board has changed, before anything
        redraws: lets the pieces glide from where they were shown to their
        new squares. Works out what moved by comparing the two positions (as
        Lichess does), so it covers single moves in both directions, castling
        and jumps over several moves alike."""
        old, new = self._shown_pieces, self.get_board().piece_map()
        self._shown_pieces = new
        dropped, self._dropped_square = self._dropped_square, None
        self._end_glide(redraw=False)
        if old is None or old == new:
            return
        self._user_shapes = []  # hand-drawn arrows belong to the position they were drawn on
        self._drawing_shape = None
        # pieces that left their square, and squares that got a different piece
        left = {sq: piece for sq, piece in old.items() if new.get(sq) != piece}
        for sq, piece in new.items():
            if old.get(sq) == piece or sq == dropped:
                continue
            origins = [origin for origin, other in left.items() if other == piece]
            if not origins:
                continue  # no such piece left a square (e.g. a promotion): it just appears
            origin = min(origins, key=lambda o: chess.square_distance(o, sq))
            del left[origin]
            self._gliding.append((piece, origin, sq))
            # until the piece arrives, its square shows what stood there (a captured piece)
            self._glide_cover[sq] = old.get(sq)
        if self._gliding:
            self._glide_progress = 0.0
            self._animation.start()

    def _on_glide_step(self, progress):
        self._glide_progress = float(progress)
        self.update()

    def _end_glide(self, redraw: bool = True):
        self._animation.stop()
        if self._gliding:
            self._gliding = []
            self._glide_cover = {}
            if redraw:
                self.redraw()

    def _square_rect(self, file: float, rank: float) -> QRectF:
        """Screen rectangle of a (possibly fractional) square position."""
        rect = self.board_rect()
        size = rect.width() / 8.0
        col, row = (file, 7 - rank) if self.orientation == chess.WHITE else (7 - file, rank)
        return QRectF(rect.left() + col * size, rect.top() + row * size, size, size)

    def set_animation_speed(self, speed: str):
        self._animation.setDuration(ANIMATION_SPEEDS_MS[speed])

    def set_coordinates(self, mode: str):
        self.coordinates = mode
        self.update()

    def _coordinate_margin(self) -> float:
        """Width of the strip left of and below the squares that holds the
        coordinates in "outside" mode."""
        if self.coordinates != "outside":
            return 0.0
        ratio = self.devicePixelRatioF()
        return round(max(14.0, min(self.width(), self.height()) * 0.04) * ratio) / ratio  # whole pixels

    def board_rect(self) -> QRectF:
        """The area covered by the 64 squares. Its side is a multiple of 8
        screen pixels, so every square edge falls exactly between two pixels:
        on a half-covered pixel the renderer blends in the dark background,
        which shows as dark lines between the squares, most of all around a
        highlighted one."""
        w = float(self.width())
        h = float(self.height())
        margin = self._coordinate_margin()
        ratio = self.devicePixelRatioF()
        frame = 1.0  # room for the thin frame around the squares
        side = math.floor((min(w, h) - margin - 2 * frame) * ratio / 8) * 8 / ratio
        return QRectF(margin + frame, frame, side, side)

    def _paint_arrow(self, painter: QPainter, arrow: tuple[int, int], color: QColor, width: float):
        """Arrow in Lichess' proportions; width: of the shaft, in squares."""
        side = self.board_rect().width() / 8.0
        start, end = (
            self._square_rect(chess.square_file(square), chess.square_rank(square)).center()
            for square in arrow
        )
        length = math.hypot(end.x() - start.x(), end.y() - start.y())
        if length == 0:
            return
        along = QPointF((end.x() - start.x()) / length, (end.y() - start.y()) / length)
        across = QPointF(-along.y(), along.x())
        width *= side
        shaft_end = end - along * (side * ENGINE_ARROW_MARGIN)
        # the head's base lies 2.05 shaft widths before the shaft's end, its tip 0.95 after it
        base = shaft_end - along * (2.05 * width)
        tip = shaft_end + along * (0.95 * width)

        shaft = QPainterPath(start)
        shaft.lineTo(shaft_end)
        stroker = QPainterPathStroker()
        stroker.setWidth(width)
        stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
        head = QPainterPath()
        head.addPolygon(QPolygonF([base + across * (2 * width), tip, base - across * (2 * width)]))
        head.closeSubpath()
        # united, so that a translucent color isn't doubled where shaft and head overlap
        painter.fillPath(stroker.createStroke(shaft).united(head), color)

    def _paint_mark(self, painter: QPainter):
        """Train mode: a round badge over the upper right corner of the
        target square of the user's move, as on Lichess: green with a white
        tick (right) or red with a white cross (wrong). 0.4 of a square
        across, its centre 0.08 of a square in from the square's top and
        right edges; on the board's right-hand file it stays inside the board."""
        square, right = self.mark
        rect = self._square_rect(chess.square_file(square), chess.square_rank(square))
        side = rect.width()
        badge = side * 0.4
        left = min(rect.right() - side * 0.08 - badge / 2, self.board_rect().right() - badge)
        circle = QRectF(left, rect.top() + side * 0.08 - badge / 2, badge, badge)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        # a soft shadow, a little below the circle (as in the Android app)
        shadow = circle.translated(0, badge * 0.07).adjusted(-badge * 0.1, -badge * 0.1, badge * 0.1, badge * 0.1)
        glow = QRadialGradient(shadow.center(), shadow.width() / 2)
        glow.setColorAt(0.0, QColor(0, 0, 0, 115))
        glow.setColorAt(0.75, QColor(0, 0, 0, 90))
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setBrush(glow)
        painter.drawEllipse(shadow)
        painter.setBrush(RIGHT_COLOR if right else WRONG_COLOR)
        painter.drawEllipse(circle)
        # a bold white tick or cross with rounded ends
        pen = QPen(QColor("#ffffff"), badge * 0.17)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        def at(x: float, y: float) -> QPointF:
            return QPointF(circle.left() + badge * x, circle.top() + badge * y)

        if right:
            painter.drawPolyline(at(0.25, 0.52), at(0.43, 0.70), at(0.76, 0.34))
        else:
            painter.drawLine(at(0.33, 0.33), at(0.67, 0.67))
            painter.drawLine(at(0.67, 0.33), at(0.33, 0.67))
        painter.restore()

    def _paint_star_flash(self, painter: QPainter, t: float):
        """The star of flash_star at progress t (0-1): it grows quickly to
        its size, stays, then fades out."""
        board = self.board_rect()
        grow = min(1.0, t / 0.25)
        size = board.width() * 0.45 * (0.5 + 0.5 * (1 - (1 - grow) ** 3))
        alpha = 1.0 if t < 0.55 else max(0.0, 1 - (t - 0.55) / 0.45)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(alpha)
        center = board.center()
        star = _star_path(center, size / 2)
        painter.fillPath(star, LIME)  # plain, without a rim or shadow
        painter.restore()

    def _paint_user_shapes(self, painter: QPainter):
        side = self.board_rect().width() / 8.0
        shapes = [(shape, False) for shape in self._user_shapes]
        if self._drawing_shape is not None:
            shapes.append((self._drawing_shape, True))
        for (origin, target), in_progress in shapes:
            painter.setOpacity(0.9 if in_progress else 1.0)
            scale = 0.85 if in_progress else 1.0  # slightly lighter while the button is held, as on Lichess
            if origin == target:
                ring = side * USER_CIRCLE_WIDTH * scale
                rect = self._square_rect(chess.square_file(origin), chess.square_rank(origin))
                painter.setPen(QPen(USER_SHAPE_COLOR, ring))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                radius = side / 2 - ring / 2
                painter.drawEllipse(rect.center(), radius, radius)
            else:
                self._paint_arrow(painter, (origin, target), USER_SHAPE_COLOR, USER_ARROW_WIDTH * scale)
        painter.setOpacity(1.0)

    def _paint_coordinates(self, painter: QPainter):
        if self.coordinates == "off":
            return
        rect = self.board_rect()
        side = rect.width() / 8.0
        white_down = self.orientation == chess.WHITE
        files = "abcdefgh" if white_down else "hgfedcba"
        ranks = "87654321" if white_down else "12345678"
        font = QFont(self.font())
        font.setBold(self.coordinates == "inside")  # the small corner letters need the weight
        painter.save()
        if self.coordinates == "outside":
            margin = self._coordinate_margin()
            font.setPixelSize(max(9, round(margin * 0.7)))
            painter.setFont(font)
            painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
            for i in range(8):
                painter.drawText(QRectF(0, rect.top() + i * side, margin, side), Qt.AlignmentFlag.AlignCenter, ranks[i])
                painter.drawText(
                    QRectF(rect.left() + i * side, rect.bottom(), side, margin), Qt.AlignmentFlag.AlignCenter, files[i]
                )
        else:
            # as on Lichess: ranks in the top right corner of the right-hand
            # squares, files in the bottom left corner of the bottom squares,
            # each in the color of the other kind of square
            colors = BOARD_COLORS.get(self.get_mode(), BOARD_COLORS["VIEW"])
            light, dark = QColor(colors["square light"]), QColor(colors["square dark"])
            # sizes and distances measured on a Lichess board, as fractions of a square
            font.setPixelSize(max(8, round(side * 0.22)))
            painter.setFont(font)
            metrics = QFontMetricsF(font)
            for i in range(8):
                # the top right and the bottom left square are dark whichever
                # side is at the bottom; from there the colors alternate
                painter.setPen(dark if i % 2 == 1 else light)
                # rank: top of the digit 0.09 below the square's top, 0.05 from its right edge
                painter.drawText(
                    QPointF(
                        rect.right() - side * 0.05 - metrics.horizontalAdvance(ranks[i]),
                        rect.top() + i * side + side * 0.09 + metrics.capHeight(),
                    ),
                    ranks[i],
                )
                # file: the letter stands 0.06 above the square's bottom, 0.07 from its left edge
                painter.drawText(QPointF(rect.left() + i * side + side * 0.07, rect.bottom() - side * 0.06), files[i])
        painter.restore()

    def redraw(self):
        board = self.get_board()
        mode = self.get_mode()
        colors = BOARD_COLORS.get(mode, BOARD_COLORS["VIEW"])
        display_board = board
        fill = {}
        self._target_marks = {}

        if self.selected is not None:
            # a piece is actually selected (clicked): show it and where it can go
            piece = board.piece_at(self.selected)
            if piece is not None and piece.color == board.turn:
                fill[self.selected] = SELECTED_SQUARE_COLOR
                # painted over the board in paintEvent; True = capture
                self._target_marks = {
                    target: board.piece_at(target) is not None
                    for target in self._legal_targets(board, self.selected)
                }
        elif self.hover_square is not None:
            # merely hovering: highlight the start square only, no targets
            piece = board.piece_at(self.hover_square)
            if piece is not None and piece.color == board.turn:
                fill[self.hover_square] = DRAG_SOURCE_COLOR

        if self.selected is not None and self.dragging:
            display_board = board.copy()
            display_board.remove_piece_at(self.selected)
        if self._gliding:
            display_board = display_board.copy()
            for square, piece in self._glide_cover.items():
                display_board.set_piece_at(square, piece)  # None removes

        # the arrows are painted over the board in paintEvent

        lastmove = board.move_stack[-1] if board.move_stack else None
        svg_data = chess.svg.board(
            board=display_board,
            lastmove=lastmove,
            fill=fill,
            colors=colors,
            orientation=self.orientation,
            coordinates=False,
            check=board.king(board.turn) if board.is_check() else None,
        )

        self.renderer.load(svg_data.encode("utf-8"))
        self.repaint()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.renderer.render(painter, self.board_rect())
        self._paint_coordinates(painter)
        for square, is_capture in self._target_marks.items():
            rect = self._square_rect(chess.square_file(square), chess.square_rank(square))
            side = rect.width()
            mark = QPainterPath()
            if is_capture:
                circle = QPainterPath()
                circle.addEllipse(rect.center(), side * TARGET_CAPTURE_RADIUS, side * TARGET_CAPTURE_RADIUS)
                mark.addRect(rect)
                mark = mark.subtracted(circle)
            else:
                mark.addEllipse(rect.center(), side * TARGET_DOT_RADIUS, side * TARGET_DOT_RADIUS)
            painter.fillPath(mark, TARGET_CAPTURE_COLOR if is_capture else TARGET_MARK_COLOR)
        # the book move arrows (lime, as in the Android app) go on top of the
        # wide blue engine arrows, so both stay visible when the hovered book
        # move is the engine's move
        for origin, target, scale in reversed(self.engine_arrows):  # the best move on top
            self._paint_arrow(painter, (origin, target), ENGINE_ARROW_COLOR, ENGINE_ARROW_WIDTH * scale)
        for arrow in ([self.hover_arrow] if self.hover_arrow is not None else []) + self.hint_arrows:
            self._paint_arrow(painter, arrow, LIME, BOOK_ARROW_WIDTH)
        self._paint_user_shapes(painter)
        t = self._glide_progress
        for piece, origin, target in self._gliding:
            renderer = self._piece_renderers.get(piece.symbol())
            if renderer is None:
                renderer = QSvgRenderer(chess.svg.piece(piece).encode("utf-8"))
                self._piece_renderers[piece.symbol()] = renderer
            file = chess.square_file(origin) + (chess.square_file(target) - chess.square_file(origin)) * t
            rank = chess.square_rank(origin) + (chess.square_rank(target) - chess.square_rank(origin)) * t
            renderer.render(painter, self._square_rect(file, rank))
        if self.mark is not None:
            self._paint_mark(painter)
        if self._star_flash.state() == QVariantAnimation.State.Running:
            self._paint_star_flash(painter, self._star_flash.currentValue() or 0.0)
        if _is_green(self):  # framed as the lists and buttons
            painter.setPen(QPen(FRAME_COLOR, 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self.board_rect().adjusted(-0.5, -0.5, 0.5, 0.5))

    def resizeEvent(self, event):
        self.update()
        super().resizeEvent(event)

    @staticmethod
    def _legal_targets(board: chess.Board, from_square: int) -> list[int]:
        return [m.to_square for m in board.legal_moves if m.from_square == from_square]

    def _square_at(self, pos: QPoint) -> int | None:
        rect = self.board_rect()
        px, py = float(pos.x()), float(pos.y())
        if not (rect.left() <= px <= rect.right() and rect.top() <= py <= rect.bottom()):
            return None
        sq_size = rect.width() / 8.0
        col = int((px - rect.left()) / sq_size)
        row = int((py - rect.top()) / sq_size)

        col = min(7, max(0, col))
        row = min(7, max(0, row))

        if self.orientation == chess.WHITE:
            file, rank = col, 7 - row
        else:
            file, rank = 7 - col, row
        return chess.square(file, rank)

    @staticmethod
    def _build_move(board, from_sq, to_sq):
        piece = board.piece_at(from_sq)
        promotion = None
        if piece is not None and piece.piece_type == chess.PAWN:
            to_rank = chess.square_rank(to_sq)
            if (piece.color == chess.WHITE and to_rank == 7) or (
                piece.color == chess.BLACK and to_rank == 0
            ):
                promotion = chess.QUEEN
        return chess.Move(from_sq, to_sq, promotion=promotion)

    def _start_drag_label(self):
        board = self.get_board()
        piece = board.piece_at(self.selected)
        if piece is None:
            return
        size = max(1, int(self.board_rect().width() / 8.0))
        self._drag_label_size = size
        self.drag_label = QSvgWidget(self)
        self.drag_label.setFixedSize(size, size)
        self.drag_label.load(chess.svg.piece(piece, size=size).encode("utf-8"))
        self.drag_label.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.drag_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.drag_label.show()
        self.drag_label.raise_()

    def _move_drag_label(self, pos: QPoint):
        if self.drag_label is not None:
            half = self._drag_label_size // 2
            self.drag_label.move(pos.x() - half, pos.y() - half)

    def _end_drag_label(self):
        if self.drag_label is not None:
            self.drag_label.deleteLater()
            self.drag_label = None

    def clear_selection(self):
        """Drops a clicked/dragged piece selection. Called whenever the shown
        position changes from outside the board (move list, book list,
        keys, buttons): otherwise the old start square and its targets
        reappear as soon as the same side is to move again."""
        if self.drag_label is not None:
            self._end_drag_label()
        self.selected = None
        self.dragging = False
        self.press_pos = None

    def mousePressEvent(self, event):
        pos = event.position().toPoint()
        square = self._square_at(pos)
        if event.button() == Qt.MouseButton.RightButton:
            # start drawing: an arrow if dragged to another square, else a circle
            if square is not None:
                self._drawing_shape = (square, square)
                self.update()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._user_shapes:  # a left-click wipes the drawings, as on Lichess
            self._user_shapes = []
            self.update()
        if square is None:
            return
        board = self.get_board()

        self._deselect = square == self.selected
        if self.selected is not None:
            if square == self.selected:
                self.press_pos = pos  # the release tells whether it was a click or a drag
                return
            move = self._build_move(board, self.selected, square)
            if move in board.legal_moves:
                self.selected = None
                self.press_pos = None
                self.on_move(move)
                return

        piece = board.piece_at(square)
        if piece is not None and piece.color == board.turn:
            self.selected = square
            self.dragging = False
            self.press_pos = pos
            self.redraw()
        else:
            self.selected = None
            self.redraw()

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        sq = self._square_at(pos)
        if self._drawing_shape is not None:
            if sq is not None and sq != self._drawing_shape[1]:
                self._drawing_shape = (self._drawing_shape[0], sq)
                self.update()
            return
        if sq != self.hover_square:
            self.hover_square = sq
            if self.selected is None:
                self.redraw()

        if self.selected is None or self.press_pos is None:
            return
        if not self.dragging:
            if (pos - self.press_pos).manhattanLength() < DRAG_THRESHOLD:
                return
            self.dragging = True
            self._start_drag_label()
            self.redraw()
        self._move_drag_label(pos)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            shape, self._drawing_shape = self._drawing_shape, None
            if shape is not None:
                if shape in self._user_shapes:
                    self._user_shapes.remove(shape)  # drawing a shape again removes it
                else:
                    self._user_shapes.append(shape)
                self.update()
            return
        if self.selected is None:
            return
        pos = event.position().toPoint()
        target = self._square_at(pos)
        from_sq = self.selected
        was_dragging = self.dragging
        self.press_pos = None

        if not was_dragging:
            if self._deselect:
                self.selected = None
                self.redraw()
            return

        self._end_drag_label()
        self.dragging = False

        if target is not None and target != from_sq:
            move = self._build_move(self.get_board(), from_sq, target)
            if move in self.get_board().legal_moves:
                self.selected = None
                self._dropped_square = target  # dropped by hand: nothing left to glide
                self.on_move(move)
                return
        self.redraw()

    def leaveEvent(self, event):
        if self.hover_square is not None:
            self.hover_square = None
            if self.selected is None:
                self.redraw()
        super().leaveEvent(event)


# --------------------------------------------------------------------------
# Move list with hover tracking
# --------------------------------------------------------------------------

DARK_SEPARATOR_COLOR = QColor("#808080")  # light grey: visible on dark list backgrounds

# Dark mode only: lighter track + clearly lighter handle, since many dark
# themes draw both almost in the list's background color. Applied to the
# scroll bars themselves, so the lists' own look (fonts, headers) is untouched.
DARK_SCROLLBAR_STYLE = """
QScrollBar:vertical { background: #3c3c3c; width: 14px; margin: 0; }
QScrollBar:horizontal { background: #3c3c3c; height: 14px; margin: 0; }
QScrollBar::handle:vertical { background: #8c8c8c; min-height: 28px; border-radius: 5px; margin: 2px; }
QScrollBar::handle:horizontal { background: #8c8c8c; min-width: 28px; border-radius: 5px; margin: 2px; }
QScrollBar::handle:hover { background: #b0b0b0; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
"""
GREEN_SCROLLBAR_STYLE = (DARK_SCROLLBAR_STYLE.replace("#3c3c3c", "#1f3d29")
                         .replace("#8c8c8c", "#4f8060").replace("#b0b0b0", "#6fa07f"))


def _separator_color(widget: QWidget, option=None) -> QColor:
    """Row/grid separator color shared by the score sheet and the book list:
    light grey in dark mode (the style's own grid color is barely visible
    there), the style's table grid color otherwise."""
    if _is_green(widget):
        return GREEN_SEPARATOR
    if widget.palette().color(QPalette.ColorRole.Base).lightness() < 128:
        return DARK_SEPARATOR_COLOR
    if option is None:  # the style answers only with an option (else 0 = transparent)
        option = QStyleOption()
        option.initFrom(widget)
    rgb = widget.style().styleHint(QStyle.StyleHint.SH_Table_GridLineColor, option, widget)
    return QColor.fromRgba(rgb & 0xFFFFFFFF)


class SeparatorFrame(QFrame):
    """1 px outer border around a list, in the same _separator_color() as
    the lines between its rows; replaces the list's own style frame."""

    def __init__(self, inner: QAbstractScrollArea):
        super().__init__()
        self.inner = inner
        inner.setFrameShape(QFrame.Shape.NoFrame)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.addWidget(inner)
        self._style_scrollbars()

    def _style_scrollbars(self):
        dark = self.inner.palette().color(QPalette.ColorRole.Base).lightness() < 128
        sheet = GREEN_SCROLLBAR_STYLE if _is_green(self.inner) else DARK_SCROLLBAR_STYLE if dark else ""
        for bar in (self.inner.verticalScrollBar(), self.inner.horizontalScrollBar()):
            if bar.styleSheet() != sheet:  # avoid restyling loops via PaletteChange
                bar.setStyleSheet(sheet)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange:  # light/dark switch at runtime
            self._style_scrollbars()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(FRAME_COLOR if _is_green(self.inner) else _separator_color(self.inner))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        painter.end()


def _draw_item_background(painter, opt: QStyleOptionViewItem):
    """Plain selection background for our list delegates. Deliberately not
    style.drawControl(CE_ItemViewItem): the Windows 11 style adds its own
    decorations there (an accent-colored bar at the item's left edge, focus
    markers) that don't fit the lists' look."""
    if opt.state & QStyle.StateFlag.State_Selected:
        painter.fillRect(opt.rect, opt.palette.color(QPalette.ColorRole.Highlight))


def _draw_item_text(painter, opt: QStyleOptionViewItem, index, indent: int, text: str):
    """Draws an item's text left-aligned at `indent` px from the cell's left
    edge, in the item's foreground color (or the selected-text color)."""
    if opt.state & QStyle.StateFlag.State_Selected:
        color = opt.palette.color(QPalette.ColorRole.HighlightedText)
    else:
        brush = index.data(Qt.ItemDataRole.ForegroundRole)
        color = brush.color() if brush is not None else opt.palette.color(QPalette.ColorRole.Text)
    painter.save()
    painter.setFont(opt.font)
    painter.setPen(color)
    painter.drawText(
        opt.rect.adjusted(indent, 0, 0, 0),
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        text,
    )
    painter.restore()


def _draw_transposition_mark(painter, x: float, center_y: float, size: float):
    """The transposition mark: two lines merging into one arrow pointing
    right (two move orders, one position), size px wide and high, starting
    at x."""
    half = size / 2
    merge_x = x + size * 0.45
    tip_x = x + size
    head = size * 0.28
    path = QPainterPath()
    path.moveTo(x, center_y - half * 0.8)
    path.lineTo(merge_x, center_y)
    path.moveTo(x, center_y + half * 0.8)
    path.lineTo(merge_x, center_y)
    path.lineTo(tip_x, center_y)
    path.moveTo(tip_x - head, center_y - head)
    path.lineTo(tip_x, center_y)
    path.lineTo(tip_x - head, center_y + head)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(TRANSPOSITION_COLOR, max(1.5, size / 8))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(path)
    painter.restore()


STAR_ROLE = Qt.ItemDataRole.UserRole + 1  # book list: "own" (a starred move), "line" (on a star line) or None


class MoveItemDelegate(QStyledItemDelegate):
    """Paints the hover background, the row separator and
    the text by hand. The text starts at list_widget.text_indent_fn() px,
    so it can line up with the score sheet's moves.
    Deliberately not done via QSS (QListWidget::item { ... }) -- applying
    any stylesheet to ::item makes Qt's CSS engine take over painting for
    that sub-control, which silently stops respecting a background set via
    item.setBackground()/Qt::BackgroundRole. Painting both ourselves avoids
    that conflict entirely."""

    def __init__(self, list_widget: "HoverListWidget"):
        super().__init__(list_widget)
        self.list_widget = list_widget

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setHeight(_move_row_height(self.list_widget.fontMetrics()))
        return size

    def paint(self, painter, option, index):
        item = self.list_widget.item(index.row())
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = opt.text
        _draw_item_background(painter, opt)  # text comes last
        if item is not None and item is self.list_widget.hovered_item:
            painter.fillRect(option.rect, _hover_row_color(self.list_widget))  # translucent: blends on top
        # same color as the score sheet's grid, light/dark aware
        painter.save()
        painter.setPen(_separator_color(self.list_widget, option))
        painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
        painter.restore()
        indent_fn = self.list_widget.text_indent_fn
        indent = indent_fn() if indent_fn else 4
        _draw_item_text(painter, opt, index, indent, text)
        star = index.data(STAR_ROLE)
        if star is not None:
            # rightmost in the field: filled for a starred move, an outline
            # for a move on a star line that starts earlier
            radius = opt.rect.height() * 0.28
            center = QPointF(opt.rect.right() - radius - 8, opt.rect.center().y())
            path = _star_path(center, radius)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            if star == "own":
                painter.fillPath(path, STAR_COLOR)
            else:
                painter.strokePath(path, QPen(STAR_COLOR, 1.6))
            painter.restore()


class HoverListWidget(QListWidget):
    hoverChanged = pyqtSignal(object)

    POLL_INTERVAL_MS = 80

    def __init__(self):
        super().__init__()
        self.hovered_item: QListWidgetItem | None = None
        self.text_indent_fn = None  # () -> px from cell's left edge to the text; see MoveItemDelegate
        self.setItemDelegate(MoveItemDelegate(self))
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(self.POLL_INTERVAL_MS)
        self._poll_timer.timeout.connect(self._poll_hover)
        self._poll_timer.start()

    def _poll_hover(self):
        viewport = self.viewport()
        local_pos = viewport.mapFromGlobal(QCursor.pos())
        item = self.itemAt(local_pos) if viewport.rect().contains(local_pos) else None
        if item is not self.hovered_item:
            self.hovered_item = item
            viewport.update()  # repaint so the delegate reflects the new hover state
            self.hoverChanged.emit(item)

    def reset_hover(self):
        """Call after clear()/repopulating items: the old hovered item is
        gone, so drop the reference before the next poll touches it."""
        self.hovered_item = None


# --------------------------------------------------------------------------
# Manual size grip: QSizeGrip hands the actual resize off to the window
# manager (QPlatformWindow::startSystemResize()) on platforms that support
# it -- most Linux compositors do. Once that starts, Qt steps aside
# entirely, so if the WM has a bug leaving its own resize cursor stuck
# after the handoff, there's no Qt-level fix (we never get control back
# during the drag). This implements the resize by hand instead -- plain
# mouse events, plain QWidget::resize() calls -- so it never leaves Qt's
# control and can't be left in that stuck state.
# --------------------------------------------------------------------------

class OtbStyle(QProxyStyle):
    """Qt's Fusion style on every system, with the push buttons of dialogs
    and message boxes drawn as FlatButton (anthracite, thin white frame)
    and that frame around text fields, check boxes and radio buttons."""

    def __init__(self):
        super().__init__("fusion")

    def drawPrimitive(self, element, option, painter, widget=None):
        if element == QStyle.PrimitiveElement.PE_PanelButtonCommand:
            state = option.state
            if not state & QStyle.StateFlag.State_Enabled:
                surface = FlatButton.SURFACES["disabled"]
            elif state & (QStyle.StateFlag.State_Sunken | QStyle.StateFlag.State_On):
                surface = FlatButton.SURFACES["pressed"]
            elif state & QStyle.StateFlag.State_MouseOver:
                surface = FlatButton.SURFACES["hover"]
            else:
                surface = FlatButton.SURFACES["normal"]
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(FRAME_COLOR, 1.0))
            painter.setBrush(surface)
            painter.drawRoundedRect(QRectF(option.rect).adjusted(0.5, 0.5, -0.5, -0.5), FlatButton.RADIUS, FlatButton.RADIUS)
            painter.restore()
            return
        super().drawPrimitive(element, option, painter, widget)
        # check boxes and radio buttons: Fusion's dark outline vanishes on
        # the greens, so they get the buttons' white frame on top
        PE = QStyle.PrimitiveElement
        if element == PE.PE_Frame:  # lists and text boxes in dialogs
            painter.save()
            painter.setPen(QPen(FRAME_COLOR, 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(option.rect).adjusted(0.5, 0.5, -0.5, -0.5))
            painter.restore()
        if element == PE.PE_PanelLineEdit and getattr(option, "lineWidth", 0) > 0:  # text fields
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(FRAME_COLOR, 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(option.rect).adjusted(0.5, 0.5, -0.5, -0.5), 2, 2)
            painter.restore()
        if element in (PE.PE_IndicatorCheckBox, PE.PE_IndicatorItemViewItemCheck, PE.PE_IndicatorRadioButton):
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(FRAME_COLOR, 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if element == PE.PE_IndicatorRadioButton:
                side = min(option.rect.width(), option.rect.height()) - 1.0
                circle = QRectF(0, 0, side, side)
                circle.moveCenter(QRectF(option.rect).center())
                painter.drawEllipse(circle)
            else:
                side = min(option.rect.width(), option.rect.height()) - 1.0
                box = QRectF(0, 0, side, side)
                box.moveCenter(QRectF(option.rect).center())
                painter.drawRoundedRect(box, 2, 2)
            painter.restore()


class FlatButton(QPushButton):
    """A flat, anthracite icon button with rounded corners, a thin white
    frame and a white symbol: lighter under the mouse, darker while pressed.
    The same in light and dark mode."""
    RADIUS = 6.0
    SURFACES = {"normal": ANTHRACITE, "hover": ANTHRACITE_HOVER,
                "pressed": QColor("#141517"), "disabled": QColor("#1a1b1d")}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)  # repaint on enter/leave

    def paintEvent(self, event):
        if not self.isEnabled():
            state = "disabled"
        elif self.isDown():
            state = "pressed"
        elif self.underMouse():
            state = "hover"
        else:
            state = "normal"
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(FRAME_COLOR, 1.0))
        painter.setBrush(self.SURFACES[state])
        painter.drawRoundedRect(rect, self.RADIUS, self.RADIUS)

        icon_size = self.iconSize()
        icon_rect = QRectF(0, 0, icon_size.width(), icon_size.height())
        icon_rect.moveCenter(rect.center())
        mode = QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled
        self.icon().paint(painter, icon_rect.toRect(), Qt.AlignmentFlag.AlignCenter, mode)
        if self.text():  # a text button (About's OK): silver like the symbols
            painter.setOpacity(0.45 if state == "disabled" else 1.0)
            painter.setPen(NAV_BUTTON_ICON_COLOR)
            painter.setFont(self.font())
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.text())

class ManualSizeGrip(QWidget):
    """left=True: the grip for the bottom left corner. Dragging it moves the
    window's left edge, so the window has to be moved along with the resize.
    A Wayland client can't move its own window; there the left grip has to
    hand the resize to the compositor after all."""
    GRIP_SIZE = 28

    def __init__(self, parent=None, left: bool = False):
        super().__init__(parent)
        self.left = left
        self.setFixedSize(self.GRIP_SIZE, self.GRIP_SIZE)
        self.setCursor(Qt.CursorShape.SizeBDiagCursor if left else Qt.CursorShape.SizeFDiagCursor)
        self._dragging = False
        self._drag_start_pos: QPoint | None = None
        self._start_size = None
        self._start_geometry = None

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = painter.pen()
        pen.setColor(self.palette().color(self.foregroundRole()))
        pen.setWidth(2)
        painter.setPen(pen)
        w, h = self.width(), self.height()
        for offset in (6, 13, 20):
            if self.left:
                painter.drawLine(offset, h - 2, 2, h - offset)
            else:
                painter.drawLine(w - offset, h - 2, w - 2, h - offset)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self.left and QApplication.platformName().startswith("wayland"):
                handle = self.window().windowHandle()
                if handle is not None:
                    handle.startSystemResize(Qt.Edge.BottomEdge | Qt.Edge.LeftEdge)
                event.accept()
                return
            self._dragging = True
            self._drag_start_pos = event.globalPosition().toPoint()
            self._start_size = self.window().size()
            self._start_geometry = self.window().geometry()
            event.accept()

    def mouseMoveEvent(self, event):
        if not self._dragging:
            return
        delta = event.globalPosition().toPoint() - self._drag_start_pos
        window = self.window()
        new_height = max(window.minimumHeight(), self._start_size.height() + delta.y())
        if self.left:
            # minimumSizeHint too: if the layout refused a smaller width, the right edge would wander
            min_width = max(window.minimumWidth(), window.minimumSizeHint().width())
            new_width = max(min_width, self._start_size.width() - delta.x())
            start = self._start_geometry
            window.setGeometry(start.x() + start.width() - new_width, start.y(), new_width, new_height)
        else:
            new_width = max(window.minimumWidth(), self._start_size.width() + delta.x())
            window.resize(new_width, new_height)
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            event.accept()


def _move_row_height(metrics) -> int:
    """Row height shared by the score sheet and the book list: the font's
    full height (ascent + descent, so the tail of g/p/y fits) plus about a
    third of it as breathing room."""
    return round(metrics.height() * 1.35)


def _move_list_font(base: QFont) -> QFont:
    """The font shared by all move lists: twice the default size."""
    font = QFont(base)
    if font.pointSize() > 0:
        font.setPointSize(font.pointSize() * 2)
    else:
        font.setPixelSize(font.pixelSize() * 2)
    return font


class SeparatorLineDelegate(QStyledItemDelegate):
    """Item painting for the Transpositions list like the move lists: plain
    selection, grey hover, text and the shared thin line below each row."""

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        _draw_item_background(painter, opt)
        if getattr(opt.widget, "hovered_row", None) == index.row():
            painter.fillRect(opt.rect, _hover_row_color(opt.widget))
        _draw_item_text(painter, opt, index, 6, opt.text)
        painter.save()
        painter.setPen(_separator_color(option.widget, option))
        painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
        painter.restore()


class TranspositionsDialog(QDialog):
    """Lists every move order from the starting position to a transposition,
    one PGN movetext line per row. Left-click or the up/down keys load a
    line via on_select(moves), right-click copies its PGN. current: the move
    order that is on the board right now, shown selected if it is listed."""

    def __init__(
        self,
        lines: list[tuple[str, list[chess.Move]]],
        truncated: bool,
        on_select,
        parent=None,
        current: list[chess.Move] | None = None,
    ):
        # No parent window but application-modal: the main window stays
        # blocked while the dialog is open, yet GNOME doesn't attach it to the
        # main window (attach-modal-dialogs), so it can be moved on its own --
        # e.g. off the board to watch the loaded lines.
        super().__init__(None)
        self._centered_on = parent
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        # No window title: the window manager decides its alignment (GNOME
        # centers it), so a left-aligned heading is shown inside instead.
        self.setWindowTitle(" ")  # " " not "": Qt replaces an empty title with the app name (otb.py)

        self.list_widget = QListWidget()
        self.list_widget.setFont(_move_list_font(self.list_widget.font()))  # same as the move lists
        metrics = self.list_widget.fontMetrics()
        for pgn, moves in lines:
            item = QListWidgetItem(pgn)
            item.setData(Qt.ItemDataRole.UserRole, moves)
            # same row height as the move lists (room for the tail of g/p/y)
            item.setSizeHint(QSize(metrics.horizontalAdvance(pgn) + 12, _move_row_height(metrics)))
            self.list_widget.addItem(item)
        self.list_widget.itemClicked.connect(
            lambda item: on_select(item.data(Qt.ItemDataRole.UserRole))
        )

        # Keyboard only (see eventFilter): a click is handled above, and
        # neither a right-click nor the list getting the focus -- both move
        # the current row as well -- may load a line.
        self._key_navigation = False

        def on_current_changed(item, _previous):
            if item is not None and self._key_navigation:
                on_select(item.data(Qt.ItemDataRole.UserRole))

        self.list_widget.currentItemChanged.connect(on_current_changed)
        self.list_widget.installEventFilter(self)
        for row, (_pgn, moves) in enumerate(lines):
            if moves == current:
                self.list_widget.setCurrentRow(row)
        # hover tracked by hand (painted by SeparatorLineDelegate), like the move lists
        self.list_widget.hovered_row = None
        self.list_widget.setMouseTracking(True)
        self.list_widget.viewport().installEventFilter(self)
        self.list_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_widget.customContextMenuRequested.connect(self._on_context_menu)
        self.list_widget.setItemDelegate(SeparatorLineDelegate(self.list_widget))

        layout = QVBoxLayout(self)
        heading = QLabel("Transpositions")
        heading_font = heading.font()
        heading_font.setBold(True)
        heading_font.setPointSizeF(heading_font.pointSizeF() * 1.4)
        heading.setFont(heading_font)
        layout.addWidget(heading)
        caption = f"{len(lines)} move orders lead to this position"
        if truncated:
            caption += f" (only the first {len(lines)} shown)"
        layout.addWidget(QLabel(
            caption + ".\nLeft-click a line or use the arrow keys to load it, right-click to copy the PGN."
        ))
        layout.addWidget(SeparatorFrame(self.list_widget))  # same outer frame as the move lists
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.list_widget.setFocus()  # arrow keys work right away

        # Big enough for the longest line and all lines (plus margins, a
        # scrollbar and the heading/buttons), capped at 90% of the screen
        # width and 70% of its height; beyond that the list scrolls.
        lw = self.list_widget
        content_width = lw.sizeHintForColumn(0) + 2 * lw.frameWidth()
        content_width += lw.verticalScrollBar().sizeHint().width() + 40
        rows = max(lw.count(), 1)
        # +1 row of slack, so the last row never needs a scroll bar
        list_height = (rows + 1) * lw.sizeHintForRow(0) + 2 * lw.frameWidth()
        content_height = list_height + self.sizeHint().height() - lw.sizeHint().height() + 8
        screen = self.screen().availableGeometry() if self.screen() else None
        max_width = int(screen.width() * 0.9) if screen else content_width
        max_height = int(screen.height() * 0.7) if screen else content_height
        self.resize(max(560, min(content_width, max_width)), max(300, min(content_height, max_height)))

    def showEvent(self, event):
        super().showEvent(event)
        # without a parent the window manager may place it anywhere: start
        # centered on the main window (Wayland ignores this and decides itself)
        if self._centered_on is not None:
            frame = self.frameGeometry()
            frame.moveCenter(self._centered_on.frameGeometry().center())
            self.move(frame.topLeft())

    def _set_hovered_row(self, row: int | None):
        if row != self.list_widget.hovered_row:
            self.list_widget.hovered_row = row
            self.list_widget.viewport().update()

    def eventFilter(self, obj, event):
        if obj is self.list_widget:
            if event.type() == QEvent.Type.KeyPress:
                self._key_navigation = True
                if event.key() == Qt.Key.Key_Down and not self.list_widget.selectedItems():
                    self.list_widget.setCurrentRow(-1)  # nothing selected yet: start at the first line
                    self.list_widget.setCurrentRow(0)
                    return True
            elif event.type() in (QEvent.Type.KeyRelease, QEvent.Type.FocusIn, QEvent.Type.FocusOut):
                self._key_navigation = False
        if obj is self.list_widget.viewport():
            if event.type() == QEvent.Type.MouseMove:
                index = self.list_widget.indexAt(event.position().toPoint())
                self._set_hovered_row(index.row() if index.isValid() else None)
            elif event.type() == QEvent.Type.Leave:
                self._set_hovered_row(None)
        return super().eventFilter(obj, event)

    def _on_context_menu(self, pos):
        item = self.list_widget.itemAt(pos)
        if item is None:
            return
        menu = QMenu(self)
        copy_action = menu.addAction("Copy PGN")
        if menu.exec(self.list_widget.mapToGlobal(pos)) == copy_action:
            # '*' = PGN result terminator (unknown)
            _copy_text(f"{item.text()} *\n", self, self.list_widget.mapToGlobal(pos))


class CopiedNote(QWidget):
    """A small box over the window, "Copied to clipboard" with a green tick,
    that goes away by itself. It takes neither clicks nor the keyboard."""

    SHOW_MS = 1000
    TEXT = "Copied to clipboard"

    def __init__(self, window: QWidget, pos: QPoint):
        super().__init__(window)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        font = QFont(self.font())
        font.setPointSizeF(font.pointSizeF() * 1.15)
        self.setFont(font)
        metrics = QFontMetricsF(font)
        self.resize(math.ceil(metrics.horizontalAdvance(self.TEXT) + metrics.height() * 3.0),
                    math.ceil(metrics.height() * 2.2))
        # around pos (global), but inside the window
        corner = window.mapFromGlobal(pos) - self.rect().center()
        self.move(max(0, min(corner.x(), window.width() - self.width())),
                  max(0, min(corner.y(), window.height() - self.height())))
        QTimer.singleShot(self.SHOW_MS, self.deleteLater)
        self.show()
        self.raise_()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(FRAME_COLOR, 1.0))
        painter.setBrush(ANTHRACITE)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 6, 6)
        unit = QFontMetricsF(self.font()).height()
        left, top = unit * 0.7, (self.height() - unit) / 2
        tick = QPolygonF([QPointF(left + unit * x, top + unit * y) for x, y in ((0.05, 0.55), (0.35, 0.85), (0.95, 0.2))])
        painter.setPen(QPen(SYNCED_COLOR, unit * 0.18, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        painter.drawPolyline(tick)
        painter.setPen(BUTTON_SYMBOL_COLOR)
        painter.drawText(QRectF(self.rect()).adjusted(left + unit * 1.45, 0, 0, 0),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.TEXT)


def _copy_text(text: str, widget: QWidget, pos: QPoint):
    """To the clipboard, confirmed in widget's window at pos (global)."""
    QApplication.clipboard().setText(text)
    CopiedNote(widget.window(), pos)


class UndoNote(QFrame):
    """A small box over the window: what was done, an Undo and an OK button. Goes away by itself after a while."""

    SHOW_MS = 8000

    def __init__(self, window: QWidget, text: str, undo, area: QRect):
        """undo is called when the button is clicked; the box stands in the
        middle of the lower edge of area (in the window)."""
        super().__init__(window)
        font = QFont(self.font())
        font.setPointSizeF(font.pointSizeF() * 1.15)
        self.label = QLabel(text)
        self.label.setFont(font)
        self.undo_button, self.ok_button = QPushButton("Undo"), QPushButton("OK")
        self.undo_button.clicked.connect(undo)
        self.ok_button.clicked.connect(self.dismiss)
        self.label.setStyleSheet(f"color: {BUTTON_SYMBOL_COLOR.name()};")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 6, 6, 6)
        layout.setSpacing(4)
        layout.addWidget(self.label)
        layout.addSpacing(6)
        for button, color in ((self.undo_button, SYNCED_COLOR), (self.ok_button, BUTTON_SYMBOL_COLOR)):
            button.setFont(font)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the keys stay with the board
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setStyleSheet(
                f"QPushButton {{ color: {color.name()}; background: transparent; border: none;"
                " padding: 4px 10px; font-weight: bold; }"
                f"QPushButton:hover {{ background: {ANTHRACITE_HOVER.name()}; border-radius: 4px; }}")
            layout.addWidget(button)
        self.adjustSize()
        left = area.center().x() - self.width() // 2
        self.move(max(0, min(left, window.width() - self.width())), max(0, area.bottom() - self.height() - 10))
        self._timer = QTimer(self, singleShot=True, interval=self.SHOW_MS)
        self._timer.timeout.connect(self.dismiss)
        self._timer.start()
        self.show()
        self.raise_()

    def dismiss(self):
        self._timer.stop()
        self.hide()
        self.deleteLater()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(FRAME_COLOR, 1.0))
        painter.setBrush(ANTHRACITE)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 6, 6)


class FenSearchDialog(QDialog):
    """Asks for a FEN and shows the result of search(fen) -> message below
    the input; the dialog stays open so another FEN can be tried."""

    def __init__(self, search, parent=None):
        super().__init__(parent)
        self.setWindowTitle(" ")
        self.resize(560, 220)
        self.search = search

        heading = QLabel("Search for Position by FEN")
        heading_font = heading.font()
        heading_font.setBold(True)
        heading_font.setPointSizeF(heading_font.pointSizeF() * 1.4)
        heading.setFont(heading_font)

        self.fen_edit = QLineEdit()
        self.fen_edit.setPlaceholderText("e.g. rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1")
        self.fen_edit.setClearButtonEnabled(True)

        self.result_label = QLabel()
        self.result_label.setWordWrap(True)
        self.result_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        buttons = QDialogButtonBox()
        search_button = buttons.addButton("Search", QDialogButtonBox.ButtonRole.AcceptRole)
        search_button.setDefault(True)  # Enter in the FEN field searches
        buttons.addButton(QDialogButtonBox.StandardButton.Close)
        buttons.accepted.connect(self._on_search)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(self.fen_edit)
        layout.addWidget(self.result_label, 1)
        layout.addWidget(buttons)

    def _on_search(self):
        fen = self.fen_edit.text().strip()
        if fen:
            self.result_label.setText(self.search(fen))


def _choose_folder(parent, title: str, start: str) -> str | None:
    """Folder chooser whose confirm button says "Select Folder": the stock
    one (QFileDialog.getExistingDirectory) labels it "Open" on some desktops,
    as if a file were to be opened. Returns None if cancelled."""
    dialog = QFileDialog(parent, title, start)
    dialog.setFileMode(QFileDialog.FileMode.Directory)
    dialog.setOption(QFileDialog.Option.ShowDirsOnly, True)
    dialog.setLabelText(QFileDialog.DialogLabel.Accept, "Select Folder")
    if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.selectedFiles():
        return None
    return dialog.selectedFiles()[0]


class BookFolderDialog(QDialog):
    """Shows the book folder setting; the "…" button behind the path opens
    the folder chooser. The new folder counts only when confirmed with OK."""

    def __init__(self, folder: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(" ")
        self.setMinimumWidth(520)
        self.folder = folder

        heading = QLabel("Book Folder")
        heading_font = heading.font()
        heading_font.setBold(True)
        heading_font.setPointSizeF(heading_font.pointSizeF() * 1.4)
        heading.setFont(heading_font)
        caption = QLabel("New books are created in this folder, and Open Book starts there.")

        self.path_edit = QLineEdit(folder)
        self.path_edit.setReadOnly(True)
        choose_button = QPushButton("…")
        choose_button.setToolTip("Select another folder")
        choose_button.setAutoDefault(False)
        choose_button.setFixedWidth(choose_button.fontMetrics().horizontalAdvance("…") + 24)
        choose_button.clicked.connect(self._choose)
        path_row = QHBoxLayout()
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(choose_button)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(caption)
        layout.addLayout(path_row)
        layout.addWidget(buttons)

    def _choose(self):
        folder = _choose_folder(self, "Set Book Folder", self.folder)
        if folder:
            self.folder = folder
            self.path_edit.setText(folder)


class SyncJob(QObject):
    """Syncs books with Google Drive in a background thread (run), one after
    the other. done(outcome): {"lines": what happened, "problems": errors,
    "signed_out": the access was withdrawn, "offline": Google can't be
    reached, "synced": (path, SyncResult.stamp) of each book done, and when
    the user has to decide about a book: "decide" (the Decision) and "index"
    (where in books to go on)}. decision: the user's answer for the first book."""

    progress = pyqtSignal(str)
    done = pyqtSignal(object)

    def __init__(self, token: str, state_dir: str, books: list[tuple[str, str]], decision: str | None = None):
        super().__init__()
        self.token, self.state_dir = token, state_dir
        self.books = books
        self.decision = decision

    def run(self):
        lines, problems, synced, signed_out, offline = [], [], [], False, False
        try:
            drive = GoogleDrive(self.token)
            self.progress.emit("Connecting to Google Drive…")
            drive.check()
            state = SyncState(self.state_dir)
            for index, (path, name) in enumerate(self.books):
                self.progress.emit(f"Syncing {name}…")
                try:
                    result = sync_book(drive, state, path, name, self.decision if index == 0 else None)
                    lines.append(result.describe())
                    synced.append((path, result.stamp))
                except Decision as question:
                    self.done.emit({"lines": lines, "problems": problems, "synced": synced,
                                    "decide": question, "index": index})
                    return
                except NotSignedIn:
                    raise
                except Offline as error:
                    problems.append(f"{name}: {error}")
                    offline = True
                    break
                except (SyncError, OSError) as error:
                    problems.append(f"{name}: {error}")
        except NotSignedIn as error:
            problems.append(str(error))
            signed_out = True
        except Offline as error:
            problems.append(str(error))
            offline = True
        except SyncError as error:
            problems.append(str(error))
        except Exception as error:  # noqa: BLE001 -- reported, never a silent dead thread
            diagnostics.log_error("Sync", error)
            problems.append(f"Sync failed: {error}")
        self.done.emit({"lines": lines, "problems": problems, "synced": synced,
                        "signed_out": signed_out, "offline": offline})


class DriveJob(QObject):
    """One piece of work on Google Drive in a background thread:
    done(what work(GoogleDrive) returned, or the exception it raised)."""

    done = pyqtSignal(object)

    def __init__(self, token: str, work):
        super().__init__()
        self.token, self.work = token, work

    def run(self):
        try:
            result = self.work(GoogleDrive(self.token))
        except Exception as error:  # noqa: BLE001 -- handed to the window
            result = error
        self.done.emit(result)


class SignInJob(QObject):
    """Google's sign-in in a background thread: open_page(url) asks the
    window to show Google's page in the browser; then done(refresh token)
    or failed(message)."""

    open_page = pyqtSignal(str)
    done = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.cancelled = False

    def run(self):
        try:
            token = browser_sign_in(self.open_page.emit, lambda: self.cancelled)
        except SyncError as error:
            if not self.cancelled:
                self.failed.emit(str(error))
            return
        if not self.cancelled:
            self.done.emit(token)


class UpdateJob(QObject):
    """Runs work(job) for Check for Update in a background thread; done
    brings its result, or the UpdateError."""
    progress = pyqtSignal(int)  # percent
    done = pyqtSignal(object)

    def __init__(self, work):
        super().__init__()
        self.work = work
        self.cancelled = False

    def run(self):
        try:
            result = self.work(self)
        except update.Cancelled:
            result = None
        except update.UpdateError as error:
            result = error
        except Exception as error:  # noqa: BLE001 -- the window waits for an answer
            diagnostics.log_error("Check for Update", error)
            result = update.UpdateError(f"Something went wrong: {error}")
        self.done.emit(result)


class GoogleDriveDialog(QDialog):
    """Sync Books' Google Drive: signed in or not. Signing in opens Google's
    page in the browser, where the user allows access; the dialog notices."""

    def __init__(self, token: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(" ")
        self.setMinimumWidth(520)
        self.token = token
        self._job: SignInJob | None = None
        self._url = ""

        heading = QLabel("Google Drive")
        heading_font = heading.font()
        heading_font.setBold(True)
        heading_font.setPointSizeF(heading_font.pointSizeF() * 1.4)
        heading.setFont(heading_font)
        caption = QLabel(
            "<p>Sync Books keeps your White and Black books the same on all your devices.</p>"
            "<p><b>Your Drive stays private.</b> OTB can't see your files, photos or emails. Google gives it "
            "one hidden folder, just for your chess books. You can sign out at any time, and your books stay "
            "on this device.</p>"
            "<p>Google will ask you to allow access to OTB's own data: that is this folder.</p>"
        )
        caption.setWordWrap(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.again_button = QPushButton("Open the Page Again")
        self.again_button.setAutoDefault(False)
        self.again_button.clicked.connect(self._open_page)
        self.sign_button = QPushButton()
        self.sign_button.setAutoDefault(False)
        self.sign_button.clicked.connect(self._sign_in_or_out)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addWidget(heading)
        layout.addWidget(caption)
        layout.addWidget(self.status)
        layout.addWidget(self.again_button)
        layout.addWidget(self.sign_button)
        layout.addWidget(buttons)
        self._show_state()

    def _show_state(self, message: str = ""):
        waiting = self._job is not None
        if message:
            self.status.setText(message)
        elif waiting:
            self.status.setText("Your browser shows Google's page: choose your account and allow OTB access. "
                                "This window notices when you are done.")
        elif self.token:
            self.status.setText("Signed in: your books are synced with your Google Drive.")
        else:
            self.status.setText("Not signed in.")
        self.again_button.setVisible(waiting and bool(self._url))
        self.sign_button.setText("Cancel" if waiting else ("Sign Out" if self.token else "Sign In with Google"))
        self._fit_height()

    def _fit_height(self):
        """As high as the texts need: Qt does not let a window grow by itself
        when a wrapped text gets longer, it squeezes the lines together."""
        self.layout().activate()
        height = self.layout().totalHeightForWidth(self.minimumWidth())
        self.setMinimumHeight(height)
        self.resize(self.width(), height)

    def showEvent(self, event):
        super().showEvent(event)
        self._fit_height()  # the final fonts are known only now

    def _sign_in_or_out(self):
        if self._job is not None:
            self._cancel()
        elif self.token:
            sign_out(self.token)
            self.token = ""
        else:
            self._job = SignInJob()
            self._job.open_page.connect(self._got_page)
            self._job.done.connect(self._signed_in)
            self._job.failed.connect(self._failed)
            threading.Thread(target=self._job.run, daemon=True).start()
        self._show_state()

    def _got_page(self, url: str):
        self._url = url
        self._open_page()
        self._show_state()

    def _open_page(self):
        if self._url:
            QDesktopServices.openUrl(QUrl(self._url))

    def _signed_in(self, token: str):
        self.token, self._job, self._url = token, None, ""
        self._show_state()
        self.raise_()
        self.activateWindow()

    def _failed(self, message: str):
        self._job, self._url = None, ""
        self._show_state(message)

    def _cancel(self):
        if self._job is not None:
            self._job.cancelled = True
        self._job, self._url = None, ""

    def done(self, result):
        self._cancel()
        super().done(result)


class DriveBooksDialog(QDialog):
    """Open from Google Drive: the books there, one to choose (book).
    here: the names of the books this computer has open already."""

    def __init__(self, books: list[DriveBook], here: set[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle(" ")
        self.setMinimumWidth(520)
        self.books = books
        heading = QLabel("Open from Google Drive")
        heading_font = heading.font()
        heading_font.setBold(True)
        heading_font.setPointSizeF(heading_font.pointSizeF() * 1.4)
        heading.setFont(heading_font)
        caption = QLabel("The book is copied to this computer with its notes and stays in sync from then on.")
        self.list = QListWidget()
        self.list.setSpacing(4)
        for book in books:
            details = [book.color or "no color", f"{book.moves:,} move{'s' * (book.moves != 1)}"]
            if book.modified:
                details.append(f"changed {self._day(book.modified)}")
            if book.name in here:
                details.append("open on this computer")
            QListWidgetItem(f"{os.path.splitext(book.name)[0]}\n{' · '.join(details)}", self.list)
        self.list.setCurrentRow(next((i for i, b in enumerate(books) if b.name not in here), 0))
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        buttons = QDialogButtonBox()
        buttons.addButton("Open", QDialogButtonBox.ButtonRole.AcceptRole).setDefault(True)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        for widget in (heading, caption, self.list, buttons):
            layout.addWidget(widget)

    @staticmethod
    def _day(modified: str) -> str:
        try:
            when = datetime.datetime.fromisoformat(modified.replace("Z", "+00:00")).astimezone()
        except ValueError:
            return modified
        return f"{when.day} {when:%b %Y, %H:%M}"

    def book(self) -> DriveBook:
        return self.books[self.list.currentRow()]


class ReportDialog(QDialog):
    """Help > Report a Problem: what happened, and what may go into the
    report. after: what OTB noticed by itself (a crash or an error), None if
    the user asked for it. Both ticks are remembered."""

    def __init__(self, after: str | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Report a Problem")
        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        def text(words: str) -> QLabel:
            label = QLabel(words)
            label.setWordWrap(True)
            label.setMinimumWidth(460)
            return label

        if after is not None:
            layout.addWidget(text(f"<b>OTB had a problem</b><br>{html.escape(after)}<br>"
                                  "Would you send a report to help fix it?"))
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText("What happened, and what did you expect?")
        self.edit.setTabChangesFocus(True)
        self.edit.setMinimumHeight(5 * self.edit.fontMetrics().lineSpacing())
        layout.addWidget(self.edit, 1)  # it takes the room of a larger window
        layout.addWidget(text(
            "The report is a file with a picture of the window, the line on the board, your settings and book names, "
            "your last steps in OTB, error messages and details of this computer. "
            "OTB sends nothing by itself: you attach the file to a mail."))
        self.books = QCheckBox("Include my books and notes (helps most to find the problem)")
        self.books.setChecked(_settings().value("report_books", False, type=bool))
        layout.addWidget(self.books)
        # of a crash: what was in OTB's memory
        images, size = diagnostics.memory_images()
        self.memory = QCheckBox("Include the memory image of the crash" + (f" ({size / 1e6:.0f} MB)" if size else ""))
        self.memory.setChecked(bool(images) and _settings().value("report_memory", False, type=bool))
        self.memory.setVisible(bool(images))
        layout.addWidget(self.memory)
        warning = text("It shows exactly where OTB crashed, but may hold anything OTB had in memory, "
                       "also your books and your Google sign-in. Send it only to someone you trust.")
        warning.setContentsMargins(24, 0, 0, 0)
        warning.setVisible(bool(images))
        layout.addWidget(warning)
        self.has_images = bool(images)
        buttons = QDialogButtonBox()
        create = buttons.addButton("Create Report", QDialogButtonBox.ButtonRole.AcceptRole)
        create.setDefault(True)
        buttons.addButton("Not Now" if after is not None else "Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def resizeEvent(self, event):
        """Never lower than the texts need, wrapped at this width: Qt's own
        minimum doesn't count the wrapped lines, and they would overlap."""
        super().resizeEvent(event)
        self.setMinimumHeight(self.layout().totalHeightForWidth(self.width()))

    def accept(self):
        _settings().setValue("report_books", self.books.isChecked())
        if self.has_images:
            _settings().setValue("report_memory", self.memory.isChecked())
        super().accept()


class ReportJob(QObject):
    """Writes the report in a background thread: the system's tools may take a while."""

    done = pyqtSignal(object)  # the error, or None

    def __init__(self, target: str, content: dict):
        super().__init__()
        self.target, self.content = target, content

    def run(self):
        try:
            diagnostics.write_report(self.target, **self.content)
            self.done.emit(None)
        except Exception as error:  # noqa: BLE001 -- shown to the user
            diagnostics.log_error("Report", error)
            self.done.emit(error)


class InputLog(QObject):
    """Writes clicks and keys into the log, so that a problem can be
    reconstructed (shortcuts: _add_shortcut; menus: _build_menu). It watches the
    windows (QWindow), not every widget. Keys only where no text is written."""

    def __init__(self, parent: QObject):
        super().__init__(parent)
        self._watched: list = []
        QApplication.instance().focusWindowChanged.connect(self._window_changed)

    def _window_changed(self, window):
        if window is None:
            diagnostics.log("No window of OTB is active")
            return
        if window not in self._watched:
            self._watched.append(window)
            window.destroyed.connect(lambda _=None, window=window: self._watched.remove(window))
            window.installEventFilter(self)
        active = QApplication.activeWindow()
        text = f": {active.text()}" if isinstance(active, QMessageBox) else ""
        diagnostics.log(f"Window {type(active).__name__} \"{window.title()}\"{text}")

    def eventFilter(self, _window, event):
        kind = event.type()
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            at = event.globalPosition().toPoint()
            widget = QApplication.widgetAt(at)
            place = widget.mapFromGlobal(at) if widget is not None else at
            diagnostics.log(f"Mouse {event.button().name} {'down' if kind == QEvent.Type.MouseButtonPress else 'up'} "
                            f"on {type(widget).__name__} {place.x()},{place.y()}")
        elif kind == QEvent.Type.KeyPress:
            writing = isinstance(QApplication.focusWidget(), (QLineEdit, QPlainTextEdit))
            diagnostics.log("Key in a text" if writing else f"Key {QKeySequence(event.keyCombination()).toString()!a}")
        return False


class NewBookDialog(QDialog):
    """Asks for the name and the repertoire color of a new book. The color
    is mandatory and also shows in the file name as a W_, B_ or WB_ prefix.
    The book goes into `folder` (the book folder setting), which is shown
    and can be changed. color: preset that can't be changed (the caller
    needs that color)."""

    def __init__(self, folder: str, color: str | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(" ")
        self.setMinimumWidth(460)
        self.folder = folder

        heading = QLabel("New Book")
        heading_font = heading.font()
        heading_font.setBold(True)
        heading_font.setPointSizeF(heading_font.pointSizeF() * 1.4)
        heading.setFont(heading_font)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Name, e.g. sicilian")
        self.name_edit.textChanged.connect(self._update)

        self.color_buttons = {name: QRadioButton(name) for name in BOOK_COLORS.values()}
        color_row = QHBoxLayout()
        color_row.addWidget(QLabel("Repertoire for:"))
        for name, button in self.color_buttons.items():
            button.setChecked(name == color)
            button.setEnabled(color is None)
            button.toggled.connect(self._update)
            color_row.addWidget(button)
        color_row.addStretch(1)

        # the book folder setting (File > Set Book Folder); changing it here
        # changes the setting once the book is created
        self.folder_label = QLabel()
        self.folder_label.setWordWrap(True)
        self.folder_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        folder_button = QPushButton("Change…")
        folder_button.setAutoDefault(False)
        folder_button.clicked.connect(self._choose_folder)
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder_label, 1)
        folder_row.addWidget(folder_button)
        self.path_label = QLabel()

        buttons = QDialogButtonBox()
        self.create_button = buttons.addButton("Create", QDialogButtonBox.ButtonRole.AcceptRole)
        self.create_button.setDefault(True)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(self.name_edit)
        layout.addLayout(color_row)
        layout.addLayout(folder_row)
        layout.addWidget(self.path_label)
        layout.addWidget(buttons)
        self._update()

    def color(self) -> str | None:
        return next((name for name, button in self.color_buttons.items() if button.isChecked()), None)

    def path(self) -> str | None:
        """Full path of the book file, or None while name or color is missing
        or the name can't be a file name."""
        name = self.name_edit.text().strip()
        if name.lower().endswith(".bin"):
            name = name[:-4].strip()
        color = self.color()
        if not name or color is None or re.search(r'[\\/:*?"<>|]', name):
            return None
        prefix = BOOK_COLOR_PREFIXES[color]
        if not name.upper().startswith(prefix):  # typed with the prefix already
            name = prefix + name
        return os.path.join(self.folder, name + ".bin")

    def _choose_folder(self):
        folder = _choose_folder(self, "Set Book Folder", self.folder)
        if folder:
            self.folder = folder
            self._update()

    def _update(self):
        path = self.path()
        self.create_button.setEnabled(path is not None)
        self.folder_label.setText(f"Book folder: {self.folder}")
        if path is not None:
            self.path_label.setText(f"File name: {os.path.basename(path)}")
        elif self.color() is None:
            self.path_label.setText("Enter a name and choose a color.")
        else:
            self.path_label.setText("Enter a name (without / \\ : * ? \" < > |).")


class ImportPgnDialog(QDialog):
    """Chooses which games of a PGN file to import: all of them, or only the
    games the ticked players had White / Black / either color in."""

    def __init__(self, players: dict[str, list[int]], book_color: str | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(" ")
        self.resize(460, 520)

        heading = QLabel("Import PGN")
        heading_font = heading.font()
        heading_font.setBold(True)
        heading_font.setPointSizeF(heading_font.pointSizeF() * 1.4)
        heading.setFont(heading_font)

        caption = QLabel(
            "Tick players to import only their games.\n"
            "With no player ticked, all games are imported."
        )

        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Search player…")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.textChanged.connect(self._apply_filter)

        self.player_list = QListWidget()
        by_games = sorted(players.items(), key=lambda item: (-sum(item[1]), item[0]))
        for name, (as_white, as_black) in by_games:
            item = QListWidgetItem(f"{name}   ({as_white} White, {as_black} Black)")
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.player_list.addItem(item)
        self.player_list.itemChanged.connect(self._update_color_enabled)

        self.color_label = QLabel("Import the games they played as:")
        self.color_combo = QComboBox()
        self.color_combo.addItems(BOOK_COLORS.values())
        self.color_combo.setCurrentText(book_color or "Both")
        color_row = QHBoxLayout()
        color_row.addWidget(self.color_label)
        color_row.addWidget(self.color_combo)
        color_row.addStretch(1)

        buttons = QDialogButtonBox()
        import_button = buttons.addButton("Import", QDialogButtonBox.ButtonRole.AcceptRole)
        import_button.setDefault(True)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(caption)
        layout.addWidget(self.filter_edit)
        layout.addWidget(self.player_list, 1)
        layout.addLayout(color_row)
        layout.addWidget(buttons)
        self._update_color_enabled()

    def _apply_filter(self, text: str):
        needle = text.strip().lower()
        for row in range(self.player_list.count()):
            item = self.player_list.item(row)
            item.setHidden(needle not in item.data(Qt.ItemDataRole.UserRole).lower())

    def _update_color_enabled(self):
        enabled = bool(self.players())  # the color only matters with a player filter
        self.color_label.setEnabled(enabled)
        self.color_combo.setEnabled(enabled)

    def players(self) -> set[str]:
        """The ticked players; empty = import all games."""
        items = (self.player_list.item(row) for row in range(self.player_list.count()))
        return {item.data(Qt.ItemDataRole.UserRole) for item in items if item.checkState() == Qt.CheckState.Checked}

    def color(self) -> str:
        return self.color_combo.currentText()


class LineMoveDelegate(QStyledItemDelegate):
    """Left-aligns all moves at a common indent, chosen so that a long
    reference move (REFERENCE_SAN) would sit centered in the cell. Short
    moves like e4 then line up with long ones instead of each being
    centered on its own."""

    REFERENCE_SAN = "Naxd4"
    MARGIN = 4  # the least gap between a move and its cell's borders

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = opt.text
        opt.palette.setColor(QPalette.ColorRole.Highlight, LineTable.CURRENT_COLOR)
        _draw_item_background(painter, opt)
        if getattr(opt.widget, "hovered_cell", None) == (index.row(), index.column()):
            painter.fillRect(option.rect, _hover_row_color(opt.widget))  # as the book list's hover

        # the shared indent; a move too long for it (exd8=Q+, Qh8xh7#) moves
        # left just enough to fit, down to the 4 px margin
        indent = self.indent(opt.rect.width(), opt.fontMetrics)
        fit = opt.rect.width() - self.MARGIN - math.ceil(opt.fontMetrics.horizontalAdvance(text))
        indent = max(self.MARGIN, min(indent, fit))
        if index.data(LineTable.NEW_ROLE):
            opt.palette.setColor(QPalette.ColorRole.HighlightedText, LineTable.NEW_COLOR)  # the same red
        _draw_item_text(painter, opt, index, indent, text)
        if index.data(LineTable.TRANSPOSITION_ROLE):
            metrics = opt.fontMetrics
            size = metrics.height() * 0.75
            x = opt.rect.left() + indent + metrics.horizontalAdvance(text) + metrics.horizontalAdvance(" ")
            x = min(x, opt.rect.right() - size - 3)  # a long move in a narrow column: stay in the cell
            _draw_transposition_mark(painter, x, opt.rect.center().y() + 0.5, size)
        if index.data(LineTable.START_ROLE):  # at the right edge, clear of the transposition mark
            size = opt.fontMetrics.height() * 0.7
            selected = bool(opt.state & QStyle.StateFlag.State_Selected)
            color = opt.palette.color(QPalette.ColorRole.HighlightedText) if selected else ROUND_COLOR
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            _paint_icon(painter, "flag", QRectF(opt.rect.right() - size - 3, opt.rect.center().y() + 0.5 - size / 2,
                                                size, size), color)
            painter.restore()
        painter.save()
        painter.setPen(_separator_color(opt.widget, option))
        painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
        painter.drawLine(option.rect.topRight(), option.rect.bottomRight())
        painter.restore()

    @classmethod
    def indent(cls, cell_width: int, metrics) -> int:
        return max(cls.MARGIN, (cell_width - metrics.horizontalAdvance(cls.REFERENCE_SAN)) // 2)


class MoveNumberHeader(QHeaderView):
    """Row-number header of the score sheet: draws the same separator line
    under each move number as LineMoveDelegate draws under the moves."""

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Vertical, parent)

    def paintEvent(self, event):
        super().paintEvent(event)
        if _is_green(self):  # below the last number: the list's green, not the header's
            empty = self.viewport().rect()
            empty.setTop(self.length() - self.offset())
            if empty.height() > 0:
                painter = QPainter(self.viewport())
                painter.fillRect(empty, self.palette().color(QPalette.ColorRole.Base))
                painter.end()

    def paintSection(self, painter, rect, logical_index):
        if _is_green(self):  # flat, in the list's green
            painter.fillRect(rect, self.palette().color(QPalette.ColorRole.Base))
            painter.setPen(self.palette().color(QPalette.ColorRole.Text))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(self.model().headerData(
                logical_index, Qt.Orientation.Vertical, Qt.ItemDataRole.DisplayRole)))
        else:
            super().paintSection(painter, rect, logical_index)
        painter.save()
        painter.setPen(_separator_color(self))
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        # Divider to White's moves, drawn over the style's own section border
        # (a second line in the first cell would sit next to it and look 2 px)
        painter.drawLine(rect.topRight(), rect.bottomRight())
        painter.restore()


class LineTable(QTableWidget):
    """The current line as a two-column score sheet (White | Black, move
    numbers as row headers). The move leading to the current position is
    selected, moves that are not in the book are neon red; clicking a
    move emits the ply to jump to. A move whose position is a transposition (reached by more
    than one move order of the book) gets the transposition mark, the move
    the training starts after a green flag."""

    plyClicked = pyqtSignal(int)
    CURRENT_COLOR = QColor("#1f5f8f")  # behind the current move: dark enough to read NEW_COLOR on it
    NEW_COLOR = QColor("#ff5f74")  # a move that is not in the book, as in the Android app
    TRANSPOSITION_ROLE = Qt.ItemDataRole.UserRole + 1
    START_ROLE = Qt.ItemDataRole.UserRole + 2
    NEW_ROLE = Qt.ItemDataRole.UserRole + 3

    def __init__(self):
        super().__init__(0, 2)
        self.setVerticalHeader(MoveNumberHeader(self))
        self.horizontalHeader().hide()
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.verticalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        self.horizontalHeader().setHighlightSections(False)  # no bold "Black" on selection
        self.verticalHeader().setHighlightSections(False)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWordWrap(False)
        self.setItemDelegate(LineMoveDelegate(self))
        self.cellClicked.connect(self._on_cell_clicked)
        self.hovered_cell: tuple[int, int] | None = None  # painted by LineMoveDelegate
        self.setMouseTracking(True)
        # Grid drawn by LineMoveDelegate instead, in _separator_color() --
        # QTableView's own grid color can only be changed via a stylesheet,
        # which also restyles (and shrinks) the row-number header.
        self.setShowGrid(False)

    def set_line(self, sans: list[str], current_ply: int, transposition_plies: set[int] = frozenset(),
                 start_ply: int | None = None, new_plies: set[int] = frozenset()):
        """transposition_plies: the plies (1 = after the first move) whose
        position is a transposition; start_ply: where the training started;
        new_plies: the moves that are not in the book."""
        self.blockSignals(True)
        self.hovered_cell = None  # rows are rebuilt; the next mouse move re-detects it
        self.clearSelection()
        self.setRowCount((len(sans) + 1) // 2)
        self.clearContents()
        for i, san in enumerate(sans):
            item = QTableWidgetItem(san)  # alignment: see LineMoveDelegate
            if i + 1 in new_plies:
                item.setForeground(QBrush(self.NEW_COLOR))
                item.setData(self.NEW_ROLE, True)
                item.setToolTip("Not in the book: right-click to save the line up to here")
            if i + 1 in transposition_plies:
                item.setData(self.TRANSPOSITION_ROLE, True)
                item.setToolTip("\n".join(filter(None, (
                    item.toolTip(), "Transposition: right-click to see every move order"))))
            if i + 1 == start_ply:
                item.setData(self.START_ROLE, True)
                item.setToolTip("\n".join(filter(None, (item.toolTip(), "The training starts after this move"))))
            self.setItem(i // 2, i % 2, item)
        self.setVerticalHeaderLabels([str(n) for n in range(1, self.rowCount() + 1)])
        if current_ply > 0:
            row, col = divmod(current_ply - 1, 2)
            self.setCurrentCell(row, col)
            self.scrollToItem(self.item(row, col))
        else:
            self.scrollToTop()
        self.blockSignals(False)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self.verticalHeader().setMinimumSectionSize(1)
            self.verticalHeader().setDefaultSectionSize(_move_row_height(self.fontMetrics()))

    def _set_hovered_cell(self, cell: tuple[int, int] | None):
        if cell != self.hovered_cell:
            self.hovered_cell = cell
            self.viewport().update()

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        index = self.indexAt(event.position().toPoint())
        on_move = index.isValid() and self.item(index.row(), index.column()) is not None
        self._set_hovered_cell((index.row(), index.column()) if on_move else None)

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.Leave:
            self._set_hovered_cell(None)
        return super().viewportEvent(event)

    def _on_cell_clicked(self, row: int, col: int):
        if self.item(row, col) is not None:  # empty Black cell after White's last move
            self.plyClicked.emit(row * 2 + col + 1)


# --------------------------------------------------------------------------
# Main window
# --------------------------------------------------------------------------

# Lichess' opening names by position (CC0), next to otb.py in data/
OPENINGS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "openings.tsv")


def _load_opening_names() -> OpeningNames | None:
    try:
        return OpeningNames.read(OPENINGS_PATH)
    except (OSError, ValueError):  # a build without the table: no names
        return None


class StatusText(QWidget):
    """The status bar's opening name: one line in the font of the status
    fields (font_of gives it, taken when painting, so it always matches
    them), right-aligned; ends in "..." when it does not fit, so its
    beginning stays readable; the tooltip shows all of it."""

    def __init__(self, font_of, parent=None):
        super().__init__(parent)
        self._font_of = font_of
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def set_full_text(self, text: str):
        self._full = text
        self.setToolTip(text)
        self.update()

    def full_text(self) -> str:
        return self._full

    def shown_text(self) -> str:
        """The text as painted: shortened at its end to the room there is."""
        metrics = QFontMetricsF(self._font_of())
        return metrics.elidedText(self._full, Qt.TextElideMode.ElideRight, max(0, self.contentsRect().width() - 1))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setFont(self._font_of())
        painter.setPen(BUTTON_SYMBOL_COLOR if _is_green(self) else self.palette().color(QPalette.ColorRole.WindowText))
        painter.drawText(QRectF(self.contentsRect()), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                         self.shown_text())


def _capitals(font: QFont, height: float) -> tuple[float, float]:
    """Top and height of the capitals of a text in the middle of a field
    this high (measured on a V)."""
    metrics = QFontMetricsF(font)
    baseline = (height - metrics.height()) / 2 + metrics.ascent()
    outline = QPainterPath()
    outline.addText(0, 0, font, "V")
    capital = outline.boundingRect()  # its top is negative: above the baseline
    return baseline + capital.top(), capital.height()


MODE_SYMBOL_HEIGHT = 1.15  # View's eye, of the name's capital: at the same height it looks smaller


def _mode_symbol_box(font: QFont, x: float, height: float) -> QRectF:
    """The square of a mode's symbol before its name, sized by View's eye
    (from 4 to 19 in its 24 x 24 box, and a little wider than the box) and
    in the middle of the name's capital. The other symbols keep their
    proportion to the eye."""
    top, high = _capitals(font, height)
    size = high * MODE_SYMBOL_HEIGHT * 24 / 15
    return QRectF(x, top + high / 2 - size * 11.5 / 24, size, size)


class StatusField(QAbstractButton):
    """A field of the status bar, as in the Android app's status line: a
    rounded area with a faint background (stronger under the mouse) that
    shows it can be clicked, holding a symbol and a text."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.icon_name: str | None = None
        self.color: QColor | None = None  # text and symbol; None: the window's text color
        self.tint: QColor | None = None  # background; None: the window's text color
        self.bold = False
        self._hover = False

    def set_content(self, text: str, icon_name: str | None = None, color: QColor | None = None,
                    tint: QColor | None = None, bold: bool = False):
        self.setText(text)
        self.icon_name, self.color, self.tint, self.bold = icon_name, color, tint, bold
        self.updateGeometry()
        self.update()

    def _font(self) -> QFont:
        font = QFont(self.font())
        font.setPointSizeF(font.pointSizeF() * 1.15)
        font.setBold(self.bold)
        return font

    def sizeHint(self):
        metrics = QFontMetricsF(self._font())
        icon = _mode_symbol_box(self._font(), 0, 0).width()
        pad = metrics.height() * 0.7
        width = pad * 2 + metrics.horizontalAdvance(self.text())
        if self.icon_name:
            width += icon + metrics.height() * 0.4
        return QSize(math.ceil(width), math.ceil(metrics.height() * 2.0))

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        green = _is_green(self)
        text_color = BUTTON_SYMBOL_COLOR if green else self.palette().color(QPalette.ColorRole.WindowText)
        color = self.color or text_color
        if green:
            tint = QColor(ANTHRACITE_HOVER if self._hover else ANTHRACITE)
        else:
            tint = QColor(self.tint or text_color)
            tint.setAlphaF(0.22 if self._hover else 0.12)
        rect = QRectF(self.rect()).adjusted(1.5, 2.5, -1.5, -2.5)
        painter.setPen(QPen(FRAME_COLOR, 1.0) if green else Qt.PenStyle.NoPen)
        painter.setBrush(tint)
        painter.drawRoundedRect(rect, 6, 6)
        font = self._font()
        metrics = QFontMetricsF(font)
        x = rect.left() + metrics.height() * 0.7
        if self.icon_name:
            square = _mode_symbol_box(font, x, self.height())
            _paint_icon(painter, self.icon_name, square, color)
            x += square.width() + metrics.height() * 0.4
        painter.setFont(font)
        painter.setPen(color)
        width = metrics.horizontalAdvance(self.text())
        painter.drawText(QRectF(x, rect.top(), width + 1, rect.height()), Qt.AlignmentFlag.AlignVCenter, self.text())



GLOW_SCALE = 1.5  # a glowing icon's size: the symbol plus room for the glow (see _glowing_icon)
LIME = QColor("#d1fe17")  # Gambit Gear's lime: what is switched on, as in the Android app


def _framed(sharp: QPixmap, margin: int, ratio: int, glow: bool) -> QPixmap:
    """sharp (in device pixels) with `margin` device pixels of room around
    it; glow: with a soft lime glow in that room (two blurred copies under
    the sharp one), as the Android app shows what is switched on."""
    image = QImage(sharp.width() + 2 * margin, sharp.height() + 2 * margin,
                   QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    if glow:
        area = QRectF(0, 0, image.width(), image.height())
        for radius, opacity in ((6, 0.6), (2, 0.9)):
            scene = QGraphicsScene()
            item = scene.addPixmap(sharp)
            blur = QGraphicsBlurEffect()
            blur.setBlurRadius(radius * ratio * 2)
            item.setGraphicsEffect(blur)
            item.setOffset(margin, margin)
            painter.setOpacity(opacity)
            scene.render(painter, area, area)
        painter.setOpacity(1.0)
    painter.drawPixmap(margin, margin, sharp)
    painter.end()
    pixmap = QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def _glowing_icon(make_icon, size: int, room: int | None = None) -> QIcon:
    """A symbol switched on: lime, glowing. make_icon(size, color) -> QIcon.
    The glow needs `room` on every side; if not given, the icon is
    GLOW_SCALE times `size`."""
    ratio = 2
    # made at device size, all drawing below is in device pixels
    sharp = make_icon(size * ratio, LIME).pixmap(QSize(size * ratio, size * ratio), 1.0)
    sharp.setDevicePixelRatio(1)
    if sharp.width() != size * ratio:
        sharp = sharp.scaled(size * ratio, size * ratio, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    return QIcon(_framed(sharp, (size // 4 if room is None else room) * ratio, ratio, glow=True))


ROUND_COLOR = QColor("#22ad38")  # the training round's bar and flag: the green of a right move


class RoundProgress(QWidget):
    """The training round: "3/17", lines trained of all lines from where the
    training started, and a thin bar below it."""

    BAR = 4

    def __init__(self, font: QFont, parent=None):
        super().__init__(parent)
        self.setFont(font)
        self.setFixedHeight(self.fontMetrics().height() + 6 + self.BAR)
        self.setToolTip("Lines trained in this round / all lines from here")
        self.trained = self.lines = 0

    def show_round(self, trained: int, lines: int):
        self.trained, self.lines = trained, lines
        self.update()

    def text(self) -> str:
        return f"{self.trained}/{self.lines}" if self.lines else ""

    def paintEvent(self, event):
        if not self.lines:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.drawText(QRectF(0, 0, self.width(), self.fontMetrics().height()),
                         Qt.AlignmentFlag.AlignCenter, self.text())
        width = min(self.width() - 24, 200)
        bar = QRectF((self.width() - width) / 2, self.height() - self.BAR, width, self.BAR)
        painter.setPen(Qt.PenStyle.NoPen)
        rest = QColor(self.palette().color(QPalette.ColorRole.WindowText))
        rest.setAlpha(60)
        for color, part in ((rest, 1.0), (ROUND_COLOR, self.trained / self.lines)):
            if part:
                painter.setBrush(color)
                painter.drawRoundedRect(QRectF(bar.left(), bar.top(), max(bar.width() * part, self.BAR), self.BAR),
                                        self.BAR / 2, self.BAR / 2)
        painter.end()


HINT_GLYPH_STEP = 0.55  # the Hint button's three question marks, this far apart (of their height)


def hint_icon_size(size: int) -> QSize:
    """The Hint button's icon: three question marks plus room for the glow,
    the same whether it glows or not, so the button keeps its size."""
    width = round(size * (1 + 2 * HINT_GLYPH_STEP))
    return QSize(width + 2 * (size // 4), size + 2 * (size // 4))


def _hint_icon(size: int, lit: bool) -> QIcon:
    """Three question marks side by side; lit: lime and glowing."""
    ratio = 2
    width = round(size * (1 + 2 * HINT_GLYPH_STEP))
    sharp = QPixmap(width * ratio, size * ratio)
    sharp.fill(Qt.GlobalColor.transparent)
    painter = QPainter(sharp)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(ratio, ratio)
    for i in range(3):
        _paint_icon(painter, "hint", QRectF(i * HINT_GLYPH_STEP * size, 0, size, size),
                    LIME if lit else NAV_BUTTON_ICON_COLOR)
    painter.end()
    return QIcon(_framed(sharp, size // 4 * ratio, ratio, glow=lit))


class LinkLabel(QLabel):
    """A link in lime, underlined, that glows on hover, as the app shows what is lit.
    Always on black (the About box), where lime reads well."""

    def __init__(self, text: str, url: str, parent=None):
        super().__init__(text, parent)
        self.url = url
        self.setToolTip(url)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setStyleSheet(f"color: {LIME.name()};")
        font = self.font()
        font.setUnderline(True)
        self.setFont(font)

    def _glow(self, on: bool):
        if on:
            glow = QGraphicsDropShadowEffect(self)
            glow.setOffset(0, 0)
            glow.setBlurRadius(16)
            glow.setColor(LIME)
            self.setGraphicsEffect(glow)
        else:
            self.setGraphicsEffect(None)

    def enterEvent(self, event):
        self._glow(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._glow(False)
        super().leaveEvent(event)

    def focusInEvent(self, event):
        self._glow(True)
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self._glow(False)
        super().focusOutEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            QDesktopServices.openUrl(QUrl(self.url))
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            QDesktopServices.openUrl(QUrl(self.url))
        else:
            super().keyPressEvent(event)


class IconField(StatusField):
    """A status bar field holding only a symbol (the engine), a little
    higher than the capitals of the other fields, about as the book symbol. make_icon(size, color) -> QIcon."""

    HEIGHT = 1.3  # of the capitals' height
    ART = 96 / 128  # the engine's height in its square picture, in the middle of it

    def __init__(self, make_icon, parent=None):
        super().__init__(parent)
        self.make_icon = make_icon

    def _symbol_box(self) -> QRectF:
        """The square of the symbol's picture."""
        font = self._font()
        font.setBold(True)  # as the mode's name
        top, high = _capitals(font, self.height())
        size = high * self.HEIGHT / self.ART
        return QRectF((self.width() - size) / 2, top + (high - size) / 2, size, size)

    def sizeHint(self):
        pad = QFontMetricsF(self._font()).height() * 0.7
        return QSize(math.ceil(self._symbol_box().width() + 2 * pad), super().sizeHint().height())

    def _icon(self, size: int) -> QIcon:
        color = QColor(BUTTON_SYMBOL_COLOR if _is_green(self) else self.palette().color(QPalette.ColorRole.WindowText))
        if not self.isEnabled():
            color.setAlphaF(0.35)
        return self.make_icon(size, color)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        green = _is_green(self)
        if green:
            tint = QColor(ANTHRACITE_HOVER if self._hover and self.isEnabled() else ANTHRACITE)
        else:
            tint = QColor(self.palette().color(QPalette.ColorRole.WindowText))
            tint.setAlphaF(0.22 if self._hover and self.isEnabled() else 0.12)
        rect = QRectF(self.rect()).adjusted(1.5, 2.5, -1.5, -2.5)
        painter.setPen(QPen(FRAME_COLOR, 1.0) if green else Qt.PenStyle.NoPen)
        painter.setBrush(tint)
        painter.drawRoundedRect(rect, 6, 6)
        box = self._symbol_box()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self._paint_symbol(painter, box)

    def _paint_symbol(self, painter: QPainter, box: QRectF):
        size = math.ceil(box.width() * self.devicePixelRatioF())  # in the screen's pixels, to be sharp
        pixmap = self._icon(size).pixmap(QSize(size, size), 1.0)
        painter.drawPixmap(box, pixmap, QRectF(pixmap.rect()))


def _choice_setting(key: str, values: tuple[int, ...], default: int) -> int:
    """A number kept in the settings; the default if it is none of the values."""
    value = _settings().value(key, default, type=int)
    return value if value in values else default


class SliderRow(QWidget):
    """A setting in a menu: its name and value, below them a slider that
    stops at each of the values, which stand under it. A click anywhere from
    the slider's top to the numbers' bottom chooses the nearest. The menu stays open, so the user sees what was chosen."""

    HANDLE = 16  # the knob's diameter

    def __init__(self, title: str, unit: str, values: tuple[int, ...], current: int, changed):
        super().__init__()
        self._unit, self._values = unit, values
        self._value_label = QLabel()
        font = self._value_label.font()
        font.setBold(True)
        self._value_label.setFont(font)
        head = QHBoxLayout()
        head.addWidget(QLabel(title))
        head.addStretch()
        head.addWidget(self._value_label)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, len(values) - 1)
        self.slider.setPageStep(1)
        self.slider.setFixedHeight(self.HANDLE + 4)
        # lime, as in the Android app
        self.slider.setStyleSheet(
            f"QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {ANTHRACITE_HOVER.name()}; }}"
            f"QSlider::sub-page:horizontal {{ border-radius: 2px; background: {LIME.name()}; }}"
            f"QSlider::handle:horizontal {{ width: {self.HANDLE}px; height: {self.HANDLE}px; margin: -6px 0;"
            f" border-radius: {self.HANDLE // 2}px; background: {LIME.name()}; }}")
        self.slider.setValue(values.index(current))
        self.slider.valueChanged.connect(self._show_value)
        self.slider.valueChanged.connect(lambda index: changed(values[index]))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(4)
        layout.addLayout(head)
        self.numbers = _TickLabels(self.HANDLE, [str(value) for value in values])
        layout.addWidget(_SliderArea(self.slider, self.numbers, self.HANDLE))
        self.setMinimumWidth(260)
        self._show_value(self.slider.value())

    # a click beside the slider must not reach the menu, which would close
    def mousePressEvent(self, event):
        event.accept()

    def mouseReleaseEvent(self, event):
        event.accept()

    def _show_value(self, index: int):
        self.numbers.set_current(index)
        self._value_label.setText(f"{self._values[index]}{self._unit}")


class _SliderArea(QWidget):
    """The slider and the numbers under it, as one field for the mouse: the
    knob goes to the nearest stop where it is pressed, and follows it."""

    def __init__(self, slider: QSlider, numbers: QWidget, handle: int):
        super().__init__()
        self._slider, self._handle = slider, handle
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        for widget in (slider, numbers):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            layout.addWidget(widget)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _choose(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            last = self._slider.maximum()
            index = round((event.position().x() - self._handle / 2) * last / (self.width() - self._handle))
            self._slider.setValue(max(0, min(index, last)))
        event.accept()  # else the menu would take it, and close

    mousePressEvent = mouseMoveEvent = mouseDoubleClickEvent = _choose

    def mouseReleaseEvent(self, event):
        event.accept()

    def wheelEvent(self, event):
        up = event.angleDelta().y()
        if up:
            self._slider.setValue(self._slider.value() + (1 if up > 0 else -1))
        event.accept()


class _TickLabels(QWidget):
    """The values under a slider, each where its knob (handle wide) stops;
    the chosen one in lime."""

    def __init__(self, handle: int, texts: list[str]):
        super().__init__()
        self._handle, self._texts = handle, texts
        self._current = -1
        self.setFixedHeight(self.fontMetrics().height() + 4)

    def set_current(self, index: int):
        self._current = index
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        step = (self.width() - self._handle) / (len(self._texts) - 1)
        for i, text in enumerate(self._texts):
            box = QRectF(self._handle / 2 + i * step - 20, 0, 40, self.height())
            # the first and the last one stay inside
            box.moveLeft(max(-20 + self.fontMetrics().horizontalAdvance(text) / 2, min(
                box.left(), self.width() - 20 - self.fontMetrics().horizontalAdvance(text) / 2)))
            painter.setPen(LIME if i == self._current else self.palette().color(QPalette.ColorRole.WindowText))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)


class EngineButton(IconField):
    """The engine in the status bar: a click switches it on or off. Off, the
    symbol is an outline; on, it is filled, lime and glows, as in the Android app; the evaluation
    is a field of its own next to it (EvaluationField).

    unavailableClicked is emitted instead of switching while no engine is
    there. Not done via setEnabled(False): a disabled widget gets no
    clicks, so it could not explain why the engine can't be switched on."""

    unavailableClicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(lambda size, color: _make_engine_icon(size, color), parent)
        self.setCheckable(True)
        self.unavailable = False
        self.toggled.connect(self.update)

    def set_unavailable(self, unavailable: bool):
        self.unavailable = unavailable
        self.setCursor(Qt.CursorShape.ArrowCursor if unavailable else Qt.CursorShape.PointingHandCursor)
        self.update()

    def _paint_symbol(self, painter: QPainter, box: QRectF):
        if not self.isChecked():
            super()._paint_symbol(painter, box)
            return
        size = math.ceil(box.width())
        room = size  # enough for the glow to fade out before the picture ends
        icon = _glowing_icon(lambda s, color: _make_engine_icon(s, color, filled=True), size, room)
        pixmap = icon.pixmap(QSize(size + 2 * room, size + 2 * room), self.devicePixelRatioF())
        spread = box.width() * room / size
        painter.drawPixmap(box.adjusted(-spread, -spread, spread, spread), pixmap, QRectF(pixmap.rect()))

    def mousePressEvent(self, event):
        if self.unavailable:
            event.accept()  # swallow; the release reports it
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self.unavailable:
            if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
                self.unavailableClicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class ModeRow(QWidget):
    """A row of the mode menu: symbol and name as the mode field shows
    them, then the mode's key and what the mode does, white and not bold,
    starting at the same place in every row.
    The menu itself handles mouse and keys."""

    def __init__(self, mode: str, field: StatusField, current: bool, menu: QMenu):
        super().__init__(menu)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        label, self.icon_name, description, _dark, _light = MODES[mode]
        self.color = _mode_color(mode, field)
        self.label, self.rest = label, f"({MODE_KEYS[mode]}) {description}"
        self.current = current
        self.action: QAction | None = None  # its entry in the menu
        font = QFont(field.font())
        font.setPointSizeF(font.pointSizeF() * 1.15)  # as StatusField._font
        self.rest_font = QFont(font)
        self.rest_font.setBold(False)  # said explicitly, or the painter takes the row's bold
        font.setBold(True)
        self.setFont(font)

    def _layout(self) -> tuple[float, float, float]:
        """x of the name and of the rest; the width."""
        metrics = QFontMetricsF(self.font())
        height = metrics.height()
        left = height * (0.7 + 0.4) + _mode_symbol_box(self.font(), 0, 0).width()
        # the widest name sets where the rest starts
        end = left + max(metrics.horizontalAdvance(name) for name, *_ in MODES.values())
        rest_metrics = QFontMetricsF(self.rest_font)
        rest = end + rest_metrics.horizontalAdvance(" ") * 1.5
        return left, rest, rest + rest_metrics.horizontalAdvance(self.rest) + height * 0.7

    def sizeHint(self):
        return QSize(math.ceil(self._layout()[2]) + 3, math.ceil(QFontMetricsF(self.font()).height() * 2.0))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        hovered = self.action is not None and self.parent().activeAction() is self.action
        green = _is_green(self)
        if hovered or self.current:  # the current mode in a field, as in the status bar
            if green:
                tint = QColor(ANTHRACITE_HOVER if hovered else ANTHRACITE)
            else:
                tint = QColor(self.color)
                tint.setAlphaF(0.22 if hovered else 0.12)
            painter.setPen(QPen(FRAME_COLOR, 1.0) if green and self.current else Qt.PenStyle.NoPen)
            painter.setBrush(tint)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1.5, 2.5, -1.5, -2.5), 6, 6)
        name, rest, _width = self._layout()
        height = QFontMetricsF(self.font()).height()
        _paint_icon(painter, self.icon_name, _mode_symbol_box(self.font(), height * 0.7, self.height()),
                    self.color)
        rest_color = BUTTON_SYMBOL_COLOR if green else self.palette().color(QPalette.ColorRole.WindowText)
        for x, text, font, color in ((name, self.label, self.font(), self.color),
                                     (rest, self.rest, self.rest_font, rest_color)):
            painter.setFont(font)
            painter.setPen(color)
            painter.drawText(QRectF(x, 0, self.width(), self.height()),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


class EvaluationField(StatusField):
    """The engine's evaluation in the status bar, there while the engine
    runs; a click plays its best move."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.bold = True
        self._room_for = ""  # the text the field has room for
        self.hide()

    def set_evaluation(self, text: str, keep_room: bool = False):
        """keep_room: another value follows at once (a new position), so the
        field stays as it is meanwhile, empty, instead of flickering."""
        self.setText(text)
        if text or not keep_room:
            self._room_for = text
        self.setVisible(bool(self._room_for))
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        size = super().sizeHint()
        metrics = QFontMetricsF(self._font())
        spare = metrics.horizontalAdvance(self._room_for) - metrics.horizontalAdvance(self.text())
        return QSize(size.width() + math.ceil(max(0.0, spare)), size.height())


class BookField(StatusField):
    """The open book, as in the Android app: a book, white or black for its
    side, and next to it the sync state (signed in to Google Drive): a cloud
    (SYNC_MARKS) or a spinner, as high as the whole book.
    Always the same size."""

    SPIN_MS = 40  # the syncing spinner's step
    # in heights of a capital: in their 24 x 24 boxes a cloud is 16 high,
    # the book 15.4 with its curves; from the top of the fold (6.2) to the
    # pages' lower outer corners (18.6) the book is as high as a capital
    BOOK, MARK, GAP = 24 / 12.4, 15.4 / 12.4 * 24 / 16, 0.45

    def __init__(self, parent=None):
        super().__init__(parent)
        self.side = "White"
        self.sync: str | None = None
        self._spin = QTimer(self)
        self._spin.timeout.connect(self.update)

    def set_side(self, side: str):
        self.side = side
        self.update()

    def set_sync(self, state: str | None):
        """A key of SYNC_MARKS, "syncing" (spinner) or None: the book alone,
        in the middle."""
        self.sync = state
        if state == "syncing":
            self._spin.start(self.SPIN_MS)
        else:
            self._spin.stop()
        self.update()

    def sizeHint(self):
        metrics = QFontMetricsF(self._font())
        width = 2 * 0.7 * metrics.height() + (self.BOOK + self.GAP + self.MARK) * self._text_box().height()
        return QSize(math.ceil(width), super().sizeHint().height())

    def _text_box(self) -> QRectF:
        """Where the capitals of the other fields' (bold) text are, from top to bottom."""
        font = self._font()
        font.setBold(True)
        top, high = _capitals(font, self.height())
        return QRectF(0, top, self.width(), high)

    def paintEvent(self, event):
        super().paintEvent(event)  # the field itself; it has no text
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        text = self._text_box()
        unit, middle = text.height(), text.center()
        size = self.BOOK * unit
        both = size + (self.GAP + self.MARK) * unit if self.sync else size
        left = middle.x() - both / 2
        # outlined in grey, so the black book shows on a dark background
        painter.save()
        painter.translate(left, text.bottom() - size * 18.6 / 24)
        painter.scale(size / 24, size / 24)
        path = _icon_path("book")
        painter.strokePath(path, QPen(QColor("#9e9e9e"), 1.6))
        painter.fillPath(path, QColor("#ffffff") if self.side == "White" else QColor("#000000"))
        painter.restore()
        if self.sync:
            mark = self.MARK * unit
            self._paint_mark(painter, QRectF(left + both - mark, middle.y() - mark / 2, mark, mark))

    def _paint_mark(self, painter: QPainter, box: QRectF):
        if self.sync != "syncing":
            name, color = SYNC_MARKS[self.sync]
            _paint_icon(painter, name, box, color)
            return
        color = BUTTON_SYMBOL_COLOR if _is_green(self) else self.palette().color(QPalette.ColorRole.WindowText)
        painter.setPen(QPen(color, box.width() * 0.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        room = box.width() * ((1 - 16 / 24) / 2 + 0.05)  # as high as a cloud
        turn = time.monotonic() % 1.0  # one turn a second
        painter.drawArc(box.adjusted(room, room, -room, -room), round(-turn * 360 * 16), 270 * 16)


class NoteEdit(QPlainTextEdit):
    """The note on the board's position, a few lines of plain text below the
    lists, the same in every mode.

    It has the keyboard only while the user writes: from a click into it
    until a click anywhere else (or Esc). Otherwise the letters are the
    window's shortcuts (V, B, T, S, F, E, H)."""

    LINES = 3  # taller notes scroll

    def __init__(self, font: QFont, parent=None):
        super().__init__(parent)
        self.setFont(font)  # the move lists' font
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # never by itself, e.g. as the window opens
        self.setTabChangesFocus(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        metrics = self.fontMetrics()
        margins = self.contentsMargins()
        height = (metrics.lineSpacing() * self.LINES + 2 * self.document().documentMargin()
                  + margins.top() + margins.bottom())
        self.setFixedHeight(round(height))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.clearFocus()  # back to the board and its keys
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event):
        QApplication.instance().installEventFilter(self)
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        super().focusOutEvent(event)

    def eventFilter(self, obj, event):
        # while it has the focus: a click elsewhere in the window (most of it
        # takes no focus itself) ends the writing
        if (event.type() == QEvent.Type.MouseButtonPress and isinstance(obj, QWidget)
                and obj is not self and not self.isAncestorOf(obj) and obj.window() is self.window()):
            self.clearFocus()
        return super().eventFilter(obj, event)


class MainWindow(QMainWindow):
    def __init__(self, book_path: str | None):
        super().__init__()
        self._apply_theme()

        self.book: Book  # set by _load_book; all book logic lives in otb_core
        # Two books, as in the Android app: one for White, one for Black
        # (settings white_book / black_book); book_side is the open one.
        self._autoplay_timer = QTimer(self)  # "Autoplay from here" in the line's context menu
        speed = _settings().value("play_speed", DEFAULT_PLAY_SPEED, type=str)
        self.play_speed = speed if speed in PLAY_SPEEDS_MS else DEFAULT_PLAY_SPEED
        self._autoplay_timer.setInterval(PLAY_SPEEDS_MS[self.play_speed])
        self._autoplay_timer.timeout.connect(self._autoplay_step)
        self.book_side = "White"
        if book_path:
            # given on the command line: opened for the side of its color
            # marker, without changing the stored books
            self._load_book(book_path)
            self.book_side = "Black" if self.book.color == "Black" else "White"
        else:
            self._open_stored_book()
        self.setWindowTitle("Opening Tree Builder")

        self.game_moves: list[chess.Move] = []
        self.ply = 0
        self.board = chess.Board()

        self._logged_status = ""  # the last position in the log
        self.mode = "VIEW"
        # train mode (see _start_training)
        self.training: TrainingSession | None = None
        self._train_run = 0  # timers of an older training run are dropped
        self._train_start = 0  # ply where the training started
        self._your_turn = False
        self._train_busy = False  # a move is being shown; the board takes none meanwhile
        self._hint_moves: list[chess.Move] = []

        self.engine_worker: EngineWorker | None = None
        self.engine_active = False
        self.engine_lines = _choice_setting("engine_lines", ENGINE_LINES, DEFAULT_ENGINE_LINES)
        self.engine_seconds = _choice_setting("engine_seconds", ENGINE_SECONDS, DEFAULT_ENGINE_SECONDS)

        self.board_widget = BoardWidget(lambda: self.board, lambda: self.mode, self.play_move)

        self.move_list = HoverListWidget()
        list_font = _move_list_font(self.move_list.font())
        self.move_list.setFont(list_font)
        self.move_list.itemClicked.connect(self._on_item_clicked)
        self.move_list.hoverChanged.connect(self._on_item_hover_changed)
        self.move_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.move_list.customContextMenuRequested.connect(self._on_context_menu)

        self._undo_note: UndoNote | None = None  # after Save line to book
        self.line_table = LineTable()
        self.line_table.setFont(list_font)  # same size as the book move list
        # book moves keep the same gap from their cell's left border as the
        # score sheet's moves do inside their cells
        self.move_list.text_indent_fn = lambda: LineMoveDelegate.indent(
            self.line_table.columnWidth(0), self.line_table.fontMetrics()
        )
        self.line_table.plyClicked.connect(self.goto_ply)
        self.line_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.line_table.customContextMenuRequested.connect(self._on_line_context_menu)

        self.btn_start = FlatButton()
        self.btn_start.setIcon(_make_nav_icon("first_page"))
        self.btn_start.setIconSize(QSize(NAV_ICON_SIZE, NAV_ICON_SIZE))
        self.btn_start.setToolTip("Go to start (Home)")

        self.btn_back = FlatButton()
        self.btn_back.setIcon(_make_nav_icon("chevron_left"))
        self.btn_back.setIconSize(QSize(NAV_ICON_SIZE, NAV_ICON_SIZE))
        self.btn_back.setToolTip("Step back (←)")

        self.btn_forward = FlatButton()
        self.btn_forward.setIcon(_make_nav_icon("chevron_right"))
        self.btn_forward.setIconSize(QSize(NAV_ICON_SIZE, NAV_ICON_SIZE))
        self.btn_forward.setToolTip("Step forward (→)")

        self.btn_end = FlatButton()
        self.btn_end.setIcon(_make_nav_icon("last_page"))
        self.btn_end.setIconSize(QSize(NAV_ICON_SIZE, NAV_ICON_SIZE))
        self.btn_end.setToolTip("Go to end (End)")

        for btn in (self.btn_start, self.btn_back, self.btn_forward, self.btn_end):
            btn.setStyleSheet(NAV_BUTTON_STYLE)
            # no keyboard focus: avoids the dotted focus frame some styles
            # (Windows) draw; the keys work through window-wide shortcuts
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        # the engine: a symbol in the status bar (see below)
        self.engine_toggle = EngineButton()
        self.eval_field = EvaluationField()
        self.eval_field.setToolTip("Evaluation from White's point of view (search depth)\n"
                                   "Click: play the engine's best move")
        self.eval_field.clicked.connect(self._play_engine_move)
        self._engine_move: chess.Move | None = None  # its best move in the position on the board

        self.btn_start.clicked.connect(self.goto_start)
        self.btn_back.clicked.connect(self.step_back)
        self.btn_forward.clicked.connect(self.step_forward)
        self.btn_end.clicked.connect(self.goto_end)
        self.engine_toggle.toggled.connect(self._on_engine_toggle_changed)
        self.engine_toggle.unavailableClicked.connect(self._explain_no_engine)

        # Train mode: the book moves would give the answers away; in their
        # place what the training says ("Your move", "Line complete") with
        # the Hint button (H) right below it
        self.train_label = QLabel()
        self.train_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.train_label.setWordWrap(True)
        train_font = QFont(list_font)
        train_font.setBold(True)
        self.train_label.setFont(train_font)
        self.train_label.setMinimumHeight(2 * self.train_label.fontMetrics().lineSpacing())  # two lines don't move the button
        self.btn_hint = FlatButton()
        self.btn_hint.setStyleSheet(NAV_BUTTON_STYLE)
        self.btn_hint.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_hint.setIconSize(hint_icon_size(NAV_ICON_SIZE))
        self.btn_hint.setToolTip("Hint: show your book moves (H)")
        self.btn_hint.clicked.connect(self._toggle_hint)
        self._show_hint_lit(False)
        self.btn_new_round = FlatButton("New Round")
        self.btn_new_round.setStyleSheet(NAV_BUTTON_STYLE)
        self.btn_new_round.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_new_round.setToolTip("Train every line from here again")
        self.btn_new_round.clicked.connect(self._new_round)
        self.btn_new_round.hide()
        self.round_progress = RoundProgress(train_font)
        train_panel = QVBoxLayout()
        train_panel.addStretch()
        train_panel.addWidget(self.round_progress)
        train_panel.addSpacing(8)
        train_panel.addWidget(self.train_label)
        train_panel.addSpacing(8)
        train_panel.addWidget(self.btn_hint)
        train_panel.addWidget(self.btn_new_round)
        train_panel.addStretch()
        train_widget = QWidget()
        train_widget.setLayout(train_panel)
        self.right_stack = QStackedWidget()
        self.right_stack.addWidget(SeparatorFrame(self.move_list))
        self.right_stack.addWidget(train_widget)

        # The score sheet and the book list side by side, equally high; below
        # both the note box, then the four navigation buttons in one row:
        # |<  <  >  >|. A fixed block: four equal columns, each list spanning
        # two of them, so the gap between the lists lines up with the gap
        # between < and >. Only
        # the lists' height follows the window; the board takes the rest.
        spacing = 6
        lists = QGridLayout()
        lists.setContentsMargins(0, 0, 0, 0)
        lists.setHorizontalSpacing(spacing)
        lists.setVerticalSpacing(spacing)
        lists.addWidget(SeparatorFrame(self.line_table), 0, 0, 1, 2)
        lists.addWidget(self.right_stack, 0, 2, 1, 2)
        # the note on the position, between the lists and the buttons (see _show_note)
        self.note_edit = NoteEdit(list_font)
        self.note_edit.textChanged.connect(self._note_edited)
        self._note_board: chess.Board | None = None  # the position the note edit shows
        self._note_loading = False  # setPlainText is not an edit
        self._note_timer = QTimer(self)
        self._note_timer.setSingleShot(True)
        self._note_timer.setInterval(NOTE_SAVE_DELAY_MS)
        self._note_timer.timeout.connect(self._save_note)
        note_frame = SeparatorFrame(self.note_edit)  # framed as the lists
        note_frame.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)  # the lists grow, not the note
        lists.addWidget(note_frame, 1, 0, 1, 4)
        for column, btn in enumerate((self.btn_start, self.btn_back, self.btn_forward, self.btn_end)):
            btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)  # all four equally wide
            lists.addWidget(btn, 2, column)
            lists.setColumnStretch(column, 1)
        lists_widget = QWidget()
        lists_widget.setLayout(lists)
        trim = LIST_TRIM_CHARS * QFontMetricsF(list_font).averageCharWidth()
        lists_widget.setFixedWidth(round(LINE_PANEL_WIDTH + spacing + RIGHT_PANEL_WIDTH - 2 * trim))

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.addWidget(self.board_widget, 1)  # the board takes all the room the lists leave
        layout.addWidget(lists_widget)
        self.setCentralWidget(central)

        # Keyboard navigation along the current line (window-wide, so it
        # works whichever list has focus).
        for key, slot in (
            (Qt.Key.Key_Left, self.step_back),
            (Qt.Key.Key_Right, self.step_forward),
            (Qt.Key.Key_Home, self.goto_start),
            (Qt.Key.Key_End, self.goto_end),
        ):
            self._add_shortcut(QKeySequence(key), slot)
        # f = flip board, e = engine on/off, h = hint, v/b/t/s = the modes;
        # Shift variants so caps lock / uppercase works too
        for letter, slot in (
            ("F", self.board_widget.flip), ("E", self._on_engine_key), ("H", self._toggle_hint),
            *((key, lambda mode=mode: self._set_mode(mode)) for mode, key in MODE_KEYS.items()),
        ):
            for seq in (letter, f"Shift+{letter}"):
                self._add_shortcut(QKeySequence(seq), slot)

        self._build_menu()
        _settings().remove("engine_path")  # from versions that let the user choose the engine
        self._update_engine_availability()
        self.setStatusBar(QStatusBar())
        self.statusBar().setSizeGripEnabled(False)
        # Windows styles frame every status bar section (vertical lines
        # between eval, message and book path); the sections need none.
        self.statusBar().setStyleSheet("QStatusBar::item { border: none; }")
        # The status line of the Android app, at the bottom: the mode (click:
        # choose the mode), the engine (click: on/off), its evaluation (while it
        # runs; click: play its best move), the opening's name, messages (check, mate,
        # autoplay) and the open book (click: the other side's book). Permanent widgets: Qt clears
        # the temporary message slot whenever a menu opens.
        self.mode_field = StatusField()
        self.mode_field.setToolTip("Change Mode")
        self.mode_field.clicked.connect(self._show_mode_menu)
        # the opening the line is in (ECO code and name), from Lichess' table
        self.opening_names = _load_opening_names()
        self.opening_label = StatusText(lambda: self.book_field._font())  # as the fields' text
        self.opening_label.setContentsMargins(6, 0, 6, 0)
        self.status_label = QLabel()  # short messages ("Check"), in the size of the fields' text
        status_font = QFont(self.status_label.font())
        status_font.setPointSizeF(status_font.pointSizeF() * 1.15)
        self.status_label.setFont(status_font)
        self.status_label.setContentsMargins(6, 0, 6, 0)
        # Sync Books: shown as a mark on the book field's symbol
        self._sync_state: str | None = None
        self._auto_sync = AutoSync()  # when to sync by itself, see _check_synced
        self._sync_background = False  # the sync going on doesn't lock the window
        self._after_sync = None  # what the user asked for during such a sync
        self._sync_thread: threading.Thread | None = None
        self.update_installer = ""  # Check for Update: started when OTB has closed
        self._sync_watch = QTimer(self)  # a book or its notes changed since the sync: unsynced
        self._sync_watch.timeout.connect(self._check_synced)
        self._sync_watch.start(SYNC_WATCH_MS)
        self.book_field = BookField()
        self.book_field.clicked.connect(self._switch_book)
        self.statusBar().addWidget(ManualSizeGrip(self, left=True))
        # the fields on the left, the engine and its evaluation last
        self.statusBar().addWidget(self.mode_field)
        self.statusBar().addWidget(self.book_field)
        self.statusBar().addWidget(self.engine_toggle)
        self.statusBar().addWidget(self.eval_field)
        self.statusBar().addWidget(self.status_label)
        self.statusBar().addWidget(self.opening_label, 1)  # at the right end
        self.opening_label.setFixedHeight(self.book_field.sizeHint().height())  # as the fields
        size_grip = ManualSizeGrip(self)
        self.statusBar().addPermanentWidget(size_grip)

        self._orient_board_to_book()
        self.refresh()
        if not book_path:
            self._restore_session()
        size = _settings().value("window_size")  # as it was when OTB was last closed
        if isinstance(size, QSize) and size.isValid():
            self.resize(size)
        QTimer.singleShot(0, lambda: self._sync_books(quiet=True))  # signed in: sync at startup

    def _add_shortcut(self, key: QKeySequence, slot):
        shortcut = QShortcut(key, self)
        shortcut.activated.connect(lambda: diagnostics.log(f"Shortcut {key.toString()}"))  # first
        shortcut.activated.connect(slot)

    @staticmethod
    def _book_slot(side: str) -> str | None:
        """The stored book of a side ("White" / "Black"), if its file is there."""
        path = _settings().value(f"{side.lower()}_book", "", type=str)
        return path if path and os.path.exists(path) else None

    def _open_stored_book(self):
        """At the start: the book of the side that was open last; at the very
        first start of this version, the single book of older versions goes
        to the side of its color marker; without any, the default book."""
        if self._book_slot("White") is None and self._book_slot("Black") is None:
            old = _settings().value("book_path", "", type=str)
            path = old if old and os.path.exists(old) else _default_book_path()
            self._load_book(path)
            self.book_side = "Black" if self.book.color == "Black" else "White"
            _settings().setValue(f"{self.book_side.lower()}_book", path)
            _settings().setValue("active_book", self.book_side)
            return
        side = _settings().value("active_book", "White", type=str)
        if side not in ("White", "Black") or self._book_slot(side) is None:
            side = "White" if self._book_slot("White") else "Black"
        self.book_side = side
        self._load_book(self._book_slot(side))

    def _orient_board_to_book(self):
        """Puts the side of the open book at the bottom."""
        self.board_widget.orientation = chess.WHITE if self.book_side == "White" else chess.BLACK
        self.board_widget.redraw()

    def _activate_book(self, side: str, path: str):
        """Opens `path` as the book of `side` and remembers it; the board
        turns to that side and goes back to the starting position, as in the
        Android app."""
        if self.mode in TRAIN_MODES:
            self._stop_training()
        self._load_book(path)
        self.book_side = side
        _settings().setValue(f"{side.lower()}_book", path)
        _settings().setValue("active_book", side)
        self._orient_board_to_book()
        self._load_line([])
        if self.mode in TRAIN_MODES:
            self._start_training()

    def _switch_book(self):
        """The book field: switches to the other side's book."""
        other = "Black" if self.book_side == "White" else "White"
        path = self._book_slot(other)
        if path is not None:
            self._activate_book(other, path)
            return
        box = QMessageBox(self)
        box.setWindowTitle("Switch Book")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(f"There is no {other} book yet.")
        box.setInformativeText(f"Open a book for your {other} repertoire, or create a new one.")
        load = box.addButton(f"Open {other} Book…", QMessageBox.ButtonRole.AcceptRole)
        new = box.addButton("New Book…", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(load)
        box.exec()
        if box.clickedButton() == load:
            self._load_book_dialog(other)
        elif box.clickedButton() == new:
            self._new_book_dialog(other)

    def _set_mode(self, mode: str):
        if mode == self.mode:
            return
        was_training = self.mode in TRAIN_MODES
        self.mode = mode
        self.import_pgn_action.setEnabled(self.mode == "BUILD")
        self.right_stack.setCurrentIndex(1 if mode in TRAIN_MODES else 0)
        if mode in TRAIN_MODES:
            if was_training:
                self._stop_training()  # Train <-> Stars mode: a new session
            self._start_training()
        elif was_training:
            self._stop_training()
            self.refresh()
        else:
            self.refresh()

    def _show_mode_menu(self):
        """The mode field: View / Build / Train / Stars mode, looking as they
        do in the field, with their keys (they work in the open menu, too)
        and descriptions; the current one is framed."""
        menu = QMenu(self)
        for mode in MODES:
            row = ModeRow(mode, self.mode_field, mode == self.mode, menu)
            action = QWidgetAction(menu)
            action.setText(f"&{MODE_KEYS[mode]}")  # not shown: the key
            action.setDefaultWidget(row)
            row.action = action
            action.triggered.connect(lambda _checked, mode=mode: self._set_mode(mode))
            menu.addAction(action)
        menu.exec(self.mode_field.mapToGlobal(QPoint(0, -menu.sizeHint().height())))

    def _build_menu(self):
        file_menu = self.menuBar().addMenu("File")

        # the two books, one per side, as in the Android app
        for side in ("White", "Black"):
            load_action = QAction(f"Open {side} Book…", self)
            load_action.triggered.connect(lambda _checked, side=side: self._load_book_dialog(side))
            file_menu.addAction(load_action)

        new_action = QAction("New Book…", self)
        new_action.triggered.connect(lambda: self._new_book_dialog())
        file_menu.addAction(new_action)

        drive_action = QAction("Open from Google Drive…", self)
        drive_action.triggered.connect(lambda: self._open_from_drive())
        file_menu.addAction(drive_action)

        export_action = QAction("Export Book with Notes…", self)
        export_action.triggered.connect(self._export_package_dialog)
        file_menu.addAction(export_action)

        book_color_action = QAction("Set Book Color", self)
        book_color_action.triggered.connect(self._book_color_dialog)
        file_menu.addAction(book_color_action)

        book_folder_action = QAction("Set Book Folder", self)
        book_folder_action.triggered.connect(self._book_folder_dialog)
        file_menu.addAction(book_folder_action)

        file_menu.addSeparator()
        self.import_pgn_action = QAction("Import PGN", self)
        self.import_pgn_action.triggered.connect(self._import_pgn_dialog)
        self.import_pgn_action.setEnabled(self.mode == "BUILD")  # View and Train mode: read-only
        file_menu.addAction(self.import_pgn_action)

        file_menu.addSeparator()
        sync_action = QAction("Sync Books", self)
        sync_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        sync_action.triggered.connect(lambda: self._sync_books())
        file_menu.addAction(sync_action)
        sync_settings_action = QAction("Google Drive…", self)
        sync_settings_action.triggered.connect(self._google_drive_settings)
        file_menu.addAction(sync_settings_action)

        file_menu.addSeparator()
        reset_action = QAction("Reset Training Progress…", self)
        reset_action.triggered.connect(self._reset_training)
        file_menu.addAction(reset_action)


        view_menu = self.menuBar().addMenu("View")
        speed_menu = view_menu.addMenu("Autoplay Speed")
        speed_group = QActionGroup(self)  # exclusive: exactly one speed is ticked
        for speed in PLAY_SPEEDS_MS:
            action = speed_menu.addAction(speed)
            action.setCheckable(True)
            action.setChecked(speed == self.play_speed)
            action.triggered.connect(lambda _checked, speed=speed: self._set_play_speed(speed))
            speed_group.addAction(action)

        animation_menu = view_menu.addMenu("Animation Speed")
        animation_group = QActionGroup(self)
        current = _settings().value("animation_speed", DEFAULT_ANIMATION_SPEED, type=str)
        if current not in ANIMATION_SPEEDS_MS:
            current = DEFAULT_ANIMATION_SPEED
        self.board_widget.set_animation_speed(current)
        for speed in ANIMATION_SPEEDS_MS:
            action = animation_menu.addAction(speed)
            action.setCheckable(True)
            action.setChecked(speed == current)
            action.triggered.connect(lambda _checked, speed=speed: self._set_animation_speed(speed))
            animation_group.addAction(action)

        coordinates_menu = view_menu.addMenu("Coordinates")
        coordinates_group = QActionGroup(self)
        current = _settings().value("coordinates", DEFAULT_COORDINATES, type=str)
        if current not in COORDINATE_MODES:
            current = DEFAULT_COORDINATES
        self.board_widget.set_coordinates(current)
        for mode, text in COORDINATE_MODES.items():
            action = coordinates_menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(mode == current)
            action.triggered.connect(lambda _checked, mode=mode: self._set_coordinates(mode))
            coordinates_group.addAction(action)

        search_menu = self.menuBar().addMenu("Search")
        search_fen_action = QAction("by FEN", self)
        search_fen_action.triggered.connect(lambda: FenSearchDialog(self._search_fen, self).exec())
        search_menu.addAction(search_fen_action)

        # as Settings > Engine in the Android app
        engine_menu = self.menuBar().addMenu("Engine")
        for title, unit, values, current, changed in (
            ("Multiple Engine Lines", "", ENGINE_LINES, self.engine_lines, self._set_engine_lines),
            ("Engine Search Time", " s", ENGINE_SECONDS, self.engine_seconds, self._set_engine_seconds),
        ):
            action = QWidgetAction(engine_menu)
            action.setDefaultWidget(SliderRow(title, unit, values, current, changed))
            engine_menu.addAction(action)

        help_menu = self.menuBar().addMenu("Help")
        getting_started_action = QAction("Getting Started", self)
        getting_started_action.triggered.connect(self._show_getting_started)
        help_menu.addAction(getting_started_action)
        report_action = QAction("Report a Problem…", self)
        report_action.triggered.connect(lambda: self.report_problem())
        help_menu.addAction(report_action)
        update_action = QAction("Check for Update…", self)
        update_action.triggered.connect(self.check_for_update)
        help_menu.addAction(update_action)
        help_menu.addSeparator()
        about_action = QAction("About", self)
        about_action.triggered.connect(self._show_about)
        help_menu.addAction(about_action)
        self.menuBar().triggered.connect(lambda action: diagnostics.log(f"Menu: {action.text()}"))

    def _show_getting_started(self):
        box = QMessageBox(self)
        box.setWindowTitle(" ")
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        box.setText(
            "<h3>Getting Started</h3>"
            "<p>Click the mode at the bottom left to choose it:</p>"
            "<p><b style='color:#4f6e7a'>View</b>: explore your book, "
            "moves are <b>not</b> saved.</p>"
            "<p><b style='color:#b83232'>Build</b> (red board): every move you play is "
            "saved to the book immediately.</p>"
            "<p><b style='color:#3f7f1e'>Train</b> (green board): play your book moves "
            "from memory; OTB plays the other side. <i>Hint</i> (H) shows your book moves. "
            "It starts from the position on the board and asks every line from there once; 3/17 means "
            "3 of 17 lines are trained. A line with a mistake or a hint comes again.</p>"
            "<p>Two books, one for White and one for Black (<i>File > Open White / Black "
            "Book</i>): click the book at the bottom right to switch.</p>"
            "<p>Play moves on the board, or click a move in the list.</p>"
            "<p>Right-click a move (build mode) to edit its weight or delete it "
            "together with all following moves.</p>"
            "<p><b>Transpositions:</b> a <span style='color:#e05555'>red merge mark</span> after a move "
            "in the score sheet: the position is also reached by another move order. "
            "Right-click the move and select <i>Transpositions</i> to see every move order as PGN.</p>"
            "<p>Turn on the engine switch for a blue best-move arrow and the "
            "evaluation in the status bar. The <i>Engine</i> menu sets how many moves get an arrow "
            "(the better the move, the thicker; 0: none) and how long the engine thinks.</p>"
            "<p><i>File > Import PGN</i> adds whole games (build mode).</p>"
            f'<p>See verbose documentation: <a href="{USER_GUIDE_URL}"><b>README (GitHub)</b></a></p>'
        )
        box.exec()

    # --- problem reports ------------------------------------------------

    def _status_line(self) -> str:
        """The position in the log, and the state with every error."""
        return (f"Position: mode {self.mode}, {self.book_side} book {os.path.basename(self.book.path)}, "
                f"line \"{' '.join(move.uci() for move in self.game_moves)}\" at ply {self.ply}")

    def _state_now(self) -> dict:
        """All of the window's state, for a problem report. Notes: only their length."""
        board, widget, training = self.board, self.board_widget, self.training

        def squares(pairs) -> list[str]:
            return ["".join(map(chess.square_name, pair[:2])) for pair in pairs]

        try:
            line = chess.Board().variation_san(self.game_moves)
        except ValueError as error:
            line = str(error)
        screen = self.screen()
        return {
            "time": datetime.datetime.now().isoformat(),
            "versions": {"otb": APP_VERSION, "qt": QT_VERSION_STR, "python_chess": chess.__version__},
            "mode": self.mode,
            "book": {
                "side": self.book_side, "path": self.book.path, "color": self.book.color,
                "moves": len(self.book.entries), "notes": len(self.book.notes),
                "notes_problem": self.book.notes_problem, "changed_outside": self.book.changed_outside(),
                "white": self._book_slot("White"), "black": self._book_slot("Black"),
            },
            "line": {"moves": [move.uci() for move in self.game_moves], "san": line, "ply": self.ply,
                     "fen": board.fen(), "opening": self.opening_label.toolTip() or None},
            "board": {
                "pieces_shown": {chess.square_name(s): p.symbol() for s, p in (widget._shown_pieces or {}).items()},
                "white_down": widget.orientation == chess.WHITE, "selected": widget.selected,
                "dragging": widget.dragging, "gliding": len(widget._gliding), "mark": widget.mark,
                "hover_arrow": squares([widget.hover_arrow] if widget.hover_arrow else []),
                "engine_arrows": squares(widget.engine_arrows), "hint_arrows": squares(widget.hint_arrows),
                "drawn": [list(shape) for shape in widget._user_shapes], "coordinates": widget.coordinates,
            },
            "move_list": [self.move_list.item(i).text() for i in range(self.move_list.count())],
            "note": {"position": self._note_board.fen() if self._note_board is not None else None,
                     "length": len(self.note_edit.toPlainText()), "focus": self.note_edit.hasFocus(),
                     "unsaved": self._note_timer.isActive()},
            "engine": {
                "path": self._engine_path(), "on": self.engine_active, "lines": self.engine_lines,
                "seconds": self.engine_seconds,
                "best": self._engine_move.uci() if self._engine_move is not None else None,
                "thread": bool(self.engine_worker and self.engine_worker._thread
                               and self.engine_worker._thread.is_alive()),
            },
            "training": None if training is None else {
                "start_ply": self._train_start, "your_turn": self._your_turn, "busy": self._train_busy,
                "text": self.train_label.text(), "run": self._train_run,
                "line": [move.uci() for move in training.board.move_stack], "fen": training.board.fen(),
                "session": {name: repr(value)[:500] for name, value in vars(training).items()},
            },
            "sync": {"state": self._sync_state, "background": self._sync_background,
                     "thread": bool(self._sync_thread and self._sync_thread.is_alive())},
            "window": {
                "size": [self.width(), self.height()], "position": [self.x(), self.y()],
                "maximized": self.isMaximized(), "autoplay": self._autoplay_timer.isActive(),
                "platform": QApplication.platformName(), "style": QApplication.style().name(),
                "font": QApplication.font().toString(), "screen": screen.name() if screen else None,
                "screens": [{"name": s.name(), "size": [s.size().width(), s.size().height()],
                             "scale": s.devicePixelRatio(), "dpi": s.logicalDotsPerInch()}
                            for s in QApplication.screens()],
            },
        }

    def _inconsistencies(self) -> list[str]:
        """What does not fit together now, for a problem report."""
        found = []
        try:
            if not 0 <= self.ply <= len(self.game_moves):
                found.append(f"Ply {self.ply} of {len(self.game_moves)}")
            board = chess.Board()
            for number, move in enumerate(self.game_moves[: self.ply], start=1):
                if move not in board.legal_moves:
                    found.append(f"Move {number} of the line, {move.uci()}, is illegal in {board.fen()}")
                    break
                board.push(move)
            if board.fen() != self.board.fen():
                found.append(f"The board has {self.board.fen()}, the line {board.fen()}" + (
                    " (a move in train mode is being shown: may be right)" if self._train_busy else ""))
            shown = self.board_widget._shown_pieces
            if shown is not None and shown != self.board.piece_map():
                found.append("The pieces drawn are not those of the board")
            listed = [self.move_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.move_list.count())]
            book = [entry for entry, _move in self.book.moves_at(board)]
            if self.mode not in TRAIN_MODES and [id(e) for e in listed] != [id(e) for e in book]:
                found.append(f"{len(listed)} moves in the book list, {len(book)} in the book, or others")
            if self._note_board is not None and self._note_board.epd() != board.epd() and not self._train_busy:
                found.append(f"The note shown belongs to {self._note_board.fen()}")
            if self.training is not None and self._your_turn and self.training.board.epd() != board.epd():
                found.append(f"The training is at {self.training.board.fen()}")
            if (self.training is not None) != (self.mode in TRAIN_MODES):
                found.append(f"Mode {self.mode}, but the training is {'on' if self.training else 'off'}")
            if self.book.changed_outside():
                found.append("The book's file was changed by another program since it was read")
        except Exception as error:  # noqa: BLE001 -- the report is made in any state
            found.append(f"Could not check further: {error!r}")
        return found

    # the settings that may go into a report; of others (the Google sign-in) only the name
    _REPORTED_SETTINGS = (
        "active_book", "animation_speed", "black_book", "book_folder", "book_path", "coordinates", "engine_lines",
        "engine_seconds", "migrated_old_settings", "play_speed", "report_books", "report_memory", "session",
        "white_book", "window_size")

    def _report_files(self) -> dict[str, str]:
        """The books with their notes, the training rounds and the sync states: name in the report -> file."""
        files = {}
        for side in ("White", "Black", None):
            path = self._book_slot(side) if side else self.book.path
            if path is None or path in files.values():
                continue
            for file in (path, notes_path(path)):
                if os.path.exists(file):
                    files[f"{(side or 'open').lower()}/{os.path.basename(file)}"] = file
        data = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
        for folder in ("rounds", "sync"):
            for where, _folders, names in os.walk(os.path.join(data, folder)):
                for name in names:
                    path = os.path.join(where, name)
                    files[os.path.relpath(path, data).replace(os.sep, "/")] = path
        return files

    @staticmethod
    def _report_folder() -> str:
        """Where the user finds the report: Downloads; in a Snap or Flatpak Documents/OTB."""
        documents = _sandbox_documents_dir() if diagnostics.in_snap() or os.environ.get("FLATPAK_ID") else None
        folder = os.path.join(documents, "OTB") if documents else \
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        os.makedirs(folder, exist_ok=True)
        return folder

    def offer_report(self):
        """At the start: a crash or an error since the last report."""
        if diagnostics.pending() and QApplication.activeModalWidget() is None:
            self.report_problem("It closed unexpectedly, did not react or ran into an error.")

    def report_problem(self, after: str | None = None):
        """Help > Report a Problem; after: offered by OTB itself. Everything
        about this moment is kept first, then the user is asked."""
        try:
            state = self._state_now()
        except Exception as error:  # noqa: BLE001 -- the report is made in any state
            diagnostics.log_error("Report: the state", error)
            state = {"problem": repr(error), "status": self._status_line()}
        problems = self._inconsistencies()
        picture = QByteArray()
        buffer = QBuffer(picture)
        buffer.open(QBuffer.OpenModeFlag.WriteOnly)
        self.grab().save(buffer, "PNG")
        dialog = ReportDialog(after, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            diagnostics.dismiss()
            return
        self._flush_note()
        stored = _settings()
        target = os.path.join(self._report_folder(), f"OTB-report-{time.strftime('%Y-%m-%d-%H%M%S')}.zip")
        job = ReportJob(target, {
            "version": APP_VERSION, "text": dialog.edit.toPlainText().strip(), "problems": problems, "state": state,
            "settings": {key: stored.value(key) if key in self._REPORTED_SETTINGS else "(set, not in the report)"
                         for key in sorted(stored.allKeys())},
            "screen": bytes(picture), "books": self._report_files() if dialog.books.isChecked() else {},
            "memory": dialog.memory.isChecked(),
        })
        progress = QProgressDialog("Collecting what helps to find the problem…", None, 0, 0, self)
        progress.setWindowTitle("Report a Problem")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        outcome: list = []
        loop = QEventLoop()
        job.done.connect(lambda error: (outcome.append(error), loop.quit()))
        threading.Thread(target=job.run, daemon=True, name="report").start()
        progress.show()
        loop.exec()
        progress.close()
        if outcome[0] is not None:
            QMessageBox.warning(self, "Report a Problem",
                                f"The report could not be written:\n{outcome[0]}\n\n"
                                f"Please write to {diagnostics.REPORT_ADDRESS}")
            return
        diagnostics.dismiss()
        self._show_report(target)

    def _show_report(self, path: str):
        """The report is written: where it is, and how to send it."""
        box = QMessageBox(self)
        box.setWindowTitle("Report a Problem")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText("The report is ready.")
        box.setInformativeText(f"{path}\n\nPlease attach this file to a mail to {diagnostics.REPORT_ADDRESS}.")
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        mail = box.addButton("Write Mail", QMessageBox.ButtonRole.ActionRole)
        # a Snap may not open folders
        show = None if diagnostics.in_snap() else box.addButton("Show File", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        for button in (mail, show):
            if button is not None:
                button.clicked.disconnect()  # the box stays open: the user needs both
        mail.clicked.connect(lambda: self._write_report_mail(path))
        if show is not None:
            show.clicked.connect(lambda: self._show_file(path))
        box.exec()

    @staticmethod
    def _write_report_mail(path: str):
        query = QUrlQuery()
        query.addQueryItem("subject", f"OTB problem report {APP_VERSION}")
        query.addQueryItem("body", f"(Please attach the file {os.path.basename(path)})\n\n")
        url = QUrl(f"mailto:{diagnostics.REPORT_ADDRESS}")
        url.setQuery(query)
        QDesktopServices.openUrl(url)

    @staticmethod
    def _show_file(path: str):
        """The folder with the file, selected where the system can do that."""
        try:
            if sys.platform == "win32":
                subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
                return
            if sys.platform == "darwin":
                subprocess.Popen(["open", "-R", path])
                return
        except OSError:
            pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))

    def _update_work(self, label: str, work):
        """Runs work(job) in the background behind a small window with
        Cancel. Its result, None if cancelled; raises its UpdateError."""
        dialog = QProgressDialog(label, "Cancel", 0, 0, self)
        dialog.setWindowTitle("Check for Update")
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoReset(False)
        dialog.setAutoClose(False)
        job = UpdateJob(work)
        loop = QEventLoop()
        results = []

        def show_progress(percent: int):
            if not job.cancelled:
                dialog.setMaximum(100)
                dialog.setValue(percent)

        def cancel():
            job.cancelled = True
            loop.quit()

        job.progress.connect(show_progress)
        job.done.connect(lambda result: (results.append(result), loop.quit()))
        dialog.canceled.connect(cancel)
        threading.Thread(target=job.run, daemon=True, name="update").start()
        dialog.show()
        loop.exec()
        dialog.canceled.disconnect(cancel)  # closing the window counts as Cancel, too
        dialog.close()
        if job.cancelled or not results:
            return None
        if isinstance(results[0], Exception):
            raise results[0]
        return results[0]

    def check_for_update(self):
        """Help > Check for Update: is there a newer OTB, and install it?
        What installing means depends on the package, see otb_update.py."""
        title = "Check for Update"
        snap = diagnostics.in_snap()
        try:
            release = self._update_work("Looking for a newer version…",
                                        lambda job: update.latest_snap() if snap else update.latest_release())
            if release is None:
                return
            newer = update.is_newer(release.version, APP_VERSION)
            diagnostics.log(f"Update: {release.version} is the newest version")
            if not newer:
                QMessageBox.information(self, title, f"You have the latest version of OTB ({APP_VERSION}).")
                return
            install = update.has_installer() and bool(release.installer)
            if snap:
                question = "Do you want to install it? Your software store opens."
            elif install:
                question = "Do you want to install it? OTB closes and starts again with the new version."
            else:
                question = "Do you want to open its download page?"
            reply = QMessageBox.question(
                self, title, f"OTB {release.version} is available. You have {APP_VERSION}.\n\n{question}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes)
            if reply != QMessageBox.StandardButton.Yes:
                return
            if not install:
                QDesktopServices.openUrl(QUrl(release.page))
                if snap:
                    self._show_snap_update()
                return
            path = self._update_work(
                f"Downloading OTB {release.version}…",
                lambda job: update.download_installer(release, job.progress.emit, lambda: job.cancelled))
        except update.UpdateError as error:
            diagnostics.log(f"Update: {error}")
            QMessageBox.warning(self, title, str(error))
            return
        if path is not None:
            self.update_installer = path  # main() starts it once everything is saved
            self.close()
            QApplication.quit()

    def _show_snap_update(self):
        """A snap can't update itself, and is not updated while it runs."""
        box = QMessageBox(self)
        box.setWindowTitle("Check for Update")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText("Close OTB, then click Update in your software store.")
        box.setInformativeText("Or close OTB and use a terminal:\n"
                               f"sudo snap refresh {update.SNAP_NAME}\n\n"
                               "If you do nothing, Linux updates OTB by itself, usually within a day.")
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.exec()

    def _show_about(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("About")
        # always black, in light mode too: the lime links belong on black,
        # as on the website and in the app
        palette = dialog.palette()
        for role, color in ((QPalette.ColorRole.Window, "#000000"),
                            (QPalette.ColorRole.WindowText, "#e6e6e6"),
                            (QPalette.ColorRole.Mid, "#3a3a3a"),
                            (QPalette.ColorRole.Dark, "#3a3a3a"),
                            (QPalette.ColorRole.Light, "#3a3a3a"),
                            (QPalette.ColorRole.ToolTipBase, "#1e1e1e"),
                            (QPalette.ColorRole.ToolTipText, "#e6e6e6")):
            palette.setColor(role, QColor(color))
        dialog.setPalette(palette)
        dialog.setAutoFillBackground(True)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(6)

        def line(*parts, size: float | None = None) -> QHBoxLayout:
            """A line of text and links: parts are str or (text, url)."""
            row = QHBoxLayout()
            row.setSpacing(0)
            space = dialog.fontMetrics().horizontalAdvance(" ")
            for i, part in enumerate(parts):
                if i and not (isinstance(part, str) and part[:1] in ".,"):
                    row.addSpacing(space)
                label = LinkLabel(*part) if isinstance(part, tuple) else QLabel(part)
                if size:
                    font = label.font()
                    font.setPointSizeF(font.pointSizeF() * size)
                    label.setFont(font)
                row.addWidget(label)
            row.addStretch()
            return row

        title = QLabel("Opening Tree Builder")
        title_font = title.font()
        title_font.setBold(True)
        title_font.setPointSizeF(title_font.pointSizeF() * 1.3)
        title.setFont(title_font)
        layout.addWidget(title)
        layout.addSpacing(4)
        layout.addWidget(QLabel(f"Version {APP_VERSION}"))
        layout.addSpacing(8)
        layout.addLayout(line("Free and open-source software, licensed under the",
                              ("GNU GPL v3", "https://www.gnu.org/licenses/gpl-3.0.html"), "."))
        layout.addWidget(QLabel("You may use, share and modify it free of charge."))
        layout.addSpacing(8)
        layout.addLayout(line("Engine evaluation by", ("Stockfish", "https://stockfishchess.org"),
                              ", also licensed under the GNU GPL v3."))
        layout.addSpacing(8)
        rule = QFrame()
        rule.setFrameShape(QFrame.Shape.HLine)
        rule.setFrameShadow(QFrame.Shadow.Sunken)
        layout.addWidget(rule)
        layout.addSpacing(8)
        layout.addWidget(QLabel("For open-source chess broadcasting hard- and software, "
                                "tournaments and more visit:"))
        layout.addSpacing(4)
        layout.addLayout(line(("www.gambitgear.ch", "https://www.gambitgear.ch"), size=1.6))
        layout.addSpacing(12)
        ok = FlatButton()
        ok.setText("OK")
        ok.setMinimumSize(96, 34)
        ok.setDefault(True)
        ok.clicked.connect(dialog.accept)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(ok)
        layout.addLayout(buttons)
        dialog.exec()

    NO_ENGINE_HINT = "Stockfish was not found."

    @staticmethod
    def _engine_path() -> str | None:
        """The engine is always Stockfish; there is no choice of engine. The
        installers bundle it in engines/ next to otb.py (PyInstaller: in
        _internal/). Running from source, a Stockfish installed on the system
        is used: on PATH, or in the usual places, since an app started from
        the desktop may not get the terminal's PATH."""
        bundled = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engines",
                               "stockfish.exe" if sys.platform == "win32" else "stockfish")
        candidates = [bundled, shutil.which("stockfish"),
                      "/usr/games/stockfish", "/usr/local/bin/stockfish", "/opt/homebrew/bin/stockfish"]
        return next((path for path in candidates if path and os.access(path, os.X_OK)), None)

    def _update_engine_availability(self):
        """Engine switch is unavailable (faded, explains itself) if no
        Stockfish can be found, e.g. running from source without one."""
        available = self._engine_path() is not None
        self.engine_toggle.set_unavailable(not available)
        self.engine_toggle.setToolTip("Engine on/off (E)" if available else self.NO_ENGINE_HINT)

    def _on_engine_key(self):
        if self.engine_toggle.unavailable:
            self._explain_no_engine()
        else:
            self.engine_toggle.toggle()

    def _explain_no_engine(self):
        box = QMessageBox(self)
        box.setWindowTitle(" ")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(self.NO_ENGINE_HINT)
        if sys.platform == "win32":
            how = "It comes with the installer: please reinstall OTB."
        elif sys.platform == "darwin":
            how = "Install it with Homebrew (brew install stockfish), then restart OTB."
        else:
            how = ("Install it with your package manager, e.g. sudo apt install stockfish,\n"
                   "then restart OTB.")
        box.setInformativeText(how)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()

    def _book_folder(self) -> str:
        """Where new books are created and the Open Book dialog starts:
        the book folder setting, or the current book's folder as long as
        none was chosen (or the chosen one is gone)."""
        folder = _settings().value("book_folder", "", type=str)
        return folder if folder and os.path.isdir(folder) else os.path.dirname(self.book.path)

    # --- sync ----------------------------------------------------------

    @staticmethod
    def _google_token() -> str:
        return _settings().value("google_refresh_token", "", type=str)

    def _google_drive_dialog(self) -> bool:
        """Signs in to Google Drive (or out); True when signed in afterwards."""
        dialog = GoogleDriveDialog(self._google_token(), self)
        dialog.exec()
        diagnostics.keep_secret(dialog.token)
        _settings().setValue("google_refresh_token", dialog.token)
        if not dialog.token:
            self._set_sync_state(None)
        elif self._sync_state is None:
            self._set_sync_state("unsynced")
        return bool(dialog.token)

    def _google_drive_settings(self):
        """File > Google Drive…; just signed in on a computer without books: offers those on Drive."""
        signed_in = bool(self._google_token())
        if self._google_drive_dialog() and not signed_in and not self._have_moves():
            self._open_from_drive(offered=True)

    def _have_moves(self) -> bool:
        """Whether the White or the Black book has any moves (a new computer
        starts with an empty book)."""
        for path in map(self._book_slot, ("White", "Black")):
            if path and self._book_has_moves(path):
                return True
        return False

    @staticmethod
    def _book_has_moves(path: str) -> bool:
        try:
            with open(path, "rb") as f:
                return bool(parse_book(f.read())[0])
        except OSError:
            return False

    def _on_drive(self, label: str, work):
        """Runs work(GoogleDrive) in a background thread behind a small
        modal dialog and returns its result; raises what it raised."""
        dialog = QProgressDialog(label, None, 0, 0, self)
        dialog.setWindowTitle(" ")
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.show()
        loop = QEventLoop()
        results = []
        job = DriveJob(self._google_token(), work)

        def finished(result):
            results.append(result)
            loop.quit()

        job.done.connect(finished)
        threading.Thread(target=job.run, daemon=True).start()
        loop.exec()
        dialog.close()
        if isinstance(results[0], Exception):
            raise results[0]
        return results[0]

    def _open_from_drive(self, offered: bool = False):
        """File > Open from Google Drive…: a book there, chosen from a list,
        becomes the book of its side here. offered: not asked for, so
        nothing is said if there are no books on Drive."""
        if self._sync_state == "syncing":
            if self._sync_background:
                self._after_sync = lambda: self._open_from_drive(offered)
            return
        if not self._google_token() and not self._google_drive_dialog():
            return
        self._flush_note()
        training = self.mode in TRAIN_MODES
        if training:
            self._stop_training()
        opened = False
        try:
            books = self._on_drive("Looking for books on Google Drive…", list_books)
            if not books and not offered:
                QMessageBox.information(
                    self, "Open from Google Drive",
                    "There are no books on your Google Drive yet.\n"
                    "Sync Books on the device that has your books, then try again here.")
            while books:
                here = {os.path.basename(p) for p in map(self._book_slot, ("White", "Black")) if p}
                dialog = DriveBooksDialog(books, here, self)
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    break
                book = dialog.book()
                side = book.side or self.book_side
                if not self._fetch_book(book, side):
                    continue  # not replaced: back to the list
                opened = True
                # a new computer usually needs the other side's book as well
                other = "Black" if side == "White" else "White"
                slot = self._book_slot(other)
                if (slot and self._book_has_moves(slot)) or not any(b.side == other for b in books):
                    break
        except NotSignedIn as error:
            _settings().setValue("google_refresh_token", "")  # sign in again next time
            self._set_sync_state(None)
            QMessageBox.warning(self, "Open from Google Drive", str(error))
        except (SyncError, OSError) as error:
            QMessageBox.warning(self, "Open from Google Drive", str(error))
        if training and not opened:
            self._start_training()
        if self._google_token():
            self._sync_books(quiet=True)  # and the sync mark for both books

    def _fetch_book(self, book: DriveBook, side: str) -> bool:
        """Copies the book from Drive and opens it; False if the user keeps
        the other book that is in its place."""
        path = next((p for p in map(self._book_slot, ("White", "Black")) if p and os.path.basename(p) == book.name),
                    os.path.join(self._book_folder(), book.name))
        state = SyncState(self._sync_state_dir())
        label = f"Opening {book.name}…"
        try:
            self._on_drive(label, lambda drive: open_book(drive, state, path, book.name))
        except Occupied:
            reply = QMessageBox.question(
                self, "Open from Google Drive",
                f"There is already another book {book.name} in {os.path.dirname(path)}.\n"
                "Replace it, and its notes, with the book from Google Drive?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return False
            self._on_drive(label, lambda drive: open_book(drive, state, path, book.name, replace=True))
            self._trained_lines(path).clear()
        self._activate_book(side, path)
        return True

    @staticmethod
    def _sync_state_dir() -> str:
        return os.path.join(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation), "sync")

    def _ask_sync_decision(self, decision: Decision) -> str | None:
        """The device's book and the server's are not known to be the same
        book, or many moves would be deleted: the user chooses. None: skip
        this book."""
        if decision.deletes:
            return self._ask_sync_deletes(decision)
        box = QMessageBox(self)
        box.setWindowTitle("Sync Books")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(decision.reason)
        box.setInformativeText(
            "Merge both: all moves and notes of both copies in one book.\n"
            "Keep mine: this computer's book replaces the one on Google Drive.\n"
            "Take Google Drive's: the book on Google Drive replaces this computer's."
            if decision.can_merge else
            "Keep mine: this computer's book replaces the one on Google Drive.\n"
            "Take Google Drive's: the book on Google Drive replaces this computer's."
        )
        merge = box.addButton("Merge Both", QMessageBox.ButtonRole.AcceptRole) if decision.can_merge else None
        mine = box.addButton("Keep Mine", QMessageBox.ButtonRole.ActionRole)
        theirs = box.addButton("Take Google Drive's", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Skip", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        choice = {merge: "merge", mine: "mine", theirs: "theirs"}.get(box.clickedButton())
        if choice == "mine" and decision.empty:
            reply = QMessageBox.warning(
                self, "Sync Books",
                f"The {decision.name} on this computer is empty. It would replace the book on Google Drive, "
                "and all moves and notes there would be lost.\nReplace it anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return None
        return choice

    def _ask_sync_deletes(self, decision: Decision) -> str | None:
        box = QMessageBox(self)
        box.setWindowTitle("Sync Books")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(decision.reason)
        box.setInformativeText(
            "Keep them: the moves come back into the book here.\n"
            "Delete everywhere: they are deleted on Google Drive and on all your devices.")
        keep = box.addButton("Keep Them", QMessageBox.ButtonRole.AcceptRole)
        delete = box.addButton("Delete Everywhere", QMessageBox.ButtonRole.DestructiveRole)
        skip = box.addButton("Skip", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.setEscapeButton(skip)
        box.exec()
        return {keep: "keep", delete: "delete"}.get(box.clickedButton())

    def _synced_books(self) -> list[str]:
        """The books Sync Books syncs: the White and the Black one."""
        return [path for path in map(self._book_slot, ("White", "Black")) if path]

    def _set_sync_state(self, state: str | None):
        """The mark on the book symbol: "syncing", "synced", "unsynced",
        "offline", "problem" (needs the user); None (not signed in): no mark. The tooltip says it in words."""
        if state != self._sync_state:
            diagnostics.log(f"Sync: {state}")
        self._sync_state = state
        self.book_field.set_sync(state)
        self._update_book_tip()

    def _update_book_tip(self):
        """Three lines, larger than other tooltips: the open book, what a click does, the sync state."""
        def name(path: str) -> str:
            return os.path.splitext(os.path.basename(path))[0]

        other = "Black" if self.book_side == "White" else "White"
        other_path = self._book_slot(other)
        lines = (
            f"Current book: {name(self.book.path)} ({self.book_side})",
            f"Click to switch to {other} book ({name(other_path)})" if other_path else f"Click to open a {other} book",
            {None: "Not signed in to Google Drive", "syncing": "Syncing…", "synced": "Synced with Google Drive",
             "unsynced": "Not synced yet (sync now: Ctrl+Shift+S)",
             "offline": "Offline, not synced yet",
             "problem": "Not synced: needs your attention (Ctrl+Shift+S)"}[self._sync_state],
        )
        size = QToolTip.font().pointSizeF() * 1.25
        self.book_field.setToolTip(
            f'<div style="white-space: pre; font-size: {size:.1f}pt; line-height: 130%">'
            + "<br>".join(map(html.escape, lines)) + "</div>")

    def _watch_book(self):
        """Shows what another program changed in the open book, e.g. a second
        OTB window (any change made here takes it in first, see
        Book.take_outside_changes). Not while a sync works on the files."""
        if self._sync_state == "syncing" or QApplication.activeModalWidget() is not None:
            return
        try:
            if not self.book.changed_outside():
                return
            self._flush_note()
            self.book.take_outside_changes()
        except OSError:
            return  # tried again the next time
        if not self.note_edit.hasFocus():
            self._note_board = None  # the note as it is now
        self.refresh()

    def _check_synced(self):
        """Every few seconds: tells whether the books are synced, and syncs
        what changed when it is time (see AutoSync)."""
        self._watch_book()
        if self._sync_state in (None, "syncing") or not self._google_token():
            return
        books = self._synced_books()
        if self._sync_state == "synced" and self._auto_sync.unsynced(books):
            self._set_sync_state("unsynced")
        due = self._auto_sync.due(books)
        if due and QApplication.activeModalWidget() is None:
            self._sync_in_background(due)

    def _sync_in_background(self, paths: list[str]):
        """Syncs these books while the user goes on working: nothing is
        locked, and changes made meanwhile are kept (see otb_sync). A
        question about a book waits for a sync by hand."""
        self._flush_note()
        self._sync_quiet = self._sync_background = True
        self._sync_lines, self._sync_problems = [], []
        self._set_sync_state("syncing")
        self._start_sync_job(SyncJob(self._google_token(), self._sync_state_dir(),
                                     [(path, os.path.basename(path)) for path in paths]))

    def _background_sync_done(self, outcome: dict):
        self._sync_background = False
        if outcome.get("signed_out"):
            _settings().setValue("google_refresh_token", "")  # sign in again next time
        self._show_sync_outcome(outcome)
        self._watch_book()  # what came from the other devices
        then, self._after_sync = self._after_sync, None
        if then is not None:
            then()

    def _show_sync_outcome(self, outcome: dict):
        """The sync mark after a sync."""
        if not self._google_token():  # withdrawn, or signed out meanwhile
            self._set_sync_state(None)
        elif outcome.get("offline"):
            self._set_sync_state("offline")
        elif self._sync_problems or self._auto_sync.waiting(self._synced_books()):
            self._set_sync_state("problem")
        elif self._auto_sync.unsynced(self._synced_books()):
            self._set_sync_state("unsynced")
        else:
            self._set_sync_state("synced")

    def sync_on_exit(self) -> bool:
        """After the window closed: sends what changed since the last sync,
        for EXIT_SYNC_S at most (the rest goes at the next start). False if
        a sync is still at work then."""
        end = time.monotonic() + EXIT_SYNC_S
        if self._sync_thread is not None:
            self._sync_thread.join(EXIT_SYNC_S)
            if self._sync_thread.is_alive():
                return False
        if self._sync_state in (None, "offline") or not self._google_token():
            return True
        books = self._auto_sync.to_send(self._synced_books())
        if not books:
            return True
        job = SyncJob(self._google_token(), self._sync_state_dir(), [(p, os.path.basename(p)) for p in books])
        thread = threading.Thread(target=job.run, daemon=True)
        thread.start()
        thread.join(max(0.0, end - time.monotonic()))
        self._sync_job = job  # kept while the thread may use it
        return not thread.is_alive()

    def _sync_books(self, quiet: bool = False):
        """Syncs the White and the Black book with Google Drive in a
        background thread (the window must not freeze while Google answers),
        with a small dialog meanwhile; then shows what happened. Not signed
        in yet: signs in first. quiet (at startup): only if signed in, no
        dialogs; the window is locked meanwhile, and the status bar tells
        the outcome (a question about a book waits for a sync by hand)."""
        if self._sync_state == "syncing":
            if self._sync_background and not quiet:
                self._after_sync = self._sync_books  # by hand: with its questions and messages
            return
        if not self._google_token():
            if quiet or not self._google_drive_dialog():
                self._set_sync_state(None)
                return
            if not self._have_moves():  # a new computer: nothing to sync, but maybe books to fetch
                self._open_from_drive(offered=True)
                return
        self._flush_note()  # the note being written goes along
        books = [(path, os.path.basename(path)) for path in self._synced_books()]
        if not books:
            if not quiet:
                self.status_label.setText("No books to sync")
            return
        self._sync_quiet = quiet
        if self.mode in TRAIN_MODES:
            self._stop_training()
        state_dir = self._sync_state_dir()
        self._set_sync_state("syncing")
        # no moves are added to a book while it is being merged: a modal
        # dialog, or (quiet) the window locked
        self._sync_dialog = QProgressDialog("Connecting to Google Drive…", None, 0, 0, self)
        self._sync_dialog.setWindowTitle("Sync Books")
        self._sync_dialog.setWindowModality(Qt.WindowModality.WindowModal)
        self._sync_dialog.setMinimumDuration(0)
        if quiet:
            self._sync_dialog.cancel()  # never shown
            self.centralWidget().setEnabled(False)
            self.menuBar().setEnabled(False)
        else:
            self._sync_dialog.show()
        self._sync_lines: list[str] = []
        self._sync_problems: list[str] = []
        self._start_sync_job(SyncJob(self._google_token(), state_dir, books))

    def _start_sync_job(self, job: "SyncJob"):
        self._sync_job = job  # kept: its signals must outlive the thread's start
        if not self._sync_background:
            job.progress.connect(self._sync_dialog.setLabelText)
        job.done.connect(self._sync_job_done)
        self._sync_thread = threading.Thread(target=job.run, daemon=True)
        self._sync_thread.start()

    def _sync_job_done(self, outcome: dict):
        self._sync_lines += outcome["lines"]
        self._sync_problems += outcome["problems"]
        for line in outcome["lines"] + outcome["problems"]:
            diagnostics.log(f"Sync: {line}")
        for path, stamp in outcome["synced"]:
            self._auto_sync.done(path, stamp)
        if outcome["problems"]:
            self._auto_sync.failed(bool(outcome.get("offline")))
        question = outcome.get("decide")
        if question is not None:  # the user decides, then the sync goes on from that book
            job = self._sync_job
            remaining = job.books[outcome["index"]:]
            if self._sync_quiet:  # asked when syncing by hand
                choice = None
                self._auto_sync.asking(remaining[0][0])
                self._sync_problems.append(f"{question.reason} Sync by hand to choose.")
            else:
                self._sync_dialog.hide()
                choice = self._ask_sync_decision(question)
                if choice is None:
                    self._auto_sync.asking(remaining[0][0])
                    self._sync_lines.append(f"{remaining[0][1]}: skipped")
            if choice is None:
                remaining = remaining[1:]
            if remaining:
                if not self._sync_quiet:
                    self._sync_dialog.show()
                self._start_sync_job(SyncJob(job.token, job.state_dir, remaining, choice))
                return
        if self._sync_background:
            self._background_sync_done(outcome)
            return
        self._sync_dialog.close()
        self.centralWidget().setEnabled(True)
        self.menuBar().setEnabled(True)
        if outcome.get("signed_out"):
            _settings().setValue("google_refresh_token", "")  # sign in again next time
        if self._sync_lines:
            self._load_book(self.book.path)  # the open book as merged
            self._rebuild_board()
            self.refresh()
        if self.mode in TRAIN_MODES:  # as it is now: the mode may have changed during the sync
            self._start_training()
        self._show_sync_outcome(outcome)
        if self._sync_problems and not self._sync_quiet:
            QMessageBox.warning(self, "Sync Books", "\n".join(self._sync_lines + self._sync_problems))

    def _book_folder_dialog(self):
        dialog = BookFolderDialog(self._book_folder(), self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.folder != self._book_folder():
            _settings().setValue("book_folder", dialog.folder)

    def _load_book_dialog(self, side: str):
        """File > Open White / Black Book: a book file becomes the book of that side."""
        path, _ = QFileDialog.getOpenFileName(
            self, f"Open {side} Book", self._book_folder(),
            f"Books (*.bin *{PACKAGE_EXTENSION});;Polyglot books (*.bin);;"
            f"Books with notes (*{PACKAGE_EXTENSION});;All files (*)",
        )
        if not path:
            return
        if path.lower().endswith(PACKAGE_EXTENSION):
            path = self._unpack_package(path, f"Open {side} Book")
            if path is None:
                return
        other = "Black" if side == "White" else "White"
        try:
            color = Book.open(path).color
        except OSError as error:
            QMessageBox.warning(self, f"Open {side} Book", f"Could not open {path}:\n{error}")
            return
        if color == other:
            reply = QMessageBox.question(
                self,
                f"Open {side} Book",
                f"{os.path.basename(path)} is marked as a {other} repertoire.\nOpen it as your {side} book anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        self._activate_book(side, path)

    def _unpack_package(self, package: str, title: str) -> str | None:
        """Unpacks an .otb file (book and notes) into the book folder and
        returns the book's path; None if it can't be read or the user keeps
        the book already there."""
        try:
            manifest, _, _ = read_package(package)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, title, f"Could not open {os.path.basename(package)}:\n{error}")
            return None
        name = os.path.basename(str(manifest.get("name") or ""))
        name = re.sub(r'[/\\:*?"<>|]', "_", name).strip(". ")
        if not name:
            name = os.path.splitext(os.path.basename(package))[0]
        if not name.lower().endswith(".bin"):
            name += ".bin"
        target = os.path.join(self._book_folder(), name)
        if os.path.exists(target):
            reply = QMessageBox.question(
                self, title,
                f"There is already a book {name} in {self._book_folder()}.\n"
                "Replace it, and its notes, with the book from the package?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return None
        if os.path.abspath(target) == os.path.abspath(self.book.path):
            self._flush_note()
        try:
            unpack_package(package, target)
            self._trained_lines(target).clear()
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, title, f"Could not unpack {os.path.basename(package)}:\n{error}")
            return None
        return target

    def _export_package_dialog(self):
        """File > Export Book with Notes: the open book and its notes as one
        .otb file, to pass the book on without losing the notes."""
        self._flush_note()
        base = os.path.splitext(os.path.basename(self.book.path))[0]
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Book with Notes", os.path.join(self._book_folder(), base + PACKAGE_EXTENSION),
            f"Books with notes (*{PACKAGE_EXTENSION})",
        )
        if not path:
            return
        if not path.lower().endswith(PACKAGE_EXTENSION):
            path += PACKAGE_EXTENSION
        try:
            self.book.export_package(path)
        except OSError as error:
            QMessageBox.warning(self, "Export Book with Notes", f"Could not write {path}:\n{error}")
            return
        self.status_label.setText(f"Exported to {os.path.basename(path)}")

    # --- notes ----------------------------------------------------------

    def _show_note(self):
        """The note box follows the board: a pending edit goes to the
        position it was written for, then the board's note is shown. The same
        in every mode, and in every mode it can be written."""
        if self._note_board is not None and self._note_board == self.board:
            return  # same position: keep the cursor where it is
        self._flush_note()
        self._note_board = self.board.copy(stack=False)
        self._note_loading = True
        self.note_edit.setPlainText(self.book.note(self.board))
        self._note_loading = False

    def _note_edited(self):
        if not self._note_loading:
            self._note_timer.start()

    def _flush_note(self):
        """Writes an edit still waiting for its timer."""
        if self._note_timer.isActive():
            self._note_timer.stop()
            self._save_note()

    def _save_note(self):
        if self._note_board is None:
            return
        try:
            self.book.set_note(self._note_board, self.note_edit.toPlainText())
        except OSError as error:
            QMessageBox.warning(self, "Notes", f"Could not save the note:\n{error}")

    def _warn_notes_problem(self):
        if self.book.notes_problem:
            QMessageBox.warning(self, "Notes", self.book.notes_problem)

    def _reset_training(self):
        """File > Reset Training Progress: every move of the open book back
        to no mastery, as in the Android app."""
        reply = QMessageBox.question(
            self,
            "Reset Training Progress",
            f"Forget what train mode learned about {os.path.basename(self.book.path)}?\n"
            "Every move goes back to not known yet, and the training round starts anew.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            self.book.reset_mastery()
            self._trained_lines(self.book.path).clear()
        except OSError as error:
            QMessageBox.warning(self, "Reset Training Progress", f"Could not write {self.book.path}:\n{error}")
            return
        self.refresh()
        if self.training is not None:
            self.goto_ply(self._train_start)

    def _book_color_dialog(self):
        """Asks which side the book is a repertoire for and stores the answer
        in the book file (see COLOR_MARKER_MAGIC)."""
        box = QMessageBox(self)
        box.setWindowTitle("Book Color")
        box.setIcon(QMessageBox.Icon.Question)
        if self.book.color is None:
            box.setText("This book has no repertoire color yet.")
        else:
            box.setText(f"This book is marked as a {self.book.color} repertoire.")
        box.setInformativeText(
            "Is it a repertoire for White, for Black or for both colors?\n"
            "The answer is saved as a marker in the book file."
        )
        buttons = {box.addButton(name, QMessageBox.ButtonRole.AcceptRole): name for name in BOOK_COLORS.values()}
        box.addButton("Not now", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        color = buttons.get(box.clickedButton())
        if color is None or color == self.book.color:
            return
        try:
            self.book.set_color(color)
        except OSError as error:
            QMessageBox.warning(self, "Book Color", f"Could not write {self.book.path}:\n{error}")
            return
        self._orient_board_to_book()
        self._update_status()

    def _new_book_dialog(self, color: str | None = None) -> bool:
        """Creates an empty book and makes it the current one. color: the
        book must have this color (not offered for choice). Returns False if
        cancelled."""
        dialog = NewBookDialog(self._book_folder(), color, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        if dialog.folder != self._book_folder():
            _settings().setValue("book_folder", dialog.folder)
        path, color = dialog.path(), dialog.color()
        if os.path.exists(path):
            reply = QMessageBox.question(
                self,
                "New Book",
                f"{os.path.basename(path)} already exists.\nReplace it with an empty book?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return False
        self._flush_note()  # into the open book, before a new one may replace its file
        self._note_board = None
        try:
            Book.create(path, color)
            self._trained_lines(path).clear()
        except OSError as error:
            QMessageBox.warning(self, "New Book", f"Could not create {path}:\n{error}")
            return False
        # the book of its color; a book for both colors or none replaces the open one
        self._activate_book(color if color in ("White", "Black") else self.book_side, path)
        return True

    def _confirm_color_mismatch(self, color: str) -> bool:
        """The book is a one-color repertoire and the import would add games
        of another color: offers a new book for them instead. Returns False
        if the import is to be dropped."""
        box = QMessageBox(self)
        box.setWindowTitle("Import PGN")
        box.setIcon(QMessageBox.Icon.Warning)
        games = "games of both colors" if color == "Both" else f"{color} games"
        box.setText(f"This is a {self.book.color} book.")
        box.setInformativeText(
            f"Importing {games} mixes both colors in one book.\n"
            f"Create a new {color} book for them instead?"
        )
        new_button = box.addButton("Create new book…", QMessageBox.ButtonRole.AcceptRole)
        anyway_button = box.addButton("Import anyway", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(new_button)
        box.exec()
        if box.clickedButton() == new_button:
            return self._new_book_dialog(color)
        if box.clickedButton() == anyway_button:
            self.book.color = "Both"  # written with the import; keeps the marker truthful
            return True
        return False

    def _import_pgn_dialog(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import PGN", "", "PGN files (*.pgn);;All files (*)"
        )
        if not path:
            return
        try:
            dialog = ImportPgnDialog(scan_pgn_players(path), self.book.color, self)
        except OSError as error:
            QMessageBox.warning(self, "Import failed", str(error))
            return
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        players, color = dialog.players(), dialog.color()
        if players and self.book.color in ("White", "Black") and color != self.book.color:
            if not self._confirm_color_mismatch(color):
                return

        progress = self._make_progress("Importing PGN…", cancellable=True)

        def report(fraction: float, game_count: int) -> bool:
            progress.setValue(int(fraction * 1000))
            progress.setLabelText(f"Importing PGN… {game_count} games")
            QApplication.processEvents()
            return not progress.wasCanceled()

        try:
            result = self.book.import_pgn(path, report, players, color)
        except Exception as exc:  # noqa: BLE001
            progress.close()
            self._load_book(self.book.path)  # drop the partial in-memory import
            QMessageBox.warning(self, "Import failed", str(exc))
            return
        if result is None:  # cancelled: nothing was saved, restore the book
            progress.close()
            self._load_book(self.book.path)
            return
        imported, game_count, move_count = result
        progress.setLabelText("Updating view…")
        QApplication.processEvents()
        self.refresh()
        progress.close()
        QMessageBox.information(
            self,
            "Import complete",
            f"Imported {imported} of {game_count} game(s) from the PGN file, "
            f"adding/updating {move_count} move(s) in the book.",
        )

    def _make_progress(self, label: str, cancellable: bool) -> QProgressDialog:
        """Window-modal progress dialog: keeps the UI responsive (no "not
        responding") while blocking clicks that would change the book."""
        progress = QProgressDialog(label, "Cancel" if cancellable else None, 0, 1000, self)
        if not cancellable:
            progress.setCancelButton(None)
        progress.setWindowTitle(" ")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(300)
        return progress

    def _load_book(self, path: str):
        progress = self._make_progress(f"Opening {os.path.basename(path)}…", cancellable=False)

        def report(fraction: float):
            progress.setValue(int(fraction * 1000))
            QApplication.processEvents()

        if hasattr(self, "note_edit"):
            self._flush_note()  # into the book it was written for
            self._note_board = None
        self.book = Book.open(path, report)
        progress.close()
        diagnostics.log(f"Book {path}: {len(self.book.entries)} moves, color {self.book.color}, "
                        f"{len(self.book.notes)} notes, {self.book.notes_problem or 'no problem'}")
        if self.book.notes_problem:
            QTimer.singleShot(0, self._warn_notes_problem)  # after the window is up

    def _search_fen(self, fen: str) -> str:
        """FenSearchDialog callback: jumps the board to the position if the
        book contains it and returns the message to show."""
        try:
            target = chess.Board(fen)
        except ValueError as exc:
            return f"Invalid FEN: {exc}"
        moves = self.book.path_to(chess.polyglot.zobrist_hash(target))
        if moves is None:
            return "Position not found in the book."
        self._load_line(moves)
        if not moves:
            return "Found: this is the starting position."
        return f"Found. Path to this position:\n\n{chess.Board().variation_san(moves)}"

    def goto_start(self):
        self.goto_ply(0)

    def step_back(self):
        if self.ply > 0:
            self.goto_ply(self.ply - 1)

    def goto_ply(self, ply: int):
        self.ply = max(0, min(ply, len(self.game_moves)))
        self._rebuild_board()
        self.refresh()
        if self.mode in TRAIN_MODES and not self._autoplay_timer.isActive():
            self._start_training()  # train mode: the training starts anew from here

    def goto_end(self):
        self.goto_ply(len(self.game_moves))

    def step_forward(self):
        if self.ply < len(self.game_moves):
            self.goto_ply(self.ply + 1)

    # --- train mode ---------------------------------------------------
    #
    # As in the Android app: the user plays the side of the open book from
    # memory, OTB the other side. The rules (right or wrong, mastery, the
    # other side's choice, the end of a line) are in otb_core.TrainingSession;
    # here they are shown and timed.

    def _start_training(self):
        """Starts training in the position on the board."""
        self._train_run += 1
        self._stop_autoplay()
        self._train_start = self.ply
        self._your_turn = False
        self._train_busy = False
        self._hint_moves = []
        self.board_widget.set_hint_arrows([])
        self._show_hint_lit(False)
        self.board_widget.set_mark(None)
        user = chess.WHITE if self.book_side == "White" else chess.BLACK
        self.training = TrainingSession(self.book, user, self.board, star_only=self.mode == "STAR",
                                        trained_lines=self._trained_lines(self.book.path))
        self.refresh()  # board colors, status bar, score sheet without the moves ahead
        self._train_step()

    @staticmethod
    def _trained_lines(book_path: str) -> TrainedLines:
        """The training round of the book at that path, kept on this computer."""
        name = hashlib.sha256(os.path.abspath(book_path).encode()).hexdigest()[:16]
        return TrainedLines(os.path.join(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation),
            "rounds", f"{name}.json"))

    def _new_round(self):
        """All lines are trained: the same lines again."""
        if self.training is None:
            return
        self.training.new_round()
        self._train_step()

    def _stop_training(self):
        self._train_run += 1
        self.training = None
        self._your_turn = False
        self._train_busy = False
        self._hint_moves = []
        self.board_widget.set_hint_arrows([])
        self._show_hint_lit(False)
        self.board_widget.set_mark(None)
        self._rebuild_board()  # a wrong move may be on show

    def _train_later(self, ms: int, step):
        """Runs `step` after `ms`, unless the training was started anew or left meanwhile."""
        run = self._train_run
        QTimer.singleShot(ms, lambda: step() if run == self._train_run and self.training is not None else None)

    def _train_on(self, ms: int, step):
        """As _train_later, for a step to another position: it waits while the
        user writes a note on this one."""
        self._train_later(ms, lambda: self._train_on(300, step) if self.note_edit.hasFocus() else step())

    def _set_train_text(self, text: str):
        self.train_label.setText(text)
        self.btn_hint.setEnabled(self._your_turn)
        session = self.training
        self.round_progress.show_round(session.trained, session.lines)
        done = session.round_done and self.ply == self._train_start
        self.btn_new_round.setVisible(done)
        self.btn_hint.setVisible(not done)

    def _train_step(self):
        """The next step of the line, as the core decides: the user's turn,
        the other side's move, or the end of the line."""
        session = self.training
        if session.is_complete():
            self._your_turn = False
            if self.ply == self._train_start:
                if session.round_done:
                    self._set_train_text("The line is trained" if session.lines == 1
                                         else f"All {session.lines} lines trained")
                elif session.star_only and not self.book.has_stars():
                    self._set_train_text("No star lines yet: right-click a book move and choose ★-move")
                elif session.star_only:
                    self._set_train_text("No star lines from here")
                else:
                    self._set_train_text("No book moves from here")
            else:
                self._set_train_text("Line complete" + (
                    "\nIt comes again" if not session.clean
                    else "\nOthers go on here" if session.joined else ""))
                self._train_on(1600, self._restart_line)
            return
        self._your_turn = session.user_to_move()
        self._set_train_text("Your move" if self._your_turn else "")
        if not self._your_turn:
            self._train_on(400, self._opponent_move)

    def _opponent_move(self):
        move = self.training.opponent_move()
        if move is not None:
            self._append_move(move)
        self._train_step()

    def _restart_line(self):
        """After a complete line: back to where the training started, for the next line."""
        self.training.restart()
        self.game_moves = self.game_moves[: self._train_start]
        self.ply = self._train_start
        self._rebuild_board()
        self.refresh()
        self._train_step()

    def _train_move(self, move: chess.Move):
        """A move of the user, checked by the core: right (it is played, a
        green tick, then the other side answers) or wrong (it is shown with
        a red cross, then taken back). A right move whose lines are all
        trained is taken back too: the other book move is asked."""
        if not self._your_turn or self._train_busy:
            self.board_widget.redraw()  # not the user's turn: the piece goes back
            return
        right = self.training.answer(move)
        self._hint_moves = []
        self.board_widget.set_hint_arrows([])
        self._show_hint_lit(False)
        self._train_busy = True
        other = right and self.training.other_move
        if right and not other:
            self._your_turn = False
            self._set_train_text("")
            self._append_move(move)
            self.board_widget.set_mark((move.to_square, True))
            if self.training.found_star:
                self.board_widget.flash_star()

            def done():
                self.board_widget.set_mark(None)
                self._train_busy = False
                self._train_step()

            self._train_later(800, done)
            return
        self.board = self.board.copy()
        self.board.push(move)
        self.board_widget.animate_to_position()
        self.board_widget.redraw()
        self.board_widget.set_mark((move.to_square, other))
        if other:  # right, but every line after it is trained: it is taken back too
            self._set_train_text("Right! Now your other move")

        def back():
            self.board_widget.set_mark(None)
            self._rebuild_board()
            self.refresh()
            self._train_busy = False

        self._train_later(1000 if other else 600, back)

    def _toggle_hint(self):
        """The Hint button (H): lime arrows for the user's book moves; the
        core counts asking once against the mastery."""
        if self.mode not in TRAIN_MODES or not self._your_turn or self._train_busy:
            return
        if self._hint_moves:
            self._hint_moves = []
        else:
            self._hint_moves = self.training.hint()
        self.board_widget.set_hint_arrows([(m.from_square, m.to_square) for m in self._hint_moves])
        self._show_hint_lit(bool(self._hint_moves))

    def _show_hint_lit(self, lit: bool):
        """The Hint button glows lime while the hint is shown, as in the Android app."""
        self.btn_hint.setIcon(_hint_icon(NAV_ICON_SIZE, lit))

    def _rebuild_board(self):
        self.board = chess.Board()
        for move in self.game_moves[: self.ply]:
            self.board.push(move)

    def _on_engine_toggle_changed(self, checked: bool):
        if checked:
            self._start_engine()
        else:
            self._stop_engine()

    def _sync_engine_toggle(self):
        if self.engine_toggle.isChecked() != self.engine_active:
            self.engine_toggle.blockSignals(True)
            self.engine_toggle.setChecked(self.engine_active)
            self.engine_toggle.blockSignals(False)

    def _start_engine(self):
        if self.engine_worker is None:
            path = self._engine_path()
            if path is None:
                # No Stockfish (e.g. running from source without one): switch
                # back off and explain, whatever turned the switch on.
                self._update_engine_availability()
                self._sync_engine_toggle()
                self._explain_no_engine()
                return

            diagnostics.log(f"Engine: {path}")
            self.engine_worker = EngineWorker(path)
            self.engine_worker.moves_found.connect(self._on_engine_moves)
            self.engine_worker.evaluation_updated.connect(self._on_engine_evaluation)
            self.engine_worker.error.connect(self._on_engine_error)

        self.engine_active = True
        self._sync_engine_toggle()
        self._analyse_board()

    def _analyse_board(self):
        self.engine_worker.lines = max(1, self.engine_lines)  # the evaluation needs one
        self.engine_worker.seconds = self.engine_seconds
        self.engine_worker.start(self.board)

    def _set_engine_lines(self, lines: int):
        self.engine_lines = lines
        _settings().setValue("engine_lines", lines)
        self._engine_settings_changed()

    def _set_engine_seconds(self, seconds: int):
        self.engine_seconds = seconds
        _settings().setValue("engine_seconds", seconds)
        self._engine_settings_changed()

    def _engine_settings_changed(self):
        """The position on the board is searched anew, with the new setting."""
        if self.engine_active and self.engine_worker is not None:
            self.board_widget.set_engine_arrows([])
            self._engine_move = None
            self._analyse_board()

    def _stop_engine(self):
        self.engine_active = False
        self._sync_engine_toggle()
        if self.engine_worker is not None:
            try:
                self.engine_worker.moves_found.disconnect(self._on_engine_moves)
                self.engine_worker.evaluation_updated.disconnect(self._on_engine_evaluation)
            except (TypeError, RuntimeError):
                pass
            self.engine_worker.stop()
            self.engine_worker = None

        self.board_widget.set_engine_arrows([])
        self.refresh()

    def _on_engine_moves(self, board: chess.Board, moves: list[tuple[chess.Move, float]]):
        if self.engine_active and board == self.board:
            self._engine_move = moves[0][0]
            if self.engine_lines == 0:
                return
            scales = engine_arrow_scales([chances for _move, chances in moves])
            self.board_widget.set_engine_arrows(
                [(move.from_square, move.to_square, scale) for (move, _), scale in zip(moves, scales)])

    def _on_engine_evaluation(self, board: chess.Board, text: str):
        if self.engine_active and board == self.board:
            self.eval_field.set_evaluation(text)

    def _play_engine_move(self):
        """The evaluation field: plays the engine's best move (the blue
        arrow), as if the user had made it on the board."""
        if self._engine_move is not None:
            self.play_move(self._engine_move)

    def _on_engine_error(self, message: str):
        diagnostics.log(f"Engine error: {message}")
        self._stop_engine()
        QMessageBox.warning(self, "Engine error", message)

    def _save_session(self):
        """The line, move shown, mode and board side, for the next start (as in the Android app)."""
        _settings().setValue(
            "session",
            json.dumps({
                "book": self.book_side,
                "line": [move.uci() for move in self.game_moves],
                "ply": self.ply,
                **({"train_start": self._train_start} if self.mode in TRAIN_MODES else {}),
                "mode": self.mode,
                "white_down": self.board_widget.orientation == chess.WHITE,
            }),
        )

    def _restore_session(self):
        """The screen as it was left, if that was with the book now open. A
        training begins again where it was started, not at the move it was
        left at: else only the lines from there would be trained."""
        try:
            stored = _settings().value("session", "", type=str)
            diagnostics.log(f"Back to where OTB was left: {stored}")
            session = json.loads(stored or "null")
            if not session or session.get("book") != self.book_side:
                return
            board = chess.Board()
            moves = []
            for uci in session["line"][:session.get("train_start")]:
                move = chess.Move.from_uci(uci)
                if move not in board.legal_moves:
                    break
                board.push(move)
                moves.append(move)
            self.game_moves = moves
            self.ply = max(0, min(int(session["ply"]), len(moves)))
            self._rebuild_board()
            self.board_widget.orientation = chess.WHITE if session.get("white_down", True) else chess.BLACK
            self.refresh()
            if session.get("mode") in MODES:
                self._set_mode(session["mode"])
        except (ValueError, KeyError, TypeError):
            _settings().remove("session")  # unreadable: start afresh

    def _apply_theme(self):
        """The app in greens, the same in light and dark mode: a very dark
        green around the board, in the menu bar, the menus and the dialogs,
        a lighter one for the lists, the note box and text fields, light
        text; the buttons and fields anthracite (see FlatButton,
        StatusField). The About box stays black."""
        Role, Group = QPalette.ColorRole, QPalette.ColorGroup
        text = QColor("#e6e6e6")
        colors = {
            Role.Window: GREEN_BACKGROUND, Role.Base: GREEN_PANEL, Role.AlternateBase: GREEN_PANEL,
            Role.Button: GREEN_PANEL, Role.WindowText: text, Role.Text: text, Role.ButtonText: BUTTON_SYMBOL_COLOR,
            Role.BrightText: QColor("#ffffff"), Role.PlaceholderText: QColor("#8a958d"),
            Role.HighlightedText: QColor("#ffffff"), Role.ToolTipBase: GREEN_PANEL, Role.ToolTipText: text,
            # the style's own lines and bevels
            Role.Light: QColor("#2a4a35"), Role.Midlight: QColor("#1f3a28"), Role.Mid: QColor("#142a1c"),
            Role.Dark: QColor("#0a150e"), Role.Shadow: QColor("#000000"),
        }
        disabled = QColor("#6f7a72")

        def themed(palette: QPalette) -> QPalette:
            palette = QPalette(palette)
            for role, color in colors.items():
                palette.setColor(role, color)
            for role in (Role.WindowText, Role.Text, Role.ButtonText):
                palette.setColor(Group.Disabled, role, disabled)
            return palette

        if not isinstance(QApplication.style(), OtbStyle):  # dialog buttons as the main ones
            QApplication.setStyle(OtbStyle())
        # the whole app: the main window, its dialogs and message boxes
        palette = themed(QApplication.palette())
        if palette != QApplication.palette():  # no PaletteChange loop
            QApplication.setPalette(palette)
        # every menu (the menu bar's, context menus) all in the menu bar's green
        menu = QPalette(palette)
        for role in (Role.Base, Role.Button):
            menu.setColor(role, GREEN_BACKGROUND)
        if QApplication.palette("QMenu") != menu:
            QApplication.setPalette(menu, "QMenu")

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange):
            self._apply_theme()  # the system's light/dark switch must not undo it

    def closeEvent(self, event):
        self._flush_note()
        self._save_session()
        if not (self.isMaximized() or self.isFullScreen()):
            _settings().setValue("window_size", self.size())
        if self.engine_worker is not None:
            self.engine_worker.quit_engine()
        super().closeEvent(event)

    def play_move(self, move: chess.Move):
        if self.mode in TRAIN_MODES:
            self._train_move(move)
            return
        if self.mode == "BUILD":
            self.book.add_played_move(self.board, move)
        self._append_move(move)

    def _append_move(self, move: chess.Move):
        """Makes a move the next one of the line: if it already is, the rest
        of the line stays, otherwise the line continues with it."""
        if self.ply < len(self.game_moves) and move == self.game_moves[self.ply]:
            self.ply += 1
        else:
            self.game_moves = self.game_moves[: self.ply] + [move]
            self.ply += 1
        self._rebuild_board()
        self.refresh()

    def _on_item_clicked(self, item: QListWidgetItem):
        entry: BookEntry = item.data(Qt.ItemDataRole.UserRole)
        move = decode_move(self.board, entry)
        if move is not None:
            self.play_move(move)

    def _show_opening(self, board: chess.Board):
        """The status bar's opening name: of the line leading to board."""
        opening = self.opening_names.of_line(board) if self.opening_names else None
        self.opening_label.set_full_text(f"{opening[1]} ({opening[0]})" if opening else "")

    def _on_item_hover_changed(self, item: QListWidgetItem | None):
        if item is None:
            self.board_widget.set_hover_arrow(None)
            self._show_opening(self.board)
            return
        entry: BookEntry = item.data(Qt.ItemDataRole.UserRole)
        move = decode_move(self.board, entry)
        self.board_widget.set_hover_arrow((move.from_square, move.to_square) if move is not None else None)
        # the opening the hovered book move leads to
        after = self.board.copy()
        if move is not None:
            after.push(move)
        self._show_opening(after)

    def _show_transpositions(self, ply: int):
        """The Transpositions dialog for the position after move `ply` of
        the current line."""
        current = self.game_moves[:ply]
        board = chess.Board()
        for move in current:
            board.push(move)
        move_lists, truncated = self.book.lines_to(chess.polyglot.zobrist_hash(board))
        lines = sorted(((chess.Board().variation_san(moves), moves) for moves in move_lists), key=lambda line: line[0])
        TranspositionsDialog(lines, truncated, self._load_line, self, current).exec()

    def _on_line_context_menu(self, pos):
        index = self.line_table.indexAt(pos)
        if not index.isValid() or self.line_table.item(index.row(), index.column()) is None:
            return
        ply = index.row() * 2 + index.column() + 1
        moves = self.game_moves[:ply]
        menu = QMenu(self)
        transpositions_action = None
        if self.line_table.item(index.row(), index.column()).data(LineTable.TRANSPOSITION_ROLE):
            transpositions_action = menu.addAction("Transpositions")
            menu.setDefaultAction(transpositions_action)  # bold: what the mark is about
            menu.addSeparator()
        save_action = None
        if self.mode not in TRAIN_MODES:
            count = len(set(self.book.missing_moves(moves).values()))
            new = f" ({count} new move{'s' if count > 1 else ''})" if count else ""
            save_action = menu.addAction(f"Save line to book up to here{new}")
            save_action.setEnabled(count > 0)  # grey: every move is in the book
            menu.addSeparator()
        play_action = menu.addAction("Autoplay from here")
        menu.addSeparator()
        copy_fen_action = menu.addAction("Copy FEN")
        copy_pgn_action = menu.addAction("Copy PGN")
        chosen = menu.exec(self.line_table.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen == transpositions_action:
            self._show_transpositions(ply)
        elif chosen == save_action:
            self._ask_save_line(moves, count)
        elif chosen == play_action:
            self._start_autoplay(ply)
        elif chosen == copy_fen_action:
            board = chess.Board()
            for move in moves:
                board.push(move)
            _copy_text(board.fen(), self, self.line_table.viewport().mapToGlobal(pos))
        elif chosen == copy_pgn_action:
            # '*' = PGN result terminator (unknown), as in the Transpositions dialog
            _copy_text(f"{chess.Board().variation_san(moves)} *\n", self, self.line_table.viewport().mapToGlobal(pos))

    def _ask_save_line(self, moves: list[chess.Move], count: int):
        """The question before saving, as in the Android app."""
        reply = QMessageBox.question(
            self,
            "Saving Line",
            f"Save {count} new move{'s' if count > 1 else ''} to book.\n\nAre you sure?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._save_line(moves)

    def _save_line(self, moves: list[chess.Move]):
        """Saves the moves that are not in the book yet, in View mode too,
        and offers to undo it."""
        try:
            added = self.book.add_line(moves)
        except OSError as e:
            QMessageBox.warning(self, "Save Line", f"Could not save the book:\n{e}")
            return
        self._dismiss_undo()
        if added:
            diagnostics.log(f"Line saved: {len(added)} new moves")
            self._undo_state = (self.book, len(self.book.entries))
            name = os.path.splitext(os.path.basename(self.book.path))[0]
            lists = QRect(self.line_table.mapTo(self, QPoint(0, 0)),
                          self.move_list.mapTo(self, self.move_list.rect().bottomRight()))
            self._undo_note = UndoNote(
                self, f"{len(added)} move{'s' if len(added) > 1 else ''} saved to {name}",
                lambda: self._undo_save_line(added), lists)
        self.refresh()

    def _undo_save_line(self, added: list[BookEntry]):
        self.book.take_outside_changes()
        if self._undo_fits():
            try:
                self.book.delete(added)
                diagnostics.log(f"Line taken out again: {len(added)} moves")
            except OSError as e:
                QMessageBox.warning(self, "Undo", f"Could not save the book:\n{e}")
        self._dismiss_undo()
        self.refresh()

    def _undo_fits(self) -> bool:
        """Whether the saved line can still be taken out: the same book, and
        no moves came or went since (they could follow the line's moves)."""
        book, count = self._undo_state
        return book is self.book and count == len(book.entries) and self.mode not in TRAIN_MODES

    def _dismiss_undo(self):
        if self._undo_note is not None:
            try:
                self._undo_note.dismiss()
            except RuntimeError:  # its time was up: Qt has deleted it
                pass
            self._undo_note = None

    def _set_animation_speed(self, speed: str):
        self.board_widget.set_animation_speed(speed)
        _settings().setValue("animation_speed", speed)

    def _set_coordinates(self, mode: str):
        self.board_widget.set_coordinates(mode)
        _settings().setValue("coordinates", mode)

    def _set_play_speed(self, speed: str):
        self.play_speed = speed
        self._autoplay_timer.setInterval(PLAY_SPEEDS_MS[speed])  # also restarts a running playback at the new pace
        _settings().setValue("play_speed", speed)

    def _start_autoplay(self, ply: int):
        """Shows the position before move number `ply` of the current line,
        then plays the line move by move until its end. Any mouse click or
        key press stops it (and then does what it normally does)."""
        if self.mode in TRAIN_MODES:
            return  # the line would give the answers away
        self.goto_ply(ply - 1)
        self._autoplay_timer.start()
        QApplication.instance().installEventFilter(self)
        self._update_status()

    def _stop_autoplay(self):
        if self._autoplay_timer.isActive():
            self._autoplay_timer.stop()
            QApplication.instance().removeEventFilter(self)
            self._update_status()

    def _autoplay_step(self):
        self.goto_ply(self.ply + 1)
        if self.ply >= len(self.game_moves):
            self._stop_autoplay()

    def eventFilter(self, obj, event):
        # installed only while "Autoplay from here" runs
        # ShortcutOverride: keys bound to a shortcut (arrows, F, E) never arrive as KeyPress
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride):
            self._stop_autoplay()
        return super().eventFilter(obj, event)

    def _load_line(self, moves: list[chess.Move]):
        """Makes moves the current line and jumps to its end."""
        self.game_moves = list(moves)
        self.ply = len(self.game_moves)
        self._rebuild_board()
        self.refresh()

    def _on_context_menu(self, pos):
        item = self.move_list.itemAt(pos)
        if item is None:
            return
        entry: BookEntry = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        star_action = None
        if self.board.turn == (chess.WHITE if self.book_side == "White" else chess.BLACK):
            star_action = self._add_star_action(menu, entry)  # only the book's own moves get stars
        edit_weight_action = delete_action = None
        if self.mode == "BUILD":  # View mode: read-only, no editing actions
            if star_action is not None:
                menu.addSeparator()
            edit_weight_action = menu.addAction("Edit weight")
            delete_action = menu.addAction("Delete")
        if menu.isEmpty():
            return
        chosen = menu.exec(self.move_list.mapToGlobal(pos))
        if chosen is None:
            return
        if chosen == star_action:
            self._toggle_star(entry)
        elif chosen == edit_weight_action:
            self._edit_weight(entry)
        elif chosen == delete_action:
            self._delete_move(entry)

    def _add_star_action(self, menu: QMenu, entry: BookEntry) -> QAction:
        """The "★-move" switch of a book move: marks it, and every move after
        it, as a star line that train mode asks more often."""
        action = menu.addAction("★-move")
        action.setCheckable(True)
        action.setChecked(self.book.is_starred(entry))
        action.setToolTip("Important line: asked more often in Train mode")
        return action

    def _toggle_star(self, entry: BookEntry):
        try:
            self.book.set_starred(entry, not self.book.is_starred(entry))
        except OSError as e:
            QMessageBox.warning(self, "Star", f"Could not save the book:\n{e}")
        self.refresh()

    def _edit_weight(self, entry: BookEntry):
        weight, ok = QInputDialog.getInt(self, " ", "Weight:", entry.weight, 1, MAX_WEIGHT)
        if not ok or weight == entry.weight:
            return
        self.book.set_weight(entry, weight)
        self.refresh()

    def _delete_move(self, entry: BookEntry):
        move = decode_move(self.board, entry)
        if move is None:
            self.book.delete([entry])
            self.refresh()
            return

        doomed = self.book.moves_deleted_with(entry)
        following = len(doomed) - 1

        if following > 0:
            question = f"Delete this move and {following} following move(s) from the book?"
        else:
            question = "Delete this move from the book?"
        reply = QMessageBox.question(
            self,
            "Delete move",
            question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.book.delete(doomed)
        self.refresh()

    def refresh(self):
        status = self._status_line()
        if status != self._logged_status:
            self._logged_status = status
            diagnostics.log(status)
        if self._undo_note is not None and not self._undo_fits():
            self._dismiss_undo()
        self.board_widget.clear_selection()
        self.board_widget.animate_to_position()
        self.board_widget.set_hover_arrow(None)
        self.board_widget.set_engine_arrows([])
        # stale until the engine reports for the new position (it won't when the game is over)
        self._engine_move = None
        self.eval_field.set_evaluation("", keep_room=self.engine_active and not self.board.is_game_over())
        self._populate_move_list()
        self._update_line_table()
        self._show_note()
        self._update_status()
        self.board_widget.redraw()
        self.btn_start.setEnabled(self.ply > 0)
        self.btn_back.setEnabled(self.ply > 0)
        at_end = self.ply >= len(self.game_moves)
        self.btn_forward.setEnabled(not at_end)
        self.btn_end.setEnabled(not at_end)
        if self.engine_active and self.engine_worker is not None:
            self._analyse_board()

    def _populate_move_list(self):
        self.move_list.clear()
        self.move_list.reset_hover()
        on_star_line = self.book.line_starred(self.board)
        for entry, move in self.book.moves_at(self.board):
            label = f"{self.board.san(move)} ({entry.weight})"

            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            if self.book.is_starred(entry):
                item.setData(STAR_ROLE, "own")
            elif on_star_line:
                item.setData(STAR_ROLE, "line")
            item.setForeground(QBrush(_icon_color()))
            self.move_list.addItem(item)

    def _update_line_table(self):
        board = chess.Board()
        sans = []
        transposition_keys = self.book.transposition_keys()
        transposition_plies = set()
        # train mode: no moves ahead, they would give the answers away
        shown = self.game_moves[: self.ply] if self.mode in TRAIN_MODES else self.game_moves
        for ply, move in enumerate(shown, start=1):
            sans.append(board.san(move))
            board.push(move)
            if chess.polyglot.zobrist_hash(board) in transposition_keys:
                transposition_plies.add(ply)
        self.line_table.set_line(sans, self.ply, transposition_plies,
                                 self._train_start if self.training is not None else None,
                                 set(self.book.missing_moves(shown)))

    def _update_status(self):
        board = self.board
        if board.is_checkmate():
            msg = f"Checkmate — {'Black' if board.turn else 'White'} wins"
        elif board.is_stalemate():
            msg = "Stalemate"
        else:
            msg = "Check" if board.is_check() else ""
        if self._autoplay_timer.isActive():
            msg = "Playing — click to stop"
        self.status_label.setText(msg)
        self._show_opening(board)
        label, icon, _description, _dark, _light = MODES[self.mode]
        color = _mode_color(self.mode, self)
        self.mode_field.set_content(label, icon, color, tint=color, bold=True)
        self.book_field.set_side(self.book_side)
        self._update_book_tip()


class Watch(QObject):
    """What goes wrong while OTB runs, into the log: Python errors, also
    those nobody handles (without this, PyQt ends OTB at once), Qt's own
    messages, and a window that does not react."""

    BEAT_MS = 5000
    _failed = pyqtSignal()  # from any thread

    def __init__(self, app: QApplication):
        super().__init__(app)
        self.window: MainWindow | None = None
        self._asked = False  # once per run
        self._failed.connect(self._ask, Qt.ConnectionType.QueuedConnection)
        sys.excepthook = self._python_error
        threading.excepthook = lambda args: self._python_error(args.exc_type, args.exc_value, args.exc_traceback)
        sys.unraisablehook = lambda args: args.exc_value is not None and diagnostics.log_error(
            f"Ignored error in {args.object!r}", args.exc_value)
        qInstallMessageHandler(self._qt_message)
        self._beat = QTimer(self)
        self._beat.timeout.connect(diagnostics.still_running)
        self._beat.start(self.BEAT_MS)
        InputLog(self)

    def stop(self):
        self._beat.stop()
        qInstallMessageHandler(None)

    def _python_error(self, kind, error, trace):
        if issubclass(kind, KeyboardInterrupt):  # Ctrl+C in the terminal
            QApplication.quit()
            return
        if sys.stderr is not None:
            sys.__excepthook__(kind, error, trace)
        try:
            state = self.window._status_line() if self.window is not None else "starting"
        except Exception as problem:  # noqa: BLE001
            state = repr(problem)
        diagnostics.log_error("Error", error.with_traceback(trace), state)
        diagnostics.add_pending(f"{kind.__name__}: {error}")
        self._failed.emit()

    def _ask(self):
        """Right after an error: the state is still the one it happened in."""
        if self._asked or self.window is None or QApplication.activeModalWidget() is not None:
            return  # asked at the next start
        self._asked = True
        self.window.report_problem("It ran into an error.")

    @staticmethod
    def _qt_message(kind: QtMsgType, context, text: str):
        diagnostics.log(f"{kind.name} {context.category or ''}: {text}")
        if sys.stderr is not None:
            print(text, file=sys.stderr)


def main():
    book_path = sys.argv[1] if len(sys.argv) > 1 else None
    app = QApplication(sys.argv)
    app.setOrganizationName(APP_ORG)  # also selects the per-user data folder
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setDesktopFileName(_desktop_file_name())  # Linux taskbar: see _desktop_file_name
    # window/taskbar icon; shipped next to otb.py (PyInstaller: --add-data)
    icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "otb_icon.png")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))
    diagnostics.keep_secret(_settings().value("google_refresh_token", "", type=str))
    diagnostics.start(os.path.join(
        QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation), "logs"), APP_VERSION)
    if update.has_installer():
        update.clean_up()
    watch = Watch(app)
    _migrate_old_settings()
    window = watch.window = MainWindow(book_path)
    window.show()
    QTimer.singleShot(1500, window.offer_report)  # once the window is as it was
    code = app.exec()
    synced = window.sync_on_exit()
    watch.stop()
    diagnostics.finish()
    if window.update_installer:
        update.run_installer(window.update_installer)
    if not synced:
        _settings().sync()
        os._exit(code)  # Google doesn't answer: not waited for (files are written whole or not at all)
    sys.exit(code)


if __name__ == "__main__":
    main()