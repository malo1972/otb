// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// Stockfish 19, talked to over UCI. Same settings as the desktop app
// (otb.py: EngineWorker): 1 thread and a light hash; the user sets how many
// moves it reports and how long it thinks per position. The best moves (for
// the blue arrows) and the evaluation are passed on.
//
// The engine is Lichess' multistockfish package: Stockfish built into the
// app as a library (with a small embedded net), as Android requires.

import 'dart:async';
import 'dart:math' as math;

import 'package:dartchess/dartchess.dart';
import 'package:multistockfish/multistockfish.dart';

import 'diagnostics.dart';

/// A move the engine suggests; [chances]: from -1 (lost) to 1 (won), for the
/// side to move.
typedef EngineMove = ({NormalMove move, double chances});

/// How wide each move's arrow is compared with the best (first) move's: the
/// more of the winning chances a move gives away, the thinner; as Lichess
/// (github.com/lichess-org/mobile, lib/src/model/common/eval.dart, GPL-3.0:
/// computeBestMoveShapes).
List<double> engineArrowScales(List<EngineMove> moves) => [
  for (final loss in moves.map((m) => moves.first.chances - m.chances))
    loss > 0.3 ? 0.15 : math.min(1.0, 1 - 2.5 * loss),
];

/// From the engine's "score cp x" or "score mate x" (same source).
double winningChances(int value, {required bool mate}) {
  // "mate 0": the side to move is mated
  final centipawns = mate ? (21 - math.min(10, value.abs())) * 100 * (value > 0 ? 1 : -1) : value.clamp(-1000, 1000);
  return 2 / (1 + math.exp(-0.00368208 * centipawns)) - 1;
}

class Engine {
  static const _threads = 1;
  static const _hashMb = 32;

  Engine(this.onInfo);

  /// Called as the search deepens, for the line that was last given to
  /// [analyse]: its moves, the best first, and the best one's evaluation as
  /// the desktop shows it, from White's point of view ("+0.35", "-M3").
  final void Function(List<EngineMove> moves, String? evaluation) onInfo;

  Stockfish? _stockfish;
  Future<void>? _started;
  bool _searching = false; // a "go" is running; it ends with "bestmove"
  bool _blackToMove = false; // the engine's scores are for the side to move
  String? _next; // position to search once the running search has stopped
  bool _nextBlackToMove = false;
  int _lines = 1;
  int _seconds = 4;
  final _found = <int, EngineMove>{}; // the engine's 1st, 2nd, 3rd choice
  String? _bestEvaluation;

  /// Thinks about the position after [line] for [seconds] and reports the
  /// [lines] best moves; a search still running for an older position is
  /// stopped first.
  Future<void> analyse(List<NormalMove> line, {required int lines, required int seconds}) async {
    _lines = lines;
    _seconds = seconds;
    final blackToMove = line.length.isOdd;
    final position = line.isEmpty ? 'position startpos' : 'position startpos moves ${line.map((m) => m.uci).join(' ')}';
    await (_started ??= _start());
    if (_searching) {
      _next = position;
      _nextBlackToMove = blackToMove;
      _send('stop');
    } else {
      _go(position, blackToMove);
    }
  }

  /// Stops thinking; the engine keeps running for the next [analyse].
  void stop() {
    _next = null;
    if (_searching) _send('stop');
  }

  void dispose() {
    _stockfish?.dispose();
    _stockfish = null;
  }

  /// The engine's state for a problem report: state, phase, last error,
  /// whether it is searching.
  String describe() {
    final stockfish = _stockfish;
    if (stockfish == null) return 'not started';
    return '${stockfish.state.value.name}, ${stockfish.diagnostics}, ${_searching ? 'searching' : 'idle'}';
  }

