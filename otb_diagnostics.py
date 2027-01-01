# Copyright (C) 2026 [www.gambitgear.ch] -- GPL-3.0-or-later, see LICENSE.txt
"""The desktop app's error log, and what a problem report holds (Help >
Report a Problem). Without Qt; the dialogs are in otb.py. As the Android
app's diagnostics.dart and report.dart.

While OTB runs, in the folder "logs" of its data folder:
  otb.log, otb.log.1   what the user and OTB did, and every error
  runs.json            the last runs: process number, start, how they ended
  run-<pid>.crash      written by Python's faulthandler when OTB crashes, also
                       in Qt's or Windows' code: the Python lines every
                       thread was at
  run-<pid>.hang       the same while the window does not react
  run-<pid>.dmp        Windows: a minidump of the crash
A run that ends properly takes its run-* files with it. start() finds those of
a run that did not, and the app offers a report.

The report is one zip file:
  report.txt     what the user wrote, what does not fit together, the system
  state.json     all of the app's state
  screen.png     the window
  log.txt        the log
  system/        what the operating system knows about OTB and its crashes:
                 Linux    systemd journal, kernel messages (segfault, out of
                          memory), coredumpctl or apport, a backtrace by gdb
                 Windows  the event log's crash and hang entries, Windows Error
                          Reporting's reports, the loaded DLLs
                 macOS    the crash reports of the last runs
  crash/         the faulthandler files; if the user agrees the memory images:
                 core dump (Linux) or minidump (Windows)
  books/         books, notes, sync states, training rounds, if the user agrees

No notes, no typed text and no Google sign-in are written to the log; paths are
written without the user's home folder."""
from __future__ import annotations

import datetime
import faulthandler
import glob
import json
import locale
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import zipfile

REPORT_ADDRESS = "info@gambitgear.ch"
MAX_LOG = 1024 * 1024  # then the log starts anew, the old one kept as otb.log.1
HANG_S = 20  # the window has not reacted for so long: where is it?
KEPT_RUNS = 10
MAX_DUMP = 1024 * 1024 * 1024  # a larger memory image is left out

_folder: str | None = None
_lock = threading.RLock()
_crash_file = None
_hang_file = None
_minidump = None  # Windows: kept, or ctypes would free the callback
_secrets: list[str] = []


# --- the log -----------------------------------------------------------------

def log(text: str) -> None:
    """Writes a line with the time; does nothing before start() (tests)."""
    if _folder is None:
        return
    try:
        path = os.path.join(_folder, "otb.log")
        line = f"{datetime.datetime.now().isoformat(timespec='milliseconds')}  {redact(text)}\n"
        with _lock:
            if os.path.exists(path) and os.path.getsize(path) > MAX_LOG:
                os.replace(path, path + ".1")
            with open(path, "a", encoding="utf-8", errors="replace") as f:
                f.write(line)
    except OSError:
        pass  # a full disk, or a second OTB at it: must not disturb


def log_error(what: str, error: BaseException, state: str = "") -> None:
    trace = "".join(traceback.format_exception(type(error), error, error.__traceback__))
    log(f"{what}: {error}\n{f'State: {state}' if state else ''}\n{trace}")


def read_log() -> str:
    if _folder is None:
        return "(no log)"
    return "".join(_read(os.path.join(_folder, name)) for name in ("otb.log.1", "otb.log"))


def keep_secret(text: str) -> None:
    """Text that must never get into a log or report."""
    if text and text not in _secrets:
        _secrets.append(text)


_TOKENS = re.compile(r"ya29\.[\w.-]+|\b1//[\w-]{20,}|GOCSPX-[\w-]+|Bearer [\w.-]+")


def redact(text: str) -> str:
    for secret in _secrets:
        text = text.replace(secret, "(secret)")
    text = _TOKENS.sub("(token)", text)
    for home in {os.environ.get("SNAP_REAL_HOME") or "", os.path.expanduser("~")}:
        if len(home) > 3:
            text = text.replace(home, "~")
            text = text.replace(home.replace("\\", "\\\\"), "~")  # as written in JSON
    return text


def _read(path: str, limit: int = 4 * MAX_LOG) -> str:
    try:
        data = b""
        with open(path, "rb") as f:
            while len(data) < limit and (part := f.read(65536)):  # /proc/sys refuses to fill large buffers
                data += part
    except OSError:
        return ""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):  # Windows' own reports
        return data.decode("utf-16", "replace")
    return data.decode("utf-8", "replace")


