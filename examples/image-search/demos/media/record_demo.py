#!/usr/bin/env python3
"""Record Demo C and re-time it into a readable asciicast (version 2).

The demo itself finishes in about two seconds, far too fast to follow. This
tool runs it under a pseudo-terminal, cuts the output at the demo's step
banners and writes a paced cast: one highlighted caption per scene, a short
pause after every line, a longer one after each command.

    python3 demos/media/record_demo.py --out demo-c.cast --rows 17
    python3 demos/media/record_demo.py --out demo-c-video.cast --profile video

The text in the cast is the demo's real output. Two edits: the project path
is shortened to ~/image-search so that no directory of the recording machine
appears, and lines longer than the terminal are wrapped at word boundaries.
"""
from __future__ import annotations

import argparse
import codecs
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from dataclasses import dataclass
from pathlib import Path

EXAMPLE = Path(__file__).resolve().parents[2]
REPO_ROOT = EXAMPLE.parents[1]
COLS, ROWS = 80, 21
CLEAR = "\x1b[2J\x1b[3J\x1b[H"  # screen and scrollback, cursor home
CAPTION = "\x1b[1m\x1b[7m"      # bold, reverse video
RESET = "\x1b[0m"
STEP_RE = re.compile(r"^=== (\d+)\. (.*) ===$", re.M)
COMMAND_PREFIX = "$ compoundops"
KEY_LINE = "blocked by failing high-severity preflight check"


@dataclass(frozen=True)
class Scene:
    """Demo steps that are shown under one caption."""

    steps: tuple[int, ...]
    caption: str


SCENES = (
    Scene((1,), "1/6  A node is missing a runtime. Deploy anyway — it fails part-way"),
    Scene((2,), "2/6  Diagnose from evidence: the log tail names the missing runtime"),
    Scene((3,), "3/6  Fix the environment, redeploy, verify — READY"),
    Scene((4,), "4/6  learn captures a candidate experience; a human reviews and verifies it"),
    Scene((5, 6), "5/6  Same fault again — the next deploy is BLOCKED before anything runs"),
    Scene((7,), "6/6  Fix again and deploy: the incident became a check"),
)

# Seconds between output events. `gif` is tuned for the README, `video` for the
# 60-90 second clip that goes with the launch posts. `caption_hold` is how long
# a scene's caption stands alone before its first line; `tail_hold` is how long
# the finished scene stays before the next one clears the screen.
PROFILES = {
    "gif": dict(caption_hold=0.8, line_pause=0.12, command_pause=0.7,
                tail_hold=2.5, key_hold=3.5, max_total=55.0),
    "video": dict(caption_hold=1.5, line_pause=0.6, command_pause=1.5,
                  tail_hold=3.0, key_hold=6.0, max_total=85.0),
}


def split_scenes(text: str, scenes: tuple[Scene, ...] = SCENES) -> list[tuple[str, str]]:
    """Cut Demo C output at its step banners into [(caption, body)].

    Banners (`=== N. title ===`) and the blank lines around them are removed.
    Step 0 (resetting the simulated machine) and anything before it open the
    first scene; the closing lines after the last banner stay with the scene
    that owns that step. Raises ValueError when the demo's steps no longer
    match `scenes`, so a changed demo is never recorded with output silently
    dropped.
    """
    banners = list(STEP_RE.finditer(text))
    if not banners:
        raise ValueError("no step banner (=== N. title ===) in the demo output")
    bodies: dict[int, str] = {}
    for index, banner in enumerate(banners):
        end = banners[index + 1].start() if index + 1 < len(banners) else len(text)
        body = text[banner.end():end].strip("\n")
        bodies[int(banner.group(1))] = body + "\n" if body else ""
    opening = (text[: banners[0].start()] + bodies.pop(0, "")).strip("\n")
    covered = {step for scene in scenes for step in scene.steps}
    if set(bodies) != covered:
        raise ValueError(
            f"demo steps changed (uncovered {sorted(set(bodies) - covered)}, "
            f"missing {sorted(covered - set(bodies))}); update SCENES")
    result = []
    for number, scene in enumerate(scenes):
        body = "\n".join(bodies[step] for step in scene.steps)   # a blank line between steps
        result.append((scene.caption, opening + "\n" + body if opening and number == 0
                       else body))
    return result


def wrap_line(line: str, cols: int = COLS) -> list[str]:
    """Break an output line longer than the terminal at word boundaries.

    Wrapped rows are indented by four spaces so that they read as part of
    the line above. A token is never cut: one that does not fit next to the
    indent loses the indent, and the terminal wraps anything still too long.
    """
    if len(line) <= cols:
        return [line]
    text = line.lstrip()
    indent = line[:len(line) - len(text)]
    rows = textwrap.wrap(text, width=cols, initial_indent=indent,
                         subsequent_indent="    ", break_long_words=False,
                         break_on_hyphens=False) or [line]
    return [row.lstrip() if len(row) > cols else row for row in rows]


