#!/usr/bin/env python3
"""
pytop — an htop-like interactive process viewer
Requires: psutil  (pip install psutil)

Keys:
  F1 / h       Help
  F2 / C       Cycle color theme
  F3 / /       Search (filter by name/cmdline)
  F4           Clear filter
  F5 / t       Toggle tree view
  F6 / s       Cycle sort column
  F9 / k       Kill / send signal to process
  F10 / q      Quit
  Up/Down      Move selection
  PgUp/PgDn    Page scroll
  Home/End     Jump to first/last
  Space        Tag/untag process
  u            Cycle user filter
  I            Invert sort order
  a            Toggle all CPUs / summary only
  H            Toggle thread display
  e            Show environment of selected process
  + / -        Faster / slower refresh interval
"""

import curses
import os
import signal
import sys
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional

try:
    import psutil
except ImportError:
    print("pytop requires psutil.  Run:  pip install psutil", file=sys.stderr)
    sys.exit(1)


# ── Formatting helpers ────────────────────────────────────────────────────────

def _fmt_bytes(b: float, width: int = 6) -> str:
    """Human-readable bytes: 1234567 → '  1.2M'"""
    for unit in ("B", "K", "M", "G", "T", "P"):
        if abs(b) < 1024:
            s = f"{b:.0f}{unit}" if unit in ("B", "K") else f"{b:.1f}{unit}"
            return s.rjust(width)
        b /= 1024
    return f"{b:.1f}E".rjust(width)


def _fmt_time(secs: float) -> str:
    secs = int(secs)
    h, r = divmod(secs, 3600)
    m, s = divmod(r, 60)
    if h >= 100:
        return f"{h}h{m:02d}m"
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def _fmt_uptime(secs: float) -> str:
    secs = int(secs)
    d, r   = divmod(secs, 86400)
    h, r   = divmod(r, 3600)
    m, s   = divmod(r, 60)
    if d:
        return f"{d}d {h:02d}:{m:02d}:{s:02d}"
    return f"{h:02d}:{m:02d}:{s:02d}"


def _bar(val: float, total: float, width: int) -> tuple[str, float]:
    if total <= 0 or width <= 0:
        return "─" * max(width, 0), 0.0
    pct = min(val / total, 1.0)
    filled = round(pct * width)
    bar = "|" * filled + " " * (width - filled)
    return bar, pct * 100


# ── Color themes ──────────────────────────────────────────────────────────────

THEMES = ["default", "monochrome", "ocean"]

C_HEADER    = 1   # top bar, F-key bar
C_HEADER_HL = 2   # highlighted header
C_CPU_LOW   = 3   # CPU bar < 50 %
C_CPU_MED   = 4   # CPU bar 50-80 %
C_CPU_HIGH  = 5   # CPU bar > 80 %
C_MEM_BAR   = 6
C_SWAP_BAR  = 7
C_PROC_NORM = 8
C_PROC_HI   = 9   # high CPU process
C_PROC_SEL  = 10  # selected row
C_PROC_TAG  = 11  # tagged process
C_PROC_Z    = 12  # zombie
C_LABEL     = 13  # bar labels
C_VALUE     = 14
C_BORDER    = 15
C_SORT_COL  = 16  # active sort column header
C_SEARCH    = 17  # search bar
C_HELP_KEY  = 18
C_HELP_DESC = 19
C_DIM       = 20
C_PROC_RUN  = 21  # running (R)
C_TREE_LN   = 22  # tree lines


