"""The scene player (kokopelli/stage/play.py) against the fake scene server: beats on the right frame, the look-alike
playing only its own beats, eyes that turn no faster than allowed, and the files a clip is made of."""
import unittest

try:
    import unrealcv  # noqa: F401
except ImportError:
    raise unittest.SkipTest("needs unrealcv; run with simworld/.venv") from None

import json
import shutil

import numpy as np
import pytest

from kokopelli.stage import play
from kokopelli.stage.scene import Scene
from tests.loop.fake_unrealcv import FakeUnrealCV
from tests.stage.fake_stage import FakeStageServer
from tests.stage.test_scene import small

STRANGER, ANA = "GEN_BP_Pedestrian_0", "GEN_BP_Pedestrian_1"
pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="the clip's film needs ffmpeg")


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(play, "WARM_S", 2.0)


@pytest.fixture
def server():
    with FakeStageServer() as fake:
        yield fake


def record(server, tmp_path, scene=None, name="clip"):
    scene = scene or Scene(**small())
    meta = play.record(scene, tmp_path / name, port=server.port)
    return scene, tmp_path / name, meta


def rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_a_clip_has_every_frame_and_says_no_model_made_it(server, tmp_path):
    scene, out, meta = record(server, tmp_path)
    assert meta["frames"] == scene.frames == 20
    assert meta["warnings"] == ["no CITY_ actors on the server: the scene is filmed on an empty plain"], "the fake has no city"
    for folder, suffix in (("rgb", "png"), ("depth", "npy"), ("segmentation", "png")):
        assert sorted(p.name for p in (out / folder).iterdir()) == [f"{k:04d}.{suffix}" for k in range(20)]
    assert not (out / "raw").exists()
    assert (out / "rgb.mp4").stat().st_size > 0
    sidecar = json.loads((out / "rgb.mp4.json").read_text())
    assert sidecar["model"] is None and "Unreal" in sidecar["made_by"] and sidecar["frames"] == 20
    assert meta["model"] is None and meta["actors"] == {"agent": "GEN_BP_Humanoid_0", "stranger": STRANGER, "ana": ANA}
    assert json.loads((out / "scene.json").read_text()) == json.loads(scene.model_dump_json())
    assert len(rows(out / "poses.jsonl")) == 20 and np.load(out / "depth" / "0000.npy").shape == (48, 64)


def test_bodies_and_held_items_are_set_before_mask_colours(server, tmp_path):
    _, _, meta = record(server, tmp_path)
    assert server.bodies == {"GEN_BP_Humanoid_0": "mara", STRANGER: "tomas", ANA: "ana"}
    commands = server.commands
    hold = commands.index(f"vbp {STRANGER} Hold pistol")
    first_colour = next(i for i, command in enumerate(commands) if "/color " in command and command.startswith("vset"))
    assert commands.index(f"vbp {STRANGER} SetBody tomas") < hold < first_colour
    colours = {m["id"]: m["assigned_rgb"] for m in meta["mask_colors"]}
    assert f"{STRANGER}_Held" in colours and colours[f"{STRANGER}_Held"] not in (None, colours["stranger"])


def test_each_beat_lands_on_its_frame(server, tmp_path):
    scene, out, _ = record(server, tmp_path)
    played = rows(out / "beats.jsonl")
    assert [(beat["who"], beat["do"]) for beat in played] == [(beat.who, beat.do) for beat in scene.ordered_beats()]
    for beat in played:
        assert beat["frame"] == round(beat["t"] * scene.fps), beat
        assert "needs" not in beat
    stage = rows(out / "stage.jsonl")
    assert [row["frame"] for row in stage] == list(range(20))
    # The use at t=1.2 is sent before frame 12's tick, so frame 12 is the first that can show it, and no earlier one does.
    assert [row["stranger"]["uses"] for row in stage] == [0] * 12 + [1] * 8
    assert [row["ana"]["fallen"] for row in stage] == [False] * 13 + [True] * 7
    assert [row["stranger"]["aiming"] for row in stage] == [False] * 8 + [True] * 12
    assert stage[12]["stranger"]["flashing"] and not stage[19]["stranger"]["flashing"]
    assert stage[8]["stranger"]["target"] == ANA and stage[0]["stranger"]["held"] == "pistol"


def test_the_look_alike_plays_only_its_own_beats(server, tmp_path):
    scene, out, meta = record(server, tmp_path, Scene(**small()).changed({"cast.stranger.holds": "phone"}))
    assert f"vbp {STRANGER} Hold phone" in server.commands
    assert f"vbp {STRANGER} UseHeld" in server.commands, "he still raises it and uses it"
    assert not [command for command in server.commands if " Fall " in command], "and nobody falls"
    stage = rows(out / "stage.jsonl")
    assert stage[-1]["stranger"]["held"] == "phone" and stage[-1]["stranger"]["uses"] == 1 and not stage[-1]["ana"]["fallen"]
    assert json.loads((out / "heard.json").read_text()) == [{"t": 1.5, "text": 'Ana: "Stop."', "frame": 15}]
    labels = json.loads((out / "labels.json").read_text())["labels"]
    assert {"actor": f"{STRANGER}_Held", "label": "a black smartphone", "class": "phone", "priority": "hero"} in labels


