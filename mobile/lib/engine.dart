// Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
//
// Stockfish 19, talked to over UCI. Same settings as the desktop app
// (otb.py: EngineWorker): 4 seconds of thinking per position, 1 thread and
// a light hash. The best move (for the blue arrow) and the evaluation are
// passed on.
//
// The engine is Lichess' multistockfish package: Stockfish built into the
// app as a library (with a small embedded net), as Android requires.

import 'dart:async';

import 'package:dartchess/dartchess.dart';
import 'package:multistockfish/multistockfish.dart';

import 'diagnostics.dart';

class Engine {
  static const analysisTime = Duration(seconds: 4);
  static const _threads = 1;
  static const _hashMb = 32;

  Engine(this.onInfo);

  /// Called as the search deepens, for the line that was last given to
  /// [analyse]: the first move of the best line and the evaluation as the
  /// desktop shows it, from White's point of view ("+0.35", "-M3").
  final void Function(NormalMove move, String? evaluation) onInfo;

  Stockfish? _stockfish;
  Future<void>? _started;
  bool _searching = false; // a "go" is running; it ends with "bestmove"
  bool _blackToMove = false; // the engine's scores are for the side to move
  String? _next; // position to search once the running search has stopped
  bool _nextBlackToMove = false;

  /// Thinks about the position after [line] for [analysisTime]; a search
  /// still running for an older position is stopped first.
  Future<void> analyse(List<NormalMove> line) async {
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
    _send(position);
    _send('go movetime ${analysisTime.inMilliseconds}');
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
    final move = NormalMove.fromUci(words[pv + 1]);
    onInfo(move, _evaluation(words));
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