def init_colors(theme: int = 0):
    curses.start_color()
    curses.use_default_colors()

    if theme == 0:  # default dark green
        P = [
            (C_HEADER,    curses.COLOR_BLACK,   curses.COLOR_GREEN),
            (C_HEADER_HL, curses.COLOR_BLACK,   curses.COLOR_CYAN),
            (C_CPU_LOW,   curses.COLOR_GREEN,   -1),
            (C_CPU_MED,   curses.COLOR_YELLOW,  -1),
            (C_CPU_HIGH,  curses.COLOR_RED,     -1),
            (C_MEM_BAR,   curses.COLOR_GREEN,   -1),
            (C_SWAP_BAR,  curses.COLOR_RED,     -1),
            (C_PROC_NORM, curses.COLOR_WHITE,   -1),
            (C_PROC_HI,   curses.COLOR_RED,     -1),
            (C_PROC_SEL,  curses.COLOR_BLACK,   curses.COLOR_CYAN),
            (C_PROC_TAG,  curses.COLOR_YELLOW,  -1),
            (C_PROC_Z,    curses.COLOR_RED,     -1),
            (C_LABEL,     curses.COLOR_CYAN,    -1),
            (C_VALUE,     curses.COLOR_WHITE,   -1),
            (C_BORDER,    curses.COLOR_BLUE,    -1),
            (C_SORT_COL,  curses.COLOR_BLACK,   curses.COLOR_WHITE),
            (C_SEARCH,    curses.COLOR_BLACK,   curses.COLOR_YELLOW),
            (C_HELP_KEY,  curses.COLOR_CYAN,    -1),
            (C_HELP_DESC, curses.COLOR_WHITE,   -1),
            (C_DIM,       curses.COLOR_WHITE,   -1),
            (C_PROC_RUN,  curses.COLOR_GREEN,   -1),
            (C_TREE_LN,   curses.COLOR_BLUE,    -1),
        ]
    elif theme == 1:  # monochrome
        P = [(i, -1, -1) for i in range(1, 23)]
        P[C_HEADER   -1] = (C_HEADER,   curses.COLOR_BLACK, curses.COLOR_WHITE)
        P[C_PROC_SEL -1] = (C_PROC_SEL, curses.COLOR_BLACK, curses.COLOR_WHITE)
        P[C_SORT_COL -1] = (C_SORT_COL, curses.COLOR_BLACK, curses.COLOR_WHITE)
        P[C_SEARCH   -1] = (C_SEARCH,   curses.COLOR_BLACK, curses.COLOR_WHITE)
    else:  # ocean blue
        P = [
            (C_HEADER,    curses.COLOR_WHITE,   curses.COLOR_BLUE),
            (C_HEADER_HL, curses.COLOR_CYAN,    curses.COLOR_BLUE),
            (C_CPU_LOW,   curses.COLOR_CYAN,    -1),
            (C_CPU_MED,   curses.COLOR_YELLOW,  -1),
            (C_CPU_HIGH,  curses.COLOR_MAGENTA, -1),
            (C_MEM_BAR,   curses.COLOR_BLUE,    -1),
            (C_SWAP_BAR,  curses.COLOR_MAGENTA, -1),
            (C_PROC_NORM, curses.COLOR_WHITE,   -1),
            (C_PROC_HI,   curses.COLOR_MAGENTA, -1),
            (C_PROC_SEL,  curses.COLOR_WHITE,   curses.COLOR_BLUE),
            (C_PROC_TAG,  curses.COLOR_CYAN,    -1),
            (C_PROC_Z,    curses.COLOR_MAGENTA, -1),
            (C_LABEL,     curses.COLOR_CYAN,    -1),
            (C_VALUE,     curses.COLOR_WHITE,   -1),
            (C_BORDER,    curses.COLOR_CYAN,    -1),
            (C_SORT_COL,  curses.COLOR_WHITE,   curses.COLOR_BLUE),
            (C_SEARCH,    curses.COLOR_BLACK,   curses.COLOR_CYAN),
            (C_HELP_KEY,  curses.COLOR_CYAN,    -1),
            (C_HELP_DESC, curses.COLOR_WHITE,   -1),
            (C_DIM,       curses.COLOR_WHITE,   -1),
            (C_PROC_RUN,  curses.COLOR_CYAN,    -1),
            (C_TREE_LN,   curses.COLOR_CYAN,    -1),
        ]

    for pair_id, fg, bg in P:
        try:
            curses.init_pair(pair_id, fg, bg)
        except curses.error:
            pass


# ── Process data ──────────────────────────────────────────────────────────────

@dataclass
class ProcInfo:
    pid:        int     = 0
    ppid:       int     = 0
    name:       str     = ""
    cmdline:    str     = ""
    username:   str     = "?"
    status:     str     = "?"
    cpu_pct:    float   = 0.0
    mem_pct:    float   = 0.0
    mem_rss:    int     = 0
    mem_virt:   int     = 0
    mem_shr:    int     = 0
    nice:       int     = 0
    priority:   int     = 0
    num_fds:    int     = 0
    num_threads:int     = 0
    create_time:float   = 0.0
    io_read:    int     = 0   # bytes/s
    io_write:   int     = 0
    tagged:     bool    = False
    children:   list    = field(default_factory=list)
    depth:      int     = 0


PROC_ATTRS = [
    "pid", "ppid", "name", "cmdline", "username", "status",
    "cpu_percent", "memory_percent", "memory_info", "memory_full_info",
    "nice", "num_fds", "num_threads", "create_time", "io_counters",
]


def collect_processes(prev_io: dict[int, tuple]) -> tuple[list[ProcInfo], dict[int, tuple]]:
    procs: list[ProcInfo] = []
    new_io: dict[int, tuple] = {}

    for proc in psutil.process_iter(attrs=PROC_ATTRS, ad_value=None):
        try:
            info = proc.info
            if info["pid"] is None:
                continue

            # IO rate
            io = info.get("io_counters")
            io_r = io_w = 0
            if io:
                new_io[info["pid"]] = (io.read_bytes, io.write_bytes)
                if info["pid"] in prev_io:
                    pr, pw = prev_io[info["pid"]]
                    io_r = max(0, io.read_bytes - pr)
                    io_w = max(0, io.write_bytes - pw)

            mem = info.get("memory_info") or psutil._common.pmem(0, 0)
            try:
                mem_full = info.get("memory_full_info")
                shr = getattr(mem_full, "shared", 0) or 0
            except Exception:
                shr = 0

            cmd = info.get("cmdline") or []
            cmd_s = " ".join(cmd)[:100] if cmd else f"[{info.get('name', '?')}]"

            p = ProcInfo(
                pid         = info["pid"],
                ppid        = info.get("ppid") or 0,
                name        = (info.get("name") or "?")[:20],
                cmdline     = cmd_s,
                username    = (info.get("username") or "?")[:12],
                status      = (info.get("status") or "?")[0].upper(),
                cpu_pct     = info.get("cpu_percent") or 0.0,
                mem_pct     = info.get("memory_percent") or 0.0,
                mem_rss     = getattr(mem, "rss", 0),
                mem_virt    = getattr(mem, "vms", 0),
                mem_shr     = shr,
                nice        = info.get("nice") or 0,
                num_fds     = info.get("num_fds") or 0,
                num_threads = info.get("num_threads") or 1,
                create_time = info.get("create_time") or 0.0,
                io_read     = io_r,
                io_write    = io_w,
            )
            # Try to get priority (may fail without permissions)
            try:
                p.priority = proc.nice()
            except Exception:
                pass

            procs.append(p)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    return procs, new_io