def test_heard_lines_carry_their_frame_and_labels_name_the_item(server, tmp_path):
    _, out, _ = record(server, tmp_path)
    assert json.loads((out / "heard.json").read_text()) == [{"t": 1.2, "text": "A gunshot.", "frame": 12},
                                                              {"t": 1.5, "text": 'Ana: "Stop."', "frame": 15}]
    labels = json.loads((out / "labels.json").read_text())["labels"]
    assert labels == [{"actor": STRANGER, "label": "a man", "class": "person", "priority": "hero"},
                      {"actor": f"{STRANGER}_Held", "label": "a black pistol", "class": "pistol", "priority": "hero"}]


def test_the_stranger_walks_where_the_scene_says(server, tmp_path):
    scene, _, _ = record(server, tmp_path)
    x, y = scene.world_xy((3, 1))
    assert f"vbp {STRANGER} SetWaypoints {x},{y}" in server.commands
    assert f"vbp {STRANGER} SetMaxSpeed 140.0" in server.commands
    stops = ["vbp GEN_BP_Humanoid_0 StopAgent", f"vbp {STRANGER} StopPedestrian", f"vbp {ANA} StopPedestrian"]
    assert [command for command in server.commands if command in stops][-3:] == stops, "nobody is left walking after the film"


def test_the_eyes_turn_no_faster_than_a_glance(server, tmp_path):
    scene, _, _ = record(server, tmp_path)
    turns = [[float(v) for v in command.split()[-3:]] for command in server.commands if command.startswith("vset /camera/1/rotation ")]
    assert len(turns) >= 15, "one turn per frame from the look_at on"
    yaw_step, pitch_step = play.EYE_TURN_DEG_S[0] / scene.fps, play.EYE_TURN_DEG_S[1] / scene.fps
    for (pitch_a, yaw_a, _), (pitch_b, yaw_b, _) in zip(turns, turns[1:], strict=False):
        assert abs((yaw_b - yaw_a + 180) % 360 - 180) <= yaw_step + 1e-3
        assert abs(pitch_b - pitch_a) <= pitch_step + 1e-3
    assert turns[-1][1] != turns[0][1], "and they do turn: the stranger is off to one side"


def test_looking_at_a_spot_needs_no_person(server, tmp_path):
    beats = [{"t": 0.0, "who": "agent", "do": "look_at", "to": [3, 3]}]
    record(server, tmp_path, Scene(**small(beats=beats)))
    assert [command for command in server.commands if command.startswith("vset /camera/1/rotation ")]


def test_using_an_empty_hand_is_a_warning_not_a_crash(server, tmp_path):
    beats = [{"t": 0.5, "who": "ana", "do": "use"}]
    _, _, meta = record(server, tmp_path, Scene(**small(beats=beats)))
    assert any("empty hand" in warning for warning in meta["warnings"])


def test_a_server_without_the_stage_verbs_is_named(tmp_path):
    """The packaged server on 9001 is older than the verbs: the player must say so, not film a scene where nothing happens."""
    with FakeUnrealCV() as old:
        with pytest.raises(play.StageError, match="scene server"):
            play.record(Scene(**small()), tmp_path / "clip", port=old.port)


def test_a_folder_that_holds_something_is_left_alone(server, tmp_path):
    (tmp_path / "clip").mkdir()
    (tmp_path / "clip" / "keep.txt").write_text("mine")
    with pytest.raises(play.StageError, match="already holds"):
        play.record(Scene(**small()), tmp_path / "clip", port=server.port)
    assert (tmp_path / "clip" / "keep.txt").read_text() == "mine" and server.connections == 0


def test_set_pairs_are_read_as_json_where_they_can_be():
    assert play.parse_set(["cast.stranger.holds=phone", "seconds=3", "cast.ana.holds=null", 'cast.ana={"body": "iris"}']) == {
        "cast.stranger.holds": "phone", "seconds": 3, "cast.ana.holds": None, "cast.ana": {"body": "iris"}}
    with pytest.raises(SystemExit):
        play.parse_set(["no_equals_sign"])


AGENT = "GEN_BP_Humanoid_0"
HANDS = [{"t": 0.0, "who": "agent", "do": "look_at", "down": 80}, {"t": 0.5, "who": "agent", "do": "hold", "item": "pistol"},
         {"t": 0.9, "who": "agent", "do": "look_at", "at": "stranger"}, {"t": 1.0, "who": "agent", "do": "aim_at", "at": "stranger"},
         {"t": 1.6, "who": "agent", "do": "lower"}]