# --- start and end of a run --------------------------------------------------

def _run_file(ending: str, pid: int | None = None) -> str:
    return os.path.join(_folder, f"run-{pid or os.getpid()}.{ending}")


def _held(path: str) -> bool:
    """Whether the process that wrote this file still runs: it has it locked
    (Windows: open, so that it can't be renamed)."""
    try:
        if sys.platform == "win32":
            os.rename(path, path + "x")
            os.rename(path + "x", path)
            return False
        import fcntl
        with open(path, "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except OSError:
        return True


def _open_held(path: str):
    f = open(path, "w", encoding="utf-8")
    if sys.platform != "win32":
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return f


def _runs() -> list[dict]:
    try:
        runs = json.loads(_read(os.path.join(_folder, "runs.json")))
        return [r for r in runs if isinstance(r, dict) and isinstance(r.get("pid"), int)]
    except (ValueError, TypeError):
        return []


def _write_runs(runs: list[dict]) -> None:
    path = os.path.join(_folder, "runs.json")
    try:
        with open(f"{path}.{os.getpid()}", "w", encoding="utf-8") as f:
            json.dump(runs[-KEPT_RUNS:], f, indent=1)
        os.replace(f"{path}.{os.getpid()}", path)
    except OSError:
        pass


def start(folder: str, version: str) -> None:
    """Opens the log in this folder, and catches from now on what would end
    OTB without a word. See pending() for what the last run left."""
    global _folder, _crash_file, _hang_file
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        return  # without a log OTB still runs
    _folder = folder
    log(f"---------- Start, OTB {version}, process {os.getpid()}, {platform.platform()}, Python {sys.version}")
    _collect_ended()
    _write_runs(_runs() + [{"pid": os.getpid(), "start": time.time(), "version": version}])
    try:
        _crash_file = _open_held(_run_file("crash"))
        _hang_file = _open_held(_run_file("hang"))
        faulthandler.enable(_crash_file, all_threads=True)
        if hasattr(signal, "SIGTRAP") and hasattr(faulthandler, "register"):
            # GLib ends a program this way; the system then goes on with its core dump
            faulthandler.register(signal.SIGTRAP, _crash_file, all_threads=True, chain=True)
    except (OSError, ValueError, RuntimeError) as error:
        log(f"No crash file: {error}")
    _allow_core_dump()
    if sys.platform == "win32":
        try:
            _install_minidump()
        except Exception as error:  # noqa: BLE001 -- OTB runs without
            log(f"No minidump: {error}")


def _collect_ended() -> None:
    """Runs that did not end properly: their last words into the log; those
    that crashed or hung are kept for the next report."""
    runs = _runs()
    for path in glob.glob(os.path.join(glob.escape(_folder), "run-*.crash")):
        match = re.fullmatch(r"run-(\d+)\.crash", os.path.basename(path))
        if not match or _held(path):
            continue
        pid = int(match.group(1))
        crash, hang = _read(path), _read(_run_file("hang", pid))
        dump = _run_file("dmp", pid)
        dumped = os.path.exists(dump) and os.path.getsize(dump) > 0
        how = "crashed" if crash.strip() or dumped else "stopped while it did not react" if hang.strip() else \
            "ended without being closed (killed, logged out or switched off)"
        log(f"The run of process {pid} {how}\n{crash}{hang}")
        for run in runs:
            if run["pid"] == pid and "end" not in run:
                run["end"] = how
        if crash.strip() or hang.strip() or dumped:
            _add_pending(f"Process {pid} {how}")
            for ending in ("crash", "hang", "dmp"):  # instead of an older crash's
                _remove(os.path.join(_folder, f"last.{ending}"))
                if os.path.exists(_run_file(ending, pid)) and os.path.getsize(_run_file(ending, pid)) > 0:
                    os.replace(_run_file(ending, pid), os.path.join(_folder, f"last.{ending}"))
                _remove(_run_file(ending, pid))
        else:
            for ending in ("crash", "hang", "dmp"):
                _remove(_run_file(ending, pid))
    _write_runs(runs)


def finish() -> None:
    """OTB was closed: nothing to report about this run."""
    global _crash_file, _hang_file
    if _folder is None or _crash_file is None:
        return
    faulthandler.cancel_dump_traceback_later()
    still_running()
    faulthandler.disable()
    if hasattr(signal, "SIGTRAP") and hasattr(faulthandler, "unregister"):
        faulthandler.unregister(signal.SIGTRAP)
    for f in (_crash_file, _hang_file):
        if f is not None:
            f.close()
    # Windows: also errors in its own code that were handled after all
    handled = _read(_run_file("crash"))
    if handled.strip():
        log(f"Errors OTB survived:\n{handled}")
    _crash_file = _hang_file = None
    for ending in ("crash", "hang", "dmp"):
        _remove(_run_file(ending))
    runs = _runs()
    for run in runs:
        if run["pid"] == os.getpid() and "end" not in run:
            run["end"] = "closed"
    _write_runs(runs)
    log("End")


def still_running() -> None:
    """Called every few seconds from the window's event loop: if that stops,
    Python writes down where every thread is, also when Python itself is stuck."""
    if _hang_file is None:
        return
    try:
        if os.path.getsize(_hang_file.name) > 0:
            log(f"The window did not react for more than {HANG_S} seconds:\n{_read(_hang_file.name)}")
            _hang_file.seek(0)
            _hang_file.truncate()
        faulthandler.dump_traceback_later(HANG_S, file=_hang_file)
    except (OSError, ValueError, RuntimeError):
        pass


def _remove(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


# --- a report to offer -------------------------------------------------------

def _add_pending(text: str) -> None:
    try:
        with open(os.path.join(_folder, "pending"), "a", encoding="utf-8") as f:
            f.write(text + "\n")
    except (OSError, TypeError):
        pass


def add_pending(text: str) -> None:
    """An error the user was not asked about: a report is offered at the next start."""
    if _folder is not None:
        _add_pending(text)


def pending() -> str:
    """What the user should be asked to report: crashes and errors since the last report; "" if none."""
    return _read(os.path.join(_folder, "pending")) if _folder else ""


def dismiss() -> None:
    """The user was asked, or has sent a report."""
    if _folder:
        _remove(os.path.join(_folder, "pending"))


# --- memory images -----------------------------------------------------------

def _allow_core_dump() -> None:
    """Linux: a core dump, if the system collects them (systemd-coredump,
    apport). Not where it would just drop a file into the current folder."""
    if sys.platform != "linux" or not _read("/proc/sys/kernel/core_pattern").startswith("|"):
        return
    try:
        import resource
        _soft, hard = resource.getrlimit(resource.RLIMIT_CORE)
        resource.setrlimit(resource.RLIMIT_CORE, (hard, hard))
    except (ImportError, OSError, ValueError):
        pass


def _install_minidump() -> None:
    """Windows: when OTB crashes, it writes a minidump (the stacks of all
    threads and the loaded DLLs, for WinDbg or Visual Studio) before Windows
    ends it. Windows by itself keeps one only when an administrator has set
    that up."""
    global _minidump
    import ctypes
    import msvcrt
    from ctypes import wintypes

    class ExceptionInformation(ctypes.Structure):
        _pack_ = 4
        _fields_ = [("ThreadId", wintypes.DWORD), ("ExceptionPointers", ctypes.c_void_p),
                    ("ClientPointers", wintypes.BOOL)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    write = ctypes.WinDLL("dbghelp", use_last_error=True).MiniDumpWriteDump
    write.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.HANDLE, ctypes.c_int,
                      ctypes.POINTER(ExceptionInformation), ctypes.c_void_p, ctypes.c_void_p]
    write.restype = wintypes.BOOL
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    process, pid, path = kernel32.GetCurrentProcess(), os.getpid(), _run_file("dmp")
    # MiniDumpWithUnloadedModules | MiniDumpWithProcessThreadData | MiniDumpWithThreadInfo
    kind = 0x20 | 0x100 | 0x1000
    filter_type = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)

    def crashed(pointers):
        try:
            info = ExceptionInformation(kernel32.GetCurrentThreadId(), pointers, False)
            with open(path, "wb") as f:
                write(process, pid, msvcrt.get_osfhandle(f.fileno()), kind, ctypes.byref(info), None, None)
        except Exception:  # noqa: BLE001 -- it is crashing already
            pass
        return 0  # EXCEPTION_CONTINUE_SEARCH: Windows goes on as usual (its event log, its report)

    _minidump = filter_type(crashed)
    kernel32.SetUnhandledExceptionFilter.argtypes = [filter_type]
    kernel32.SetUnhandledExceptionFilter.restype = ctypes.c_void_p
    kernel32.SetUnhandledExceptionFilter(_minidump)


def _ended_runs() -> list[dict]:
    """The last runs that did not end by being closed, the newest first."""
    if _folder is None:
        return []
    return [r for r in reversed(_runs()) if r.get("end") != "closed" and r["pid"] != os.getpid()]


def _apport_files() -> list[str]:
    """Ubuntu: its crash records of OTB, each with a core dump in it."""
    found = []
    for path in glob.glob("/var/crash/*.crash"):
        head = _read(path, 256 * 1024)  # the core dump comes last
        command = re.search(r"^ProcCmdline:(.*(?:\n .*)*)", head, re.MULTILINE)
        if command and re.search(r"\botb(\.py)?\b", command.group(1)):
            found.append(path)
    return found


def _systemd_dumps() -> list[int]:
    """systemd-coredump: the process numbers of OTB's crashes it knows."""
    if sys.platform != "linux" or shutil.which("coredumpctl") is None:
        return []
    return [r["pid"] for r in _ended_runs() if _run(["coredumpctl", "--no-pager", "-q", "list", str(r["pid"])])[0] == 0]


def memory_images() -> tuple[list[str], int]:
    """The memory images of OTB's crashes there are: the files (core dumps
    kept by systemd as "coredumpctl:<pid>"), and their size (systemd's: 0)."""
    files = [] if _folder is None else [p for p in (os.path.join(_folder, "last.dmp"),) if os.path.exists(p)]
    if sys.platform == "linux":
        files += _apport_files()
    size = sum(os.path.getsize(p) for p in files)
    return files + [f"coredumpctl:{pid}" for pid in _systemd_dumps()[:1]], size


# --- what the operating system knows -----------------------------------------

def _run(command: list[str], timeout: float = 20) -> tuple[int, str]:
    """A system tool's exit code and output; -1 with the reason if it can't be run."""
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=timeout, env={**os.environ, "LC_ALL": "C", "DEBUGINFOD_URLS": ""}, **flags)
    except (OSError, subprocess.SubprocessError) as error:
        return -1, f"({command[0]}: {error})"
    encoding = "oem" if sys.platform == "win32" else "utf-8"
    return done.returncode, done.stdout.decode(encoding, "replace")