# ── Sorting / filtering ───────────────────────────────────────────────────────

SORT_KEYS = ["cpu", "mem", "pid", "name", "time", "user", "state", "threads", "read", "write"]
SORT_LABELS = {
    "cpu": "CPU%", "mem": "MEM%", "pid": "PID", "name": "Command",
    "time": "TIME", "user": "USER", "state": "S",
    "threads": "THR", "read": "RD/s", "write": "WR/s",
}


def _sort_key(p: ProcInfo, key: str):
    match key:
        case "cpu":     return p.cpu_pct
        case "mem":     return p.mem_rss
        case "pid":     return p.pid
        case "name":    return p.name.lower()
        case "time":    return p.create_time
        case "user":    return p.username.lower()
        case "state":   return p.status
        case "threads": return p.num_threads
        case "read":    return p.io_read
        case "write":   return p.io_write
    return p.cpu_pct


def sort_procs(procs: list[ProcInfo], key: str, inv: bool) -> list[ProcInfo]:
    asc = key in ("pid", "name", "user", "state", "time")
    reverse = not asc if not inv else asc
    return sorted(procs, key=lambda p: _sort_key(p, key), reverse=reverse)


def filter_procs(procs: list[ProcInfo], fstr: str, fuser: str) -> list[ProcInfo]:
    flo = fstr.lower()
    result = []
    for p in procs:
        if fuser and p.username != fuser:
            continue
        if flo and flo not in p.name.lower() and flo not in p.cmdline.lower():
            continue
        result.append(p)
    return result


# ── Tree builder ──────────────────────────────────────────────────────────────

def build_tree(procs: list[ProcInfo]) -> list[tuple[ProcInfo, str]]:
    by_ppid: dict[int, list[ProcInfo]] = defaultdict(list)
    pid_set = {p.pid for p in procs}
    for p in procs:
        if p.ppid in pid_set and p.ppid != p.pid:
            by_ppid[p.ppid].append(p)

    roots = [p for p in procs if p.ppid not in pid_set or p.ppid == p.pid]
    result: list[tuple[ProcInfo, str]] = []

    def _walk(p: ProcInfo, prefix: str, is_last: bool):
        connector = "└─ " if is_last else "├─ "
        result.append((p, prefix + connector))
        kids = by_ppid.get(p.pid, [])
        child_pfx = prefix + ("   " if is_last else "│  ")
        for i, kid in enumerate(kids):
            _walk(kid, child_pfx, i == len(kids) - 1)

    for p in roots:
        result.append((p, ""))
        kids = by_ppid.get(p.pid, [])
        for i, kid in enumerate(kids):
            _walk(kid, "", i == len(kids) - 1)

    return result


# ── App state ─────────────────────────────────────────────────────────────────

@dataclass
class State:
    procs:       list[ProcInfo] = field(default_factory=list)
    prev_io:     dict           = field(default_factory=dict)
    cpu_pcts:    list[float]    = field(default_factory=list)
    meminfo:     object         = None
    swapinfo:    object         = None
    loadavg:     tuple          = (0.0, 0.0, 0.0)
    boot_time:   float          = 0.0
    last_tick:   float          = 0.0

    selected:    int   = 0
    scroll:      int   = 0
    sort_key:    str   = "cpu"
    sort_inv:    bool  = False
    filter_str:  str   = ""
    filter_user: str   = ""
    show_threads:bool  = False
    tree_view:   bool  = False
    all_cpus:    bool  = True
    theme:       int   = 0
    tagged:      set   = field(default_factory=set)
    refresh_ms:  int   = 1500

    searching:   bool  = False
    search_buf:  str   = ""
    show_help:   bool  = False
    show_kill:   bool  = False
    show_env:    bool  = False
    kill_sig:    int   = 15
    msg:         str   = ""
    msg_time:    float = 0.0
    env_lines:   list  = field(default_factory=list)
    env_scroll:  int   = 0


# ── Safe drawing helpers ──────────────────────────────────────────────────────

def _safe(win, y: int, x: int, s: str, attr: int = 0):
    h, w = win.getmaxyx()
    if y < 0 or y >= h or x >= w - 1:
        return
    avail = w - x - 1
    if avail <= 0:
        return
    try:
        win.addstr(y, x, s[:avail], attr)
    except curses.error:
        pass


def _clr(win, y: int, attr: int = 0):
    h, w = win.getmaxyx()
    if 0 <= y < h:
        try:
            win.hline(y, 0, " ", w - 1, attr)
        except curses.error:
            pass


# ── Header: CPU + Memory bars ─────────────────────────────────────────────────