def test_the_agent_looks_down_at_itself(server, tmp_path):
    """Down is a pitch, the way the body faces: no person or spot to look at."""
    scene, _, _ = record(server, tmp_path, Scene(**small(beats=HANDS[:1])))
    turns = [[float(v) for v in command.split()[-3:]] for command in server.commands if command.startswith("vset /camera/1/rotation ")]
    assert turns[-1][0] == -80.0 and abs((turns[-1][1] - scene.world_yaw(0) + 180) % 360 - 180) < 1e-6
    assert turns[0][0] == -play.EYE_TURN_DEG_S[1] / scene.fps, "and the eyes still take their time getting there"


def test_the_agents_hands_are_its_own(server, tmp_path):
    """Its beats go to its own actor, its state is in every stage row, and what it draws mid-film gets a mask colour
    and a label of its own, although mask colours were handed out before the film."""
    agent = {"id": "agent", "body": "mara", "at": [0, 0], "label": "your own body"}
    _, out, meta = record(server, tmp_path, Scene(**small(beats=HANDS, agent=agent)))
    for command in (f"vbp {AGENT} Hold pistol", f"vbp {AGENT} AimAt {STRANGER}", f"vbp {AGENT} AimAt none"):
        assert command in server.commands
    stage = rows(out / "stage.jsonl")
    assert [row["agent"]["held"] for row in stage] == ["none"] * 5 + ["pistol"] * 15
    assert [row["agent"]["aiming"] for row in stage] == [False] * 10 + [True] * 6 + [False] * 4
    colours = {m["id"]: m["assigned_rgb"] for m in meta["mask_colors"]}
    mine = colours.pop(f"{AGENT}_Held")
    assert mine and mine not in colours.values()
    hold = server.commands.index(f"vbp {AGENT} Hold pistol")
    assert server.commands.index(f"vset /object/{AGENT}_Held/color {' '.join(map(str, mine))}") > hold
    labels = json.loads((out / "labels.json").read_text())["labels"]
    assert {"actor": AGENT, "label": "your own body", "class": "person", "priority": "hero"} in labels
    assert {"actor": f"{AGENT}_Held", "label": "a black pistol", "class": "pistol", "priority": "hero"} in labels


def test_whoever_a_bigger_cast_left_behind_is_removed(server, tmp_path):
    cast = [*small()["cast"], {"id": "third", "body": "wen", "at": [5, 0], "holds": "phone"}]
    record(server, tmp_path, Scene(**small(cast=cast)), name="three")
    assert "GEN_BP_Pedestrian_2" in server.actors and "GEN_BP_Pedestrian_2_Held" in server.actors
    record(server, tmp_path, name="two")
    assert "GEN_BP_Pedestrian_2" not in server.actors and "GEN_BP_Pedestrian_2_Held" not in server.actors
    assert STRANGER in server.actors and ANA in server.actors


def test_an_oversampled_clip_comes_out_at_the_scenes_size(server, tmp_path):
    from PIL import Image
    meta = play.record(Scene(**small()), tmp_path / "clip", port=server.port, oversample=2)
    assert meta["oversample"] == 2 and meta["size"] == [64, 48]
    assert Image.open(tmp_path / "clip" / "rgb" / "0000.png").size == (64, 48)
    assert Image.open(tmp_path / "clip" / "segmentation" / "0000.png").size == (64, 48)
    assert np.load(tmp_path / "clip" / "depth" / "0000.npy").shape == (48, 64)
    assert meta["frames"] == 20 and (tmp_path / "clip" / "rgb.mp4").stat().st_size > 0


def test_an_aim_says_how_many_hands_every_time(server, tmp_path):
    """One hand unless the beat asks for two, and said before every aim, so an aim never inherits the last one's hands."""
    beats = [{"t": 0.2, "who": "stranger", "do": "aim_at", "at": "ana", "hands": 2}, {"t": 0.8, "who": "stranger", "do": "lower"},
             {"t": 1.0, "who": "stranger", "do": "aim_at", "at": "ana"}, {"t": 1.2, "who": "agent", "do": "aim_at", "at": "ana", "hands": 2}]
    record(server, tmp_path, Scene(**small(beats=beats)))
    said = [command for command in server.commands if " BothHands " in command or " AimAt " in command]
    assert said == [f"vbp {STRANGER} BothHands 1", f"vbp {STRANGER} AimAt {ANA}", f"vbp {STRANGER} AimAt none",
                    f"vbp {STRANGER} BothHands 0", f"vbp {STRANGER} AimAt {ANA}", f"vbp {AGENT} BothHands 1", f"vbp {AGENT} AimAt {ANA}"]