_ENVIRONMENT = re.compile(
    r"^(LANG|LANGUAGE|LC_.*|XDG_(SESSION_TYPE|CURRENT_DESKTOP|SESSION_DESKTOP|DATA_DIRS|RUNTIME_DIR)|DESKTOP_SESSION|"
    r"DISPLAY|WAYLAND_DISPLAY|QT_.*|GTK_.*|GDK_.*|GIO_.*|LIBGL.*|MESA.*|SNAP|SNAP_(NAME|REVISION|VERSION|ARCH)|FLATPAK_ID|APPIMAGE|PYTHON.*|"
    r"VIRTUAL_ENV|LD_LIBRARY_PATH|LD_PRELOAD|PATH|PROCESSOR_.*|NUMBER_OF_PROCESSORS|OS|SESSIONNAME)$")
_SECRET_NAME = re.compile(r"TOKEN|SECRET|PASSW|COOKIE|KEY", re.IGNORECASE)


def in_snap() -> bool:
    """OTB itself is the snap; a terminal in VS Code's snap passes on $SNAP, too."""
    snap = os.environ.get("SNAP")
    return bool(snap) and os.path.realpath(__file__).startswith(os.path.realpath(snap) + os.sep)


def system_info() -> dict:
    info = {
        "system": platform.platform(), "machine": platform.machine(), "processor": platform.processor(),
        "cpus": os.cpu_count(), "python": sys.version, "program": sys.executable, "arguments": sys.argv[1:],
        "installed_as": "snap" if in_snap() else "flatpak" if os.environ.get("FLATPAK_ID")
        else "installer" if getattr(sys, "frozen", False) else "source",
        "locale": str(locale.getlocale()), "time_zone": time.strftime("%Z %z"),
        "environment": {k: v for k, v in sorted(os.environ.items())
                        if _ENVIRONMENT.match(k) and not _SECRET_NAME.search(k)},
        "threads": [t.name for t in threading.enumerate()],
    }
    try:
        disk = shutil.disk_usage(_folder or ".")
        info["disk_free_mb"] = disk.free >> 20
    except OSError:
        pass
    if sys.platform == "linux":
        info["libc"] = " ".join(platform.libc_ver())
        for name, path, pattern in (
            ("distribution", "/etc/os-release", r'^PRETTY_NAME="?([^"\n]*)'),
            ("cpu_model", "/proc/cpuinfo", r"^model name\s*: (.*)"),
            ("memory_total", "/proc/meminfo", r"^MemTotal:\s*(.*)"),
            ("memory_available", "/proc/meminfo", r"^MemAvailable:\s*(.*)"),
            ("otb_memory", "/proc/self/status", r"^VmRSS:\s*(.*)"),
            ("otb_memory_peak", "/proc/self/status", r"^VmHWM:\s*(.*)"),
            ("core_pattern", "/proc/sys/kernel/core_pattern", r"(.*)"),
        ):
            match = re.search(pattern, _read(path), re.MULTILINE)
            info[name] = match.group(1) if match else None
    elif sys.platform == "win32":
        info["windows"] = " ".join(map(str, platform.win32_ver())) + " " + str(platform.win32_edition())
        info.update(_windows_memory())
    elif sys.platform == "darwin":
        info["macos"] = platform.mac_ver()[0]
    return info