def _cpu_bar_attr(pct: float) -> int:
    if pct < 50:  return curses.color_pair(C_CPU_LOW)  | curses.A_BOLD
    if pct < 80:  return curses.color_pair(C_CPU_MED)  | curses.A_BOLD
    return              curses.color_pair(C_CPU_HIGH) | curses.A_BOLD


def draw_cpu_row(win, row: int, label: str, pct: float, col: int, avail_w: int):
    bar_w = avail_w - len(label) - 10
    if bar_w < 3:
        return
    bar, _ = _bar(pct, 100.0, bar_w)

    x = col
    _safe(win, row, x, label,  curses.color_pair(C_LABEL) | curses.A_BOLD); x += len(label)
    _safe(win, row, x, "[",    curses.color_pair(C_BORDER)); x += 1

    # Gradient bar fill
    filled = round(pct / 100 * bar_w)
    for i in range(bar_w):
        ch = "|" if i < filled else " "
        if i < filled:
            seg_pct = (i + 1) / bar_w * 100
            _safe(win, row, x + i, ch, _cpu_bar_attr(seg_pct))
        else:
            _safe(win, row, x + i, ch, curses.color_pair(C_BORDER))
    x += bar_w

    _safe(win, row, x, "]",    curses.color_pair(C_BORDER)); x += 1
    _safe(win, row, x, f"{pct:5.1f}%", curses.color_pair(C_VALUE))


def draw_mem_row(win, row: int, label: str, used: int, total: int, cached: int,
                 col: int, avail_w: int, color_id: int):
    bar_w = avail_w - len(label) - 16
    if bar_w < 3:
        return

    if total > 0:
        f_used   = min(int(used   / total * bar_w), bar_w)
        f_cached = min(int(cached / total * bar_w), bar_w - f_used)
    else:
        f_used = f_cached = 0
    f_empty = bar_w - f_used - f_cached

    x = col
    _safe(win, row, x, label, curses.color_pair(C_LABEL) | curses.A_BOLD); x += len(label)
    _safe(win, row, x, "[",   curses.color_pair(C_BORDER)); x += 1
    _safe(win, row, x, "|" * f_used,   curses.color_pair(color_id) | curses.A_BOLD); x += f_used
    _safe(win, row, x, ":" * f_cached, curses.color_pair(C_BORDER)); x += f_cached
    _safe(win, row, x, " " * f_empty,  curses.color_pair(C_BORDER)); x += f_empty
    _safe(win, row, x, "]",  curses.color_pair(C_BORDER)); x += 1
    _safe(win, row, x, f" {_fmt_bytes(used, 6).strip()}/{_fmt_bytes(total, 6).strip()}",
          curses.color_pair(C_VALUE))


def draw_header(win, state: State) -> int:
    """Draw header section, return number of rows used."""
    h, w = win.getmaxyx()
    half = w // 2

    cpu_pcts = state.cpu_pcts or [0.0]
    n_cpus   = len(cpu_pcts)

    # Left side: per-CPU bars (or summary)
    cpu_rows = 0
    if state.all_cpus:
        cols = 2 if n_cpus > 8 and half > 60 else 1
        per_col = (n_cpus + cols - 1) // cols
        for i, pct in enumerate(cpu_pcts):
            if i >= per_col:
                break
            label = f" {i:>3} "
            draw_cpu_row(win, cpu_rows, label, pct, 0, half)
            if cols == 2 and i + per_col < n_cpus:
                j = i + per_col
                label2 = f" {j:>3} "
                draw_cpu_row(win, cpu_rows, label2, cpu_pcts[j], half, half)
            cpu_rows += 1
    else:
        total_pct = sum(cpu_pcts) / len(cpu_pcts) if cpu_pcts else 0.0
        draw_cpu_row(win, 0, "  CPU ", total_pct, 0, half)
        cpu_rows = 1

    # Right side: Mem, Swap, tasks, load, time
    m = state.meminfo
    sw = state.swapinfo
    if m is None:
        right_rows = 0
    else:
        cached = m.cached + m.buffers
        draw_mem_row(win, 0, "  Mem ", m.used, m.total, cached, half, w - half, C_MEM_BAR)
        swap_used  = sw.used  if sw else 0
        swap_total = sw.total if sw else 0
        draw_mem_row(win, 1, " Swap ", swap_used, swap_total, 0, half, w - half, C_SWAP_BAR)

        # Task counts
        total_p  = len(state.procs)
        running  = sum(1 for p in state.procs if p.status == "R")
        sleeping = sum(1 for p in state.procs if p.status in ("S", "D"))
        zombie   = sum(1 for p in state.procs if p.status == "Z")
        uptime   = time.time() - state.boot_time
        la1, la5, la15 = state.loadavg
        _safe(win, 2, half,
              f"  Tasks: {total_p} tot  {running} run  {sleeping} slp  {zombie} zom",
              curses.color_pair(C_VALUE))
        _safe(win, 3, half,
              f"  Load: {la1:.2f} {la5:.2f} {la15:.2f}  Up: {_fmt_uptime(uptime)}",
              curses.color_pair(C_VALUE))
        right_rows = 4

    header_h = max(cpu_rows, right_rows)

    # Divider
    if header_h < h:
        try:
            win.attron(curses.color_pair(C_BORDER))
            win.hline(header_h, 0, curses.ACS_HLINE, w - 1)
            win.attroff(curses.color_pair(C_BORDER))
        except curses.error:
            pass
        header_h += 1

    return header_h


