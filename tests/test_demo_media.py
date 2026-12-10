"""Guards for demos/media/record_demo.py: the Demo C cast stays readable, and
nothing from the recording machine can reach the published GIF."""
import importlib.util
import sys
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
    assert bars == [f"{rec.CAPTION} {scene.caption.ljust(rec.COLS - 3)} {rec.RESET}\n"
                    for scene in rec.SCENES]
    assert all(len(scene.caption) <= rec.COLS - 3 for scene in rec.SCENES)


def test_pace_holds_longest_on_the_blocked_deploy(rec):
    events, _ = rec.pace(as_chunks(fake_output()))
    gaps = [(events[index + 1][0] - events[index][0], events[index][1])
            for index in range(len(events) - 1)]
    command = next(gap for gap, piece in gaps if piece.startswith(rec.COMMAND_PREFIX))
    blocked = next(gap for gap, piece in gaps if rec.KEY_LINE in piece)
    timing = rec.PROFILES["gif"]
    assert command == pytest.approx(timing["command_pause"])
    assert blocked == pytest.approx(timing["key_hold"]) and blocked > command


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
        rec.scrub("run record: /Users/someone/x\n", {}, ["/Users/someone"])