def pace(chunks: list[tuple[float, str]], scenes: tuple[Scene, ...] = SCENES,
         profile: str = "gif", cols: int = COLS) -> tuple[list[tuple[float, str]], float]:
    """Turn captured output into [(seconds, text)] events and their total time."""
    timing = PROFILES[profile]
    text = "".join(data for _, data in chunks).replace("\r\n", "\n")
    events: list[tuple[float, str]] = []
    now = 0.0

    def emit(piece: str, pause: float) -> None:
        nonlocal now
        events.append((round(now, 3), piece))
        now += pause

    for caption, body in split_scenes(text, scenes):
        emit(CLEAR, 0.01)
        emit(f"{CAPTION} {caption.ljust(cols - 2)} {RESET}\n", timing["caption_hold"])
        for line in body.splitlines(keepends=True):
            if line.startswith(COMMAND_PREFIX):
                pause = timing["command_pause"]
            elif KEY_LINE in line:
                pause = timing["key_hold"]
            else:
                pause = timing["line_pause"] if line.strip() else timing["line_pause"] / 2
            rows = wrap_line(line.rstrip("\n"), cols)
            if KEY_LINE in line:
                rows = [f"\x1b[1m{row}\x1b[0m" for row in rows]   # bold: the line the demo is about
            emit("\n".join(rows) + "\n", pause)
        now += timing["tail_hold"]
    total = now
    if total > timing["max_total"]:
        events = [(round(at * timing["max_total"] / total, 3), piece)
                  for at, piece in events]
        total = timing["max_total"]
    return events, round(total, 3)


def scrub(text: str, replacements: dict[str, str], forbidden: list[str]) -> str:
    """Apply `replacements`, then refuse any `forbidden` string that is left."""
    for old, new in replacements.items():
        text = text.replace(old, new)
    leaked = sorted({word for word in forbidden if word and word in text})
    if leaked:
        raise ValueError(f"local identifiers would leak into the demo: {leaked}")
    return text


def local_identifiers(scratch: Path) -> list[str]:
    """Path fragments of the recording machine that must not reach the cast."""
    tempdir = Path(tempfile.gettempdir())
    return [str(scratch), str(scratch.parent), str(tempdir),
            str(tempdir.resolve()), str(Path.home())]


def capture(argv: list[str], cwd: Path, env: dict[str, str], cols: int = COLS,
            rows: int = ROWS, timeout: float = 120.0) -> list[tuple[float, str]]:
    """Run argv under a pseudo-terminal of cols x rows; return [(seconds, text)]."""
    import fcntl      # POSIX only: imported here so the pure half imports anywhere
    import pty
    import select
    import struct
    import termios

    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    chunks: list[tuple[float, str]] = []
    started = time.monotonic()
    proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=slave, stdout=slave,
                            stderr=slave, start_new_session=True)
    os.close(slave)
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    try:
        while True:
            if time.monotonic() - started > timeout:
                raise TimeoutError(f"{' '.join(argv)} did not finish in {timeout}s")
            ready, _, _ = select.select([master], [], [], 0.1)
            if not ready:
                if proc.poll() is not None:
                    break           # the demo exited and nothing more arrived
                continue
            try:
                data = os.read(master, 65536)
            except OSError:        # EIO: the child closed its side
                break
            if not data:
                break
            text = decoder.decode(data)
            if text:
                chunks.append((time.monotonic() - started, text))
        tail = decoder.decode(b"", final=True)
        if tail:
            chunks.append((time.monotonic() - started, tail))
        proc.wait(timeout=timeout)
    finally:
        os.close(master)
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(f"{' '.join(argv)} exited with status {proc.returncode}")
    return chunks


def write_cast(path: Path, events: list[tuple[float, str]], cols: int, rows: int) -> None:
    """Write an asciicast v2 file: one JSON header line, then [time, "o", text].

    Every newline is written as CR LF: on a bare LF a terminal moves down one
    line but stays in its column, so the next line would start mid-row.
    """
    header = {"version": 2, "width": cols, "height": rows,
              "timestamp": int(time.time()),
              "env": {"SHELL": "/bin/sh", "TERM": "xterm-256color"}}
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(header) + "\n")
        for at, piece in events:
            text = piece.replace("\r\n", "\n").replace("\n", "\r\n")
            handle.write(json.dumps([at, "o", text], ensure_ascii=False) + "\n")


def record(out: Path, profile: str = "gif", cols: int = COLS,
           rows: int = ROWS) -> dict:
    """Record Demo C from a scratch copy of the example; write a paced cast."""
    scratch = Path(tempfile.mkdtemp(prefix="compoundops-demo-")).resolve()
    project = scratch / "image-search"
    env = {key: value for key, value in os.environ.items()
           if key != "COMPOUNDOPS" and not key.startswith("COMPOUNDOPS_")}
    env.update(COMPOUNDOPS=f"{sys.executable} -m compoundops",
               PYTHONPATH=str(REPO_ROOT / "src"), TERM="xterm-256color",
               COLUMNS=str(cols), LINES=str(rows))
    try:
        shutil.copytree(EXAMPLE, project)
        chunks = capture(["sh", "demos/run-demo-c.sh"], project, env, cols, rows)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    text = "".join(data for _, data in chunks).replace("\r\n", "\n")
    text = scrub(text, {str(project): "~/image-search"}, local_identifiers(scratch))
    events, total = pace([(0.0, text)], profile=profile, cols=cols)
    out.parent.mkdir(parents=True, exist_ok=True)
    write_cast(out, events, cols, rows)
    return {"events": len(events), "duration": total, "scenes": len(split_scenes(text))}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="cast file to write")
    parser.add_argument("--profile", choices=sorted(PROFILES), default="gif")
    parser.add_argument("--cols", type=int, default=COLS)
    parser.add_argument("--rows", type=int, default=ROWS)
    args = parser.parse_args(argv)
    info = record(args.out, args.profile, args.cols, args.rows)
    print(f"{args.out}: {info['scenes']} scenes, {info['events']} events, "
          f"{info['duration']} s ({args.profile} profile)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