def _windows_memory() -> dict:
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong) for name in
            ("total", "available", "page_total", "page_available", "virtual_total", "virtual_available", "extended")]

    status = Status()
    status.length = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return {}
    return {"memory_total_mb": status.total >> 20, "memory_available_mb": status.available >> 20}


def _linux_details(work: str) -> dict[str, str]:
    """File name -> text. Inside the snap the system's tools are out of reach."""
    found = {}
    libraries = sorted(set(re.findall(r"(/\S+\.so\S*)$", _read("/proc/self/maps"), re.MULTILINE)))
    found["libraries.txt"] = "\n".join(libraries)
    pids = [os.getpid()] + [r["pid"] for r in _ended_runs()[:3]]
    if shutil.which("journalctl"):
        by_pid = [f"_PID={pid}" for pid in pids]
        found["journal.txt"] = _run(["journalctl", "--no-pager", "-o", "short-iso", "-n", "500", *by_pid])[1]
        kernel = _run(["journalctl", "--no-pager", "-k", "-o", "short-iso", "-n", "5000"])[1]
        about = re.compile("|".join(rf"\[{pid}\]|\bpid[ =]{pid}\b|process {pid}\b" for pid in pids)
                           + r"|Out of memory|oom-kill", re.IGNORECASE)
        found["kernel.txt"] = "\n".join(line for line in kernel.splitlines() if about.search(line))
    for pid in _systemd_dumps()[:3]:
        found[f"coredump-{pid}.txt"] = _run(["coredumpctl", "--no-pager", "info", str(pid)])[1]
    for path in _apport_files():
        name = os.path.basename(path)
        found[f"{name}.txt"] = _read(path, 256 * 1024).split("\nCoreDump:")[0]  # without the memory image
        if shutil.which("apport-unpack") and shutil.which("gdb"):
            folder = os.path.join(work, "apport")
            _run(["apport-unpack", path, folder], 60)
            core = os.path.join(folder, "CoreDump")
            program = _read(os.path.join(folder, "ExecutablePath")).strip()
            if os.path.exists(core) and program:
                found[f"{name}.backtrace.txt"] = _run(
                    ["gdb", "-nx", "-batch", "-iex", "set debuginfod enabled off", "-ex", "info threads",
                     "-ex", "bt", "-ex", "thread apply all bt", "-ex", "info sharedlibrary", program, core], 60)[1]
            shutil.rmtree(folder, ignore_errors=True)
    return found


