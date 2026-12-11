"""Guards for demos/media/record_demo.py: the Demo C cast stays readable, and
nothing from the recording machine can reach the published GIF."""
import importlib.util
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "examples" / "image-search" / "demos" / "media" / "record_demo.py"


@pytest.fixture(scope="module")
def rec():
    spec = importlib.util.spec_from_file_location("record_demo", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module   # @dataclass resolves annotations via sys.modules
    spec.loader.exec_module(module)
    return module


def fake_output() -> str:
    """The shape of Demo C's output: banners, a preamble, lines per step."""
    lines = ["\n=== 0. compute node with middleware up — CANN runtime NOT installed ===\n",
             "environment reset — fresh machine (no CANN runtime env installed)\n",
             "provisioned: mysql, redis, kafka reachable\n"]
    for step in (1, 2, 3, 4, 5, 6, 7):
        lines.append(f"\n=== {step}. step {step} title ===\n"
                     "$ compoundops deploy --env test --mode apply\n")
        if step == 6:
            lines.append("blocked by failing high-severity preflight check(s) "
                         "from recalled experience — EXP-0001\n")
        lines.append(f"  output: step {step} line\n")
    lines.append("\nDemo C complete: the incident became a verified experience\n")
    return "".join(lines)


def as_chunks(text: str, size: int = 7) -> list[tuple[float, str]]:
    """Timestamped chunks; small sizes cut banner lines in half."""
    return [(i * 0.01, text[i:i + size]) for i in range(0, len(text), size)]


def test_split_scenes_follows_the_step_banners(rec):
    scenes = rec.split_scenes(fake_output())
    assert [caption for caption, _ in scenes] == [scene.caption for scene in rec.SCENES]
    first, repeat, last = scenes[0][1], scenes[4][1], scenes[-1][1]
    assert "environment reset" in first and "output: step 1 line" in first
    assert "output: step 5 line" in repeat and "output: step 6 line" in repeat
    assert "Demo C complete" in last
    assert all("=== " not in body for _, body in scenes)


def test_split_scenes_refuses_steps_the_scenes_do_not_match(rec):
    with pytest.raises(ValueError, match="demo steps changed"):
        rec.split_scenes(fake_output().replace("=== 7. step 7 title ===",
                                               "=== 8. step 8 title ==="))


def test_pace_clears_the_screen_and_shows_each_caption_once(rec):
    events, _ = rec.pace(as_chunks(fake_output()))
    pieces = [piece for _, piece in events]
    assert pieces[0] == rec.CLEAR
    bars = [piece for piece in pieces if piece.startswith(rec.CAPTION)]
    assert bars == [f"{rec.CAPTION} {scene.caption.ljust(rec.COLS - 2)} {rec.RESET}\n"
                    for scene in rec.SCENES]
    assert all(len(scene.caption) <= rec.COLS - 2 for scene in rec.SCENES)


def test_pace_holds_longest_on_the_blocked_deploy(rec):
    events, _ = rec.pace(as_chunks(fake_output()))
    gaps = [(events[index + 1][0] - events[index][0], events[index][1])
            for index in range(len(events) - 1)]
    command = next(gap for gap, piece in gaps if piece.startswith(rec.COMMAND_PREFIX))
    blocked = next(gap for gap, piece in gaps if rec.KEY_LINE in piece)
    timing = rec.PROFILES["gif"]
    assert command == pytest.approx(timing["command_pause"])
    assert blocked == pytest.approx(timing["key_hold"]) and blocked > command


def test_pace_wraps_a_long_line_at_word_boundaries(rec):
    line = ("blocked by failing high-severity preflight check(s) from recalled experience — "
            "EXP-0001: CANN runtime environment must be present before deploy. Fix the underlying "
            "condition or pass --accept-risks to proceed anyway\n")
    text = fake_output().replace("  output: step 1 line\n", line)
    events, _ = rec.pace(as_chunks(text))
    piece = next(piece for _, piece in events if "EXP-0001: CANN" in piece)
    rows = piece.replace("\x1b[1m", "").replace(rec.RESET, "").rstrip("\n").split("\n")
    assert all(len(row) <= rec.COLS for row in rows), rows
    assert rows[0].endswith(" —") and rows[1].startswith("    EXP-0001:")
    assert rows[2].startswith("    underlying")
    assert piece.startswith("\x1b[1m") and piece.rstrip("\n").endswith(rec.RESET)


def test_pace_indents_wrapped_rows_by_four_spaces(rec):
    path = "~/image-search/.ops/runs/run-1/evidence/service-vector-search-logs.txt"
    text = fake_output().replace("  output: step 1 line\n", f"  run record: {path}\n")
    events, _ = rec.pace(as_chunks(text))
    piece = next(piece for _, piece in events if piece.startswith("  run record:"))
    assert piece == f"  run record:\n    {path}\n"


def test_wrap_line_never_cuts_a_token(rec):
    path = "~/image-search/.ops/runs/run-20261211-073156-e30b/evidence/diagnose-report.md"
    assert rec.wrap_line(f"  report: {path}") == ["  report:", path]
    token = "a" * 79
    assert rec.wrap_line(f"  {token}") == [token]   # a first row gives up its indent too


def test_every_profile_stays_inside_its_time_limit(rec):
    totals = {}
    for profile, timing in rec.PROFILES.items():
        events, totals[profile] = rec.pace(as_chunks(fake_output()), profile=profile)
        # No clamp: the longest gap is still the full hold on the blocked deploy.
        gaps = [later - earlier for (earlier, _), (later, _) in zip(events, events[1:])]
        assert max(gaps) == pytest.approx(timing["key_hold"])
        assert totals[profile] <= timing["max_total"]
    assert totals["video"] > totals["gif"]


def test_pace_scales_down_when_the_demo_runs_too_long(rec):
    text = fake_output().replace("  output: step 1 line\n", "  output: a line\n" * 2000)
    events, total = rec.pace(as_chunks(text))
    assert total == rec.PROFILES["gif"]["max_total"]
    assert [at for at, _ in events] == sorted(at for at, _ in events)


def test_scrub_shortens_the_project_path(rec):
    out = rec.scrub("/tmp/compoundops-demo-abc/image-search/.ops/runs/run-1\n",
                    {"/tmp/compoundops-demo-abc/image-search": "~/image-search"}, [])
    assert out == "~/image-search/.ops/runs/run-1\n"


def test_scrub_refuses_to_pass_on_local_identifiers(rec):
    with pytest.raises(ValueError, match="would leak"):
        rec.scrub("run record: /home/someone/x\n", {}, ["/home/someone"])


def test_write_cast_writes_a_v2_header_and_timed_output_events(rec, tmp_path):
    cast = tmp_path / "x.cast"
    rec.write_cast(cast, [(0.0, "a\n"), (0.5, "\x1b[1mhi\x1b[0m"), (0.6, "b\r\nc\n")],
                   cols=80, rows=24)
    header, first, second, third = (json.loads(line)
                                    for line in cast.read_text(encoding="utf-8").splitlines())
    assert (header["version"], header["width"], header["height"]) == (2, 80, 24)
    assert first == [0.0, "o", "a\r\n"]
    assert second == [0.5, "o", "\x1b[1mhi\x1b[0m"]
    assert third == [0.6, "o", "b\r\nc\r\n"]


@pytest.mark.skipif(not hasattr(os, "openpty"), reason="needs a pseudo-terminal")
def test_capture_records_a_command_under_a_pty(rec, tmp_path):
    chunks = rec.capture(["sh", "-c", "printf 'hello\\nworld\\n'"], tmp_path,
                         {"PATH": os.environ["PATH"]}, timeout=30)
    text = "".join(data for _, data in chunks)
    assert text.replace("\r\n", "\n") == "hello\nworld\n"
    assert all(at >= 0 for at, _ in chunks)


@pytest.mark.skipif(not hasattr(os, "openpty"), reason="needs a pseudo-terminal")
def test_record_demo_c_shows_the_block_scene_without_local_paths(rec, tmp_path):
    cast = tmp_path / "demo-c.cast"
    info = rec.record(cast)
    lines = cast.read_text(encoding="utf-8").splitlines()
    header = json.loads(lines[0])
    assert (header["width"], header["height"]) == (rec.COLS, rec.ROWS)
    text = "".join(json.loads(line)[2] for line in lines[1:])
    assert "health image-search/test: READY" in text
    assert "blocked by failing high-severity preflight check" in text
    assert "EXP-0001 verified" in text
    assert "~/image-search/.ops/runs/" in text and "=== " not in text
    home_and_temp = Path(tempfile.gettempdir()) / "compoundops-demo-x"
    for forbidden in rec.local_identifiers(home_and_temp):
        assert forbidden not in text, "a path of the recording machine reached the cast"
    assert "\n" not in text.replace("\r\n", ""), "a bare newline in the cast"
    assert "�" not in text, "UTF-8 replacement character in the cast"
    plain = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)   # without colours and cursor codes
    wide = [row for row in plain.split("\r\n") if len(row) > rec.COLS]
    assert not wide, wide
    assert "\\$ compoundops" not in text, "the demo echoes commands as '\\$ compoundops'"
    assert text.count("$ compoundops ") == 8
    assert info["scenes"] == len(rec.SCENES)
    assert 0 < info["duration"] <= rec.PROFILES["gif"]["max_total"]


def test_record_refuses_to_write_a_cast_with_a_local_path(rec, tmp_path, monkeypatch):
    leaked = fake_output() + f"run record: {Path.home()}/x\n"
    monkeypatch.setattr(rec, "capture", lambda *args, **kwargs: [(0.0, leaked)])
    cast = tmp_path / "leak.cast"
    with pytest.raises(ValueError, match="would leak"):
        rec.record(cast)
    assert not cast.exists()
