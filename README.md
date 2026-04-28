# pytop

An `htop`-like interactive process monitor written in pure Python, for machines that don't have htop installed.

![screenshot placeholder](https://img.shields.io/badge/python-3.6%2B-blue)

## Features

- **Per-CPU core bars** with colour-coded utilisation (green → yellow → red)
- **Memory & Swap bars** showing used / cached / total
- **Full process table**: PID, USER, PRI, NI, VIRT, RES, SHR, S, CPU%, MEM%, TIME, THR, RD/s, WR/s, Command
- **Live sorting** by CPU%, MEM%, PID, Name, Time, User, State, Threads, IO
- **Incremental search** — filter by process name or command line
- **User filter** — cycle through all users with `u`
- **Tree view** — parent/child process hierarchy
- **Kill dialog** — send any signal (SIGTERM, SIGKILL, SIGHUP, …) to a process
- **Environment viewer** — inspect a process's environment variables
- **Tag multiple processes** with Space
- **Three colour themes**: default (green), monochrome, ocean (blue)
- **Adjustable refresh rate** (`+` / `-`)
- Zero system dependencies beyond Python 3.6+ and `psutil`

## Requirements

```
Python >= 3.10   (uses structural pattern matching; 3.6 fallback: replace match/case)
psutil >= 5.9
```

## Installation

```bash
pip install psutil
curl -O https://raw.githubusercontent.com/chaychuakip-a11y/pytop/main/pytop.py
chmod +x pytop.py
./pytop.py
```

Or clone the repo:

```bash
git clone https://github.com/chaychuakip-a11y/pytop.git
cd pytop
pip install psutil
python3 pytop.py
```

## Keyboard shortcuts

| Key | Action |
|-----|--------|
| `F1` / `h` | Toggle help overlay |
| `F2` / `C` | Cycle colour theme |
| `F3` / `/` | Incremental search / filter |
| `F4` | Clear filter |
| `F5` / `t` | Toggle tree view |
| `F6` / `s` | Cycle sort column |
| `F9` / `k` | Kill / send signal to selected process |
| `F10` / `q` | Quit |
| `↑` `↓` | Move selection |
| `PgUp` `PgDn` | Page scroll |
| `Home` / `End` | Jump to first / last process |
| `Space` | Tag / untag selected process |
| `u` | Cycle user filter |
| `I` | Invert sort order |
| `a` | Toggle all CPUs / summary bar |
| `H` | Toggle thread display |
| `e` | Show environment variables of selected process |
| `+` / `-` | Increase / decrease refresh interval (250 ms steps) |

## Colour legend (CPU bars)

| Colour | Meaning |
|--------|---------|
| Green  | < 50 % utilisation |
| Yellow | 50 – 80 % |
| Red    | > 80 % |

Memory bar: solid = used, dotted = cached/buffers

## Why not just install htop?

On locked-down servers, embedded systems, minimal containers, or CI environments you may not have package manager access.  `pytop` needs only a Python interpreter (3.10+) and one pip package.

## License

MIT