  Future<void> _start() async {
    Diagnostics.log('Engine: starting');
    final watch = Stopwatch()..start();
    final Stockfish stockfish;
    try {
      stockfish = await Stockfish.create(flavor: StockfishFlavor.light);
    } catch (error, stack) {
      Diagnostics.record('Engine: could not start after ${watch.elapsedMilliseconds} ms', error, stack);
      rethrow;
    }
    Diagnostics.log('Engine: ready after ${watch.elapsedMilliseconds} ms');
    _stockfish = stockfish;
    // the engine ending on its own (error) is a problem worth a report
    stockfish.state.addListener(() {
      final state = stockfish.state.value;
      final text = 'Engine state: ${state.name}, ${stockfish.diagnostics}';
      if (state == StockfishState.error) {
        Diagnostics.record('Engine stopped working', text, null);
      } else {
        Diagnostics.log(text);
      }
    });
    stockfish.stdout.listen(
      _read,
      onError: (Object error, StackTrace stack) => Diagnostics.record('Engine output error', error, stack),
      onDone: () => Diagnostics.log('Engine: output closed'),
    );
    _send('setoption name Threads value $_threads');
    _send('setoption name Hash value $_hashMb');
    _send('isready');
  }

  void _go(String position, bool blackToMove) {
    _searching = true;
    _blackToMove = blackToMove;
    _found.clear();
    _bestEvaluation = null;
    _send('setoption name MultiPV value $_lines');
    _send(position);
    _send('go movetime ${_seconds * 1000}');
  }

  void _read(String line) {
    // everything but the search's progress and the start-up chatter
    if (!line.startsWith('info ') &&
        !line.startsWith('option ') &&
        !line.startsWith('id ') &&
        line != 'uciok' &&
        line != 'readyok') {
      Diagnostics.log('Engine said: $line');
    }
    if (line.startsWith('bestmove')) {
      _searching = false;
      final next = _next;
      _next = null;
      if (next != null) _go(next, _nextBlackToMove);
      return;
    }
    // lines of a search that is being stopped belong to the old position
    if (_next != null || !line.startsWith('info ')) return;
    final words = line.split(' ');
    final pv = words.indexOf('pv');
    if (pv < 0 || pv + 1 >= words.length) return;
    final score = words.indexOf('score');
    final value = score < 0 || score + 2 >= words.length ? null : int.tryParse(words[score + 2]);
    if (value == null) return;
    final ranked = words.indexOf('multipv');
    final rank = ranked < 0 ? 1 : int.tryParse(words[ranked + 1]) ?? 1;
    _found[rank] = (
      move: NormalMove.fromUci(words[pv + 1]),
      chances: winningChances(value, mate: words[score + 1] == 'mate'),
    );
    if (rank == 1) _bestEvaluation = _evaluation(words);
    onInfo(_ranked(), _bestEvaluation);
  }

  /// The engine's choices in order. While it reports a new search depth, the
  /// lower ranks are still the last depth's: a move that has moved up counts
  /// once (also if only the promotion differs: one arrow).
  List<EngineMove> _ranked() {
    final seen = <(Square, Square)>{};
    return [
      for (final rank in _found.keys.toList()..sort())
        if (seen.add((_found[rank]!.move.from, _found[rank]!.move.to))) _found[rank]!,
    ];
  }

  /// "+0.35" / "-1.20" in pawns, "+M3" / "-M3" for a forced mate, "M0" when
  /// mated: White's point of view, as on the desktop.
  String? _evaluation(List<String> words) {
    final score = words.indexOf('score');
    if (score < 0 || score + 2 >= words.length) return null;
    var value = int.tryParse(words[score + 2]);
    if (value == null) return null;
    if (_blackToMove) value = -value;
    if (words[score + 1] == 'mate') {
      if (value == 0) return 'M0';
      return '${value > 0 ? '+' : '-'}M${value.abs()}';
    }
    final pawns = (value.abs() / 100).toStringAsFixed(2);
    return '${value >= 0 ? '+' : '-'}$pawns';
  }

  void _send(String command) {
    final stockfish = _stockfish;
    if (stockfish == null) return;
    if (stockfish.state.value != StockfishState.ready) {
      // the engine has ended: the command would throw
      Diagnostics.log('Engine not ready (${describe()}), not sent: $command');
      return;
    }
    if (!command.startsWith('setoption') && command != 'isready') Diagnostics.log('Engine: $command');
    stockfish.stdin = command;
  }
}