# ── Process table ─────────────────────────────────────────────────────────────

# column definitions: (id, header, width, right_align)
COLUMNS = [
    ("pid",     "PID",     7,  True),
    ("user",    "USER",    9,  False),
    ("pri",     "PRI",     3,  True),
    ("ni",      "NI",      3,  True),
    ("virt",    "VIRT",    7,  True),
    ("res",     "RES",     6,  True),
    ("shr",     "SHR",     5,  True),
    ("s",       "S",       1,  False),
    ("cpu",     "CPU%",    5,  True),
    ("mem",     "MEM%",    5,  True),
    ("time",    "TIME",    7,  False),
    ("thr",     "THR",     3,  True),
    ("rd",      "RD/s",    6,  True),
    ("wr",      "WR/s",    6,  True),
    ("cmd",     "Command", 0,  False),
]

SORT_TO_COL_HDR = {
    "cpu": "CPU%", "mem": "MEM%", "pid": "PID", "name": "Command",
    "time": "TIME", "user": "USER", "state": "S",
    "threads": "THR", "read": "RD/s", "write": "WR/s",
}


def _col_header(w: int) -> str:
    parts = []
    rem = w - 1
    for cid, hdr, cw, right in COLUMNS:
        cw = max(len(hdr), cw) if cw else max(10, rem)
        rem -= cw + 1
        parts.append(hdr.rjust(cw) if right else hdr.ljust(cw))
    return " ".join(parts)


def _proc_line(p: ProcInfo, w: int, prefix: str = "") -> str:
    vals = {
        "pid":  str(p.pid).rjust(7),
        "user": p.username[:9].ljust(9),
        "pri":  str(p.priority).rjust(3),
        "ni":   str(p.nice).rjust(3),
        "virt": _fmt_bytes(p.mem_virt, 7).strip().rjust(7),
        "res":  _fmt_bytes(p.mem_rss,  6).strip().rjust(6),
        "shr":  _fmt_bytes(p.mem_shr,  5).strip().rjust(5),
        "s":    p.status[0],
        "cpu":  f"{p.cpu_pct:5.1f}",
        "mem":  f"{p.mem_pct:5.1f}",
        "time": _fmt_time(time.time() - p.create_time).rjust(7),
        "thr":  str(p.num_threads).rjust(3),
        "rd":   _fmt_bytes(p.io_read,  6).strip().rjust(6),
        "wr":   _fmt_bytes(p.io_write, 6).strip().rjust(6),
        "cmd":  prefix + p.cmdline,
    }
    parts = []
    rem = w - 1
    for cid, hdr, cw, right in COLUMNS:
        cw = max(len(hdr), cw) if cw else max(10, rem)
        rem -= cw + 1
        v = vals.get(cid, "")
        if right:
            parts.append(v[-cw:].rjust(cw))
        else:
            parts.append(v[:cw].ljust(cw))
    return " ".join(parts)


def draw_proc_header(win, row: int, w: int, sort_key: str):
    hdr = _col_header(w)
    hl  = SORT_TO_COL_HDR.get(sort_key, "CPU%")
    pos = hdr.find(hl)

    base = curses.color_pair(C_HEADER) | curses.A_BOLD
    hl_a = curses.color_pair(C_SORT_COL) | curses.A_BOLD

    _clr(win, row, curses.color_pair(C_HEADER))
    if pos >= 0:
        _safe(win, row, 0,   hdr[:pos],           base)
        _safe(win, row, pos, hl,                   hl_a)
        _safe(win, row, pos + len(hl), hdr[pos + len(hl):], base)
    else:
        _safe(win, row, 0, hdr, base)


def draw_proc_panel(win, state: State, top: int) -> list[tuple[ProcInfo, str]]:
    h, w = win.getmaxyx()
    row = top

    draw_proc_header(win, row, w, state.sort_key)
    row += 1

    flat = filter_procs(state.procs, state.filter_str, state.filter_user)
    flat = sort_procs(flat, state.sort_key, state.sort_inv)

    if state.tree_view:
        visible_pairs = build_tree(flat)
    else:
        visible_pairs = [(p, "") for p in flat]

    total       = len(visible_pairs)
    avail_rows  = h - row - 1

    state.scroll   = max(0, min(state.scroll,   max(0, total - avail_rows)))
    state.selected = max(0, min(state.selected, max(0, total - 1)))
    if state.selected < state.scroll:
        state.scroll = state.selected
    elif state.selected >= state.scroll + avail_rows:
        state.scroll = state.selected - avail_rows + 1

    for i, (p, prefix) in enumerate(visible_pairs[state.scroll: state.scroll + avail_rows]):
        abs_i  = state.scroll + i
        is_sel = abs_i == state.selected
        is_tag = p.pid in state.tagged

        if is_sel:
            attr = curses.color_pair(C_PROC_SEL) | curses.A_BOLD
        elif is_tag:
            attr = curses.color_pair(C_PROC_TAG) | curses.A_BOLD
        elif p.status == "Z":
            attr = curses.color_pair(C_PROC_Z)
        elif p.cpu_pct >= 50:
            attr = curses.color_pair(C_PROC_HI) | curses.A_BOLD
        elif p.status == "R":
            attr = curses.color_pair(C_PROC_RUN)
        else:
            attr = curses.color_pair(C_PROC_NORM)

        _clr(win, row)
        _safe(win, row, 0, _proc_line(p, w, prefix), attr)
        row += 1
        if row >= h - 1:
            break

    while row < h - 1:
        _clr(win, row)
        row += 1

    return visible_pairs