def _windows_details(_work: str) -> dict[str, str]:
    """The event log tells the error code, the DLL and the place in it; also
    of crashes that leave no minidump."""
    program = os.path.basename(sys.executable)
    found = {"libraries.txt": _run(["tasklist", "/M", "/FI", f"PID eq {os.getpid()}", "/FO", "LIST"])[1]}
    events = []
    for provider in ("Application Error", "Application Hang", "Windows Error Reporting"):
        text = _run(["wevtutil", "qe", "Application", f"/q:*[System[Provider[@Name='{provider}']]]", "/f:text",
                     "/rd:true", "/c:100"])[1]
        events += [event for event in re.split(r"(?m)^(?=Event\[)", text) if program.lower() in event.lower()][:10]
    found["events.txt"] = "\n".join(events) or "(none about OTB)"
    reports = []
    for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("PROGRAMDATA")):
        for kind in ("ReportArchive", "ReportQueue"):
            reports += glob.glob(os.path.join(
                glob.escape(os.path.join(base or "", "Microsoft", "Windows", "WER", kind)),
                f"App*{glob.escape(program)}*", "Report.wer"))
    for index, path in enumerate(sorted(reports, key=os.path.getmtime, reverse=True)[:3], start=1):
        found[f"windows-error-report-{index}.txt"] = f"{path}\n{_read(path)}"
    return found


def _mac_details(_work: str) -> dict[str, str]:
    found = {}
    pids = {r["pid"] for r in _ended_runs()[:3]}
    folder = os.path.expanduser("~/Library/Logs/DiagnosticReports")
    for path in glob.glob(os.path.join(folder, "*.ips")) + glob.glob(os.path.join(folder, "*.crash")):
        text = _read(path)
        match = re.search(r'"pid"\s*:\s*(\d+)|^Process:.*\[(\d+)\]', text, re.MULTILINE)
        if match and int(match.group(1) or match.group(2)) in pids:
            found[os.path.basename(path) + ".txt"] = text
    return found


# --- the report --------------------------------------------------------------

def write_report(target: str, *, version: str, text: str, problems: list[str], state: dict, settings: dict,
                 screen: bytes | None, books: dict[str, str], memory: bool) -> list[str]:
    """Writes the zip file. books: name in the report -> file (empty if the
    user doesn't want them in). memory: with the memory images. Returns what
    had to be left out."""
    left_out: list[str] = []
    partial = target + ".part"
    work = tempfile.mkdtemp(prefix="otb-report-")
    try:
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as out:
            def add_text(name: str, content: str) -> None:
                out.writestr(name, redact(content))

            def add_file(name: str, path: str) -> None:
                try:
                    if os.path.getsize(path) > MAX_DUMP:
                        left_out.append(f"{name}: too large")
                    else:
                        out.write(path, name)
                except OSError as error:
                    left_out.append(f"{name}: {error}")

            def pretty(value) -> str:
                return json.dumps(value, indent=2, ensure_ascii=False, default=str)

            details = {"linux": _linux_details, "win32": _windows_details, "darwin": _mac_details}.get(sys.platform)
            try:
                for name, content in (details(work) if details else {}).items():
                    add_text(f"system/{name}", content)
            except Exception as error:  # noqa: BLE001 -- the rest is worth having
                left_out.append(f"system: {error}")
                log_error("Report: the system's details", error)
            if _folder is not None:
                for ending in ("crash", "hang"):
                    path = os.path.join(_folder, f"last.{ending}")
                    if os.path.exists(path):
                        when = datetime.datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec="seconds")
                        add_text(f"crash/last-{ending}.txt", f"{when}\n{_read(path)}")
            images, _size = memory_images()
            if memory:
                for image in images:
                    if image.startswith("coredumpctl:"):
                        pid = image.split(":")[1]
                        core = os.path.join(work, f"core-{pid}")
                        code, answer = _run(["coredumpctl", "-q", "dump", pid, "--output", core], 120)
                        if code == 0:
                            add_file(f"crash/core-{pid}", core)
                        else:
                            left_out.append(f"core dump of process {pid}: {answer.strip()}")
                    else:
                        add_file(f"crash/{os.path.basename(image)}", image)
            for name, path in books.items():
                add_file(f"books/{name}", path)
            if screen is not None:
                out.writestr("screen.png", screen)
            add_text("state.json", pretty(state))
            add_text("log.txt", read_log())
            runs = [{**r, "start": datetime.datetime.fromtimestamp(r.get("start", 0)).isoformat(timespec="seconds")}
                    for r in (_runs() if _folder else [])]
            add_text("report.txt", "\n".join([
                f"OTB {version}, problem report of {datetime.datetime.now().isoformat(timespec='seconds')}",
                "\nWhat the user wrote:", text or "(nothing)",
                "\nWhat does not fit together:", "\n".join(problems) or "(nothing found)",
                "\nReported by OTB itself:", pending() or "(nothing)",
                "\nMemory images of crashes there are:",
                "\n".join(images) + ("" if memory else " (not in the report)") if images else "(none)",
                "\nLeft out:", "\n".join(left_out) or "(nothing)",
                "\nSystem:", pretty(system_info()),
                "\nSettings:", pretty(settings),
                "\nLast runs:", pretty(runs),
            ]))
        os.replace(partial, target)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        _remove(partial)
    log(f"Report written: {os.path.getsize(target)} bytes")
    return left_out