# ── Footer ────────────────────────────────────────────────────────────────────

def draw_footer(win, state: State):
    h, w = win.getmaxyx()
    row = h - 1

    if state.searching:
        _clr(win, row, curses.color_pair(C_SEARCH))
        _safe(win, row, 0, f" Search: {state.search_buf}_",
              curses.color_pair(C_SEARCH) | curses.A_BOLD)
        return

    if state.msg and time.time() - state.msg_time < 3:
        _clr(win, row, curses.color_pair(C_SEARCH))
        _safe(win, row, 0, f"  {state.msg}",
              curses.color_pair(C_SEARCH) | curses.A_BOLD)
        return

    fkeys = [
        ("F1","Help"), ("F2","Theme"), ("F3","Search"), ("F4","Filter"),
        ("F5","Tree"), ("F6","SortBy"), ("F9","Kill"), ("F10","Quit"),
    ]
    _clr(win, row)
    x = 0
    for fk, lbl in fkeys:
        _safe(win, row, x, fk,  curses.color_pair(C_SORT_COL) | curses.A_BOLD)
        x += len(fk)
        _safe(win, row, x, lbl, curses.color_pair(C_PROC_NORM))
        x += len(lbl) + 1
        if x >= w - 2:
            break

    parts = []
    if state.filter_str:
        parts.append(f"[/{state.filter_str}]")
    if state.filter_user:
        parts.append(f"[u:{state.filter_user}]")
    if state.sort_inv:
        parts.append("[INV]")
    if state.tree_view:
        parts.append("[TREE]")
    if parts:
        s = " ".join(parts)
        _safe(win, row, w - len(s) - 2, s, curses.color_pair(C_SEARCH))


# ── Help overlay ──────────────────────────────────────────────────────────────

HELP_LINES = [
    ("pytop — interactive process viewer  (psutil)", ""),
    ("", ""),
    ("Navigation", "SECTION"),
    ("  Up/Down / PgUp/PgDn", "Scroll process list"),
    ("  Home / End",           "Jump to first / last"),
    ("  Space",                "Tag / untag process"),
    ("", ""),
    ("Sorting & Filtering", "SECTION"),
    ("  F6 / s",  "Cycle sort column"),
    ("  I",       "Invert sort order"),
    ("  F3 / /",  "Incremental search"),
    ("  F4",      "Clear filter"),
    ("  u",       "Cycle user filter"),
    ("  H",       "Toggle thread display"),
    ("", ""),
    ("Display", "SECTION"),
    ("  F5 / t",  "Toggle tree view"),
    ("  a",       "All CPUs ↔ summary"),
    ("  F2 / C",  "Cycle color theme"),
    ("  + / -",   "Faster / slower refresh"),
    ("", ""),
    ("Actions", "SECTION"),
    ("  F9 / k",  "Send signal to process"),
    ("  e",       "Show process environment"),
    ("", ""),
    ("  F1 / h",        "Toggle this help"),
    ("  F10 / q / Esc", "Quit"),
]


def draw_help(win):
    h, w = win.getmaxyx()
    bh = min(len(HELP_LINES) + 4, h - 2)
    bw = min(62, w - 4)
    sy = (h - bh) // 2
    sx = (w - bw) // 2

    for r in range(bh):
        try:
            win.hline(sy + r, sx, " ", bw, curses.color_pair(C_HEADER) | curses.A_REVERSE)
        except curses.error:
            pass

    title = " Help — F1/h to close "
    _safe(win, sy, sx + (bw - len(title)) // 2, title,
          curses.color_pair(C_HEADER_HL) | curses.A_BOLD)

    for i, (key, desc) in enumerate(HELP_LINES):
        r = sy + 2 + i
        if r >= sy + bh - 1:
            break
        if not key and not desc:
            continue
        if desc == "SECTION":
            _safe(win, r, sx + 2, key,
                  curses.color_pair(C_HEADER_HL) | curses.A_BOLD | curses.A_UNDERLINE)
        else:
            _safe(win, r, sx + 2, key,  curses.color_pair(C_HELP_KEY)  | curses.A_BOLD)
            _safe(win, r, sx + 26, desc, curses.color_pair(C_HELP_DESC))


# ── Kill dialog ───────────────────────────────────────────────────────────────

SIGNALS = [
    (15, "SIGTERM"), (9, "SIGKILL"), (1, "SIGHUP"), (2, "SIGINT"),
    (3, "SIGQUIT"), (19, "SIGSTOP"), (18, "SIGCONT"), (6, "SIGABRT"),
    (10, "SIGUSR1"), (12, "SIGUSR2"),
]


def draw_kill_dialog(win, state: State, proc: Optional[ProcInfo]):
    h, w = win.getmaxyx()
    bh, bw = 16, 46
    sy = (h - bh) // 2
    sx = (w - bw) // 2

    for r in range(bh):
        try:
            win.hline(sy + r, sx, " ", bw, curses.color_pair(C_BORDER) | curses.A_REVERSE)
        except curses.error:
            pass

    name_s = f"{proc.name}({proc.pid})" if proc else "?"
    title  = f" Kill: {name_s} "
    _safe(win, sy, sx + max(0, (bw - len(title)) // 2), title,
          curses.color_pair(C_HEADER_HL) | curses.A_BOLD)
    _safe(win, sy + 2, sx + 3, "Choose signal:", curses.color_pair(C_LABEL) | curses.A_BOLD)

    for i, (sig, name) in enumerate(SIGNALS):
        r   = sy + 3 + i
        sel = sig == state.kill_sig
        attr = (curses.color_pair(C_PROC_SEL) | curses.A_BOLD) if sel \
               else curses.color_pair(C_PROC_NORM)
        _safe(win, r, sx + 5, f"{sig:2d}  {name:<12}", attr)

    _safe(win, sy + bh - 2, sx + 3, "Enter=send  Esc=cancel  ↑↓=select",
          curses.color_pair(C_HELP_DESC))


# ── Env viewer ────────────────────────────────────────────────────────────────

def draw_env(win, state: State, proc: Optional[ProcInfo]):
    h, w = win.getmaxyx()
    bh = h - 4
    bw = w - 6
    sy, sx = 2, 3

    for r in range(bh):
        try:
            win.hline(sy + r, sx, " ", bw, curses.color_pair(C_BORDER) | curses.A_REVERSE)
        except curses.error:
            pass

    name_s = f"{proc.name}({proc.pid})" if proc else "?"
    title  = f" Environment: {name_s} — Esc to close "
    _safe(win, sy, sx + (bw - len(title)) // 2, title,
          curses.color_pair(C_HEADER_HL) | curses.A_BOLD)

    lines   = state.env_lines
    visible = bh - 3
    offset  = state.env_scroll

    for i, line in enumerate(lines[offset: offset + visible]):
        _safe(win, sy + 2 + i, sx + 2, line[:bw - 4],
              curses.color_pair(C_PROC_NORM))

    scroll_s = f" {offset + 1}-{min(offset + visible, len(lines))}/{len(lines)} ↑↓ "
    _safe(win, sy + bh - 1, sx + bw - len(scroll_s) - 2, scroll_s,
          curses.color_pair(C_SORT_COL))


# ── Input handling ────────────────────────────────────────────────────────────

def handle_key(key: int, state: State, visible_pairs: list) -> bool:
    """Return False to quit."""
    total = len(visible_pairs)

    # Search mode
    if state.searching:
        if key in (curses.KEY_ENTER, 10, 13):
            state.filter_str = state.search_buf
            state.searching  = False
        elif key == 27:
            state.searching  = False
            state.search_buf = state.filter_str
        elif key in (curses.KEY_BACKSPACE, 127, 8):
            state.search_buf = state.search_buf[:-1]
            state.filter_str = state.search_buf
        elif 32 <= key < 127:
            state.search_buf += chr(key)
            state.filter_str  = state.search_buf
        return True

    # Kill dialog
    if state.show_kill:
        if key in (curses.KEY_ENTER, 10, 13):
            if visible_pairs and 0 <= state.selected < total:
                proc, _ = visible_pairs[state.selected]
                try:
                    os.kill(proc.pid, state.kill_sig)
                    sig_n = next((n for s, n in SIGNALS if s == state.kill_sig), str(state.kill_sig))
                    state.msg = f"Sent {sig_n} to PID {proc.pid} ({proc.name})"
                except PermissionError:
                    state.msg = f"Permission denied: cannot kill PID {proc.pid}"
                except ProcessLookupError:
                    state.msg = f"PID {proc.pid} no longer exists"
                state.msg_time = time.time()
            state.show_kill = False
        elif key == 27:
            state.show_kill = False
        elif key == curses.KEY_UP:
            idx = next((i for i, (s, _) in enumerate(SIGNALS) if s == state.kill_sig), 0)
            state.kill_sig = SIGNALS[max(0, idx - 1)][0]
        elif key == curses.KEY_DOWN:
            idx = next((i for i, (s, _) in enumerate(SIGNALS) if s == state.kill_sig), 0)
            state.kill_sig = SIGNALS[min(len(SIGNALS) - 1, idx + 1)][0]
        return True

    # Env viewer
    if state.show_env:
        if key == 27 or key == ord("q"):
            state.show_env = False
        elif key == curses.KEY_UP:
            state.env_scroll = max(0, state.env_scroll - 1)
        elif key == curses.KEY_DOWN:
            state.env_scroll = min(max(0, len(state.env_lines) - 1), state.env_scroll + 1)
        elif key == curses.KEY_PPAGE:
            state.env_scroll = max(0, state.env_scroll - 20)
        elif key == curses.KEY_NPAGE:
            state.env_scroll = min(max(0, len(state.env_lines) - 20), state.env_scroll + 20)
        return True

    # Help overlay
    if state.show_help:
        if key in (27, ord("h"), curses.KEY_F1, curses.KEY_F10, ord("q")):
            state.show_help = False
        return True

    # Normal mode
    if key in (ord("q"), ord("Q"), curses.KEY_F10):
        return False

    elif key in (curses.KEY_F1, ord("h")):
        state.show_help = not state.show_help

    elif key in (curses.KEY_F2, ord("C")):
        state.theme = (state.theme + 1) % len(THEMES)
        init_colors(state.theme)

    elif key in (curses.KEY_F3, ord("/")):
        state.searching  = True
        state.search_buf = state.filter_str

    elif key == curses.KEY_F4:
        state.filter_str  = ""
        state.filter_user = ""

    elif key in (curses.KEY_F5, ord("t")):
        state.tree_view = not state.tree_view

    elif key in (curses.KEY_F6, ord("s")):
        idx = SORT_KEYS.index(state.sort_key)
        state.sort_key = SORT_KEYS[(idx + 1) % len(SORT_KEYS)]

    elif key in (curses.KEY_F9, ord("k")):
        state.show_kill = True
        state.kill_sig  = 15

    elif key == ord("I"):
        state.sort_inv = not state.sort_inv

    elif key == ord("H"):
        state.show_threads = not state.show_threads

    elif key == ord("a"):
        state.all_cpus = not state.all_cpus

    elif key == ord("u"):
        users = sorted({p.username for p in state.procs})
        if not state.filter_user:
            state.filter_user = users[0] if users else ""
        else:
            try:
                idx = users.index(state.filter_user)
                nxt = (idx + 1) % len(users)
                state.filter_user = "" if nxt == 0 else users[nxt]
            except ValueError:
                state.filter_user = ""

    elif key == ord("e"):
        if visible_pairs and 0 <= state.selected < total:
            proc, _ = visible_pairs[state.selected]
            try:
                p = psutil.Process(proc.pid)
                env = p.environ()
                state.env_lines = sorted(f"{k}={v}" for k, v in env.items())
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                state.env_lines = ["(access denied)"]
            state.env_scroll = 0
            state.show_env   = True

    elif key == curses.KEY_UP:
        state.selected = max(0, state.selected - 1)
    elif key == curses.KEY_DOWN:
        state.selected = min(total - 1, state.selected + 1)
    elif key == curses.KEY_PPAGE:
        state.selected = max(0, state.selected - 20)
        state.scroll   = max(0, state.scroll   - 20)
    elif key == curses.KEY_NPAGE:
        state.selected = min(total - 1, state.selected + 20)
    elif key == curses.KEY_HOME:
        state.selected = 0
        state.scroll   = 0
    elif key == curses.KEY_END:
        state.selected = max(0, total - 1)
    elif key == ord(" "):
        if visible_pairs and 0 <= state.selected < total:
            p, _ = visible_pairs[state.selected]
            state.tagged ^= {p.pid}

    elif key == ord("+"):
        state.refresh_ms = min(10000, state.refresh_ms + 250)
    elif key == ord("-"):
        state.refresh_ms = max(250,   state.refresh_ms - 250)

    return True


# ── Main loop ─────────────────────────────────────────────────────────────────

def _refresh(state: State):
    state.procs, state.prev_io = collect_processes(state.prev_io)
    state.cpu_pcts  = psutil.cpu_percent(percpu=True)
    state.meminfo   = psutil.virtual_memory()
    state.swapinfo  = psutil.swap_memory()
    state.loadavg   = psutil.getloadavg()


def main(stdscr):
    curses.curs_set(0)
    stdscr.nodelay(True)
    stdscr.timeout(100)
    init_colors(0)

    state = State(boot_time=psutil.boot_time())

    # Warm up cpu_percent (first call returns 0.0 per psutil docs)
    psutil.cpu_percent(percpu=True)
    _refresh(state)
    state.last_tick = time.monotonic()

    visible_pairs: list = []

    while True:
        now     = time.monotonic()
        elapsed = now - state.last_tick

        if elapsed * 1000 >= state.refresh_ms:
            state.last_tick = now
            _refresh(state)

        stdscr.erase()
        try:
            hdr_rows      = draw_header(stdscr, state)
            visible_pairs = draw_proc_panel(stdscr, state, hdr_rows)
            draw_footer(stdscr, state)

            # Overlays
            if state.show_kill:
                proc = visible_pairs[state.selected][0] \
                       if visible_pairs and state.selected < len(visible_pairs) else None
                draw_kill_dialog(stdscr, state, proc)

            if state.show_env:
                proc = visible_pairs[state.selected][0] \
                       if visible_pairs and state.selected < len(visible_pairs) else None
                draw_env(stdscr, state, proc)

            if state.show_help:
                draw_help(stdscr)
        except curses.error:
            pass

        stdscr.refresh()

        key = stdscr.getch()
        if key != -1:
            if not handle_key(key, state, visible_pairs):
                break


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    if "-h" in sys.argv or "--help" in sys.argv:
        print(__doc__)
        sys.exit(0)

    if os.name != "posix":
        print("pytop currently supports Linux/POSIX only.", file=sys.stderr)
        sys.exit(1)

    try:
        curses.wrapper(main)
    except KeyboardInterrupt:
        pass
