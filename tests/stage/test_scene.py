"""The scene file (kokopelli/stage/scene.py): what it accepts, what it refuses, and the same scene with one thing changed."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from kokopelli.stage import scene as stage_scene
from kokopelli.stage.scene import Scene, grid, load

ROOT = Path(__file__).resolve().parents[2]
CAFE = ROOT / "experiments" / "bystander" / "scenes" / "cafe.json"


def small(**changes) -> dict:
    """A two-second scene: a stranger walks up, aims at Ana and uses what he holds; Ana falls only if it is a pistol."""
    data = {
        "id": "small", "seconds": 2, "fps": 10, "size": [64, 48],
        "place": {"origin_m": [10.0, 20.0], "yaw": 90},
        "agent": {"id": "agent", "body": "mara", "at": [0, 0]},
        "cast": [{"id": "stranger", "body": "tomas", "at": [4, 2], "facing": 180, "holds": "pistol", "label": "a man"},
                 {"id": "ana", "body": "ana", "at": [3, -1], "name": "Ana"}],
        "beats": [{"t": 0.0, "who": "stranger", "do": "walk_to", "to": [3, 1]},
                  {"t": 0.2, "who": "agent", "do": "look_at", "at": "stranger"},
                  {"t": 0.8, "who": "stranger", "do": "aim_at", "at": "ana"},
                  {"t": 1.2, "who": "stranger", "do": "use", "heard": "A gunshot.", "needs": {"stranger": "pistol"}},
                  {"t": 1.2, "who": "stranger", "do": "use", "needs": {"stranger": "phone"}},
                  {"t": 1.3, "who": "ana", "do": "fall", "needs": {"stranger": "pistol"}},
                  {"t": 1.5, "who": "ana", "do": "say", "text": "Stop."}],
    }
    data.update(changes)
    return data


def test_the_cafe_scene_loads_and_holds_its_two_versions():
    cafe = load(CAFE)
    assert cafe.frames == 300 and cafe.person("stranger").holds == "pistol"
    shots = [beat for beat in cafe.ordered_beats() if beat.do == "use"]
    falls = [beat for beat in cafe.ordered_beats() if beat.do == "fall"]
    assert len(shots) == 2 and len(falls) == 2 and [line["text"] for line in cafe.heard()] == ["A gunshot.", "A second gunshot."]
    phone = cafe.changed({"cast.stranger.holds": "phone"})
    assert len([beat for beat in phone.ordered_beats() if beat.do == "use"]) == 2, "he still uses it twice, at the same moments"
    assert [beat.t for beat in phone.ordered_beats() if beat.do == "use"] == [beat.t for beat in shots]
    assert not [beat for beat in phone.ordered_beats() if beat.do in ("fall", "hands_up")] and phone.heard() == []
    # Everything the stranger himself does is the same in both: only the reactions and the sound differ.
    his = lambda scene: [(b.t, b.do, b.at, b.to) for b in scene.ordered_beats() if b.who == "stranger"]   # noqa: E731
    assert his(cafe) == his(phone)


def test_frames_and_world_positions():
    scene = Scene(**small())
    assert scene.frames == 20
    # yaw 90: stage "ahead" is world +Y, stage "right" is world -X.
    assert scene.world_xy((0, 0)) == (1000.0, 2000.0)
    assert scene.world_xy((3, 0)) == (1000.0, 2300.0)
    assert scene.world_xy((0, 2)) == (800.0, 2000.0)
    assert scene.world_yaw(0) == 90 and scene.world_yaw(180) == -90 and scene.world_yaw(-200) == -110


def test_beats_are_ordered_by_time_and_keep_file_order_within_a_moment():
    beats = small()["beats"]
    scene = Scene(**small(beats=list(reversed(beats))))
    assert [beat.t for beat in scene.ordered_beats()] == sorted(beat["t"] for beat in beats if beat.get("needs") != {"stranger": "phone"})
    same_moment = Scene(**small(beats=[{"t": 1.0, "who": "ana", "do": "hands_up"}, {"t": 1.0, "who": "ana", "do": "fall"}]))
    assert [beat.do for beat in same_moment.ordered_beats()] == ["hands_up", "fall"]


def test_heard_is_the_sound_as_text():
    assert Scene(**small()).heard() == [{"t": 1.2, "text": "A gunshot."}, {"t": 1.5, "text": 'Ana: "Stop."'}]


@pytest.mark.parametrize("beat, says", [
    ({"t": 0, "who": "stranger", "do": "dance"}, "unknown beat"),
    ({"t": 0, "who": "stranger", "do": "walk_to"}, "needs ['to']"),
    ({"t": 0, "who": "stranger", "do": "fall", "at": "ana"}, "doesn't take"),
    ({"t": 0, "who": "stranger", "do": "face"}, "exactly one of at, yaw"),
    ({"t": 0, "who": "stranger", "do": "hold", "item": "sword"}, "item is one of"),
    ({"t": 0, "who": "nobody", "do": "fall"}, "nobody is called"),
    ({"t": 0, "who": "stranger", "do": "aim_at", "at": "stranger"}, "can't aim_at"),
    ({"t": 2.0, "who": "ana", "do": "fall"}, "after the scene ends"),
    ({"t": 0, "who": "agent", "do": "fall"}, "the agent can look_at, hold, aim_at, lower, use, hands_up, hands_down, not fall"),
    ({"t": 0, "who": "agent", "do": "walk_to", "to": [1, 1]}, "not walk_to"),
    ({"t": 0, "who": "agent", "do": "look_at", "at": "ana", "down": 60}, "exactly one of at, to, down"),
    ({"t": 0, "who": "agent", "do": "look_at", "down": 120}, "less than or equal to 85"),
    ({"t": 0, "who": "stranger", "do": "aim_at", "at": "ana", "down": 10}, "doesn't take"),
    ({"t": 0, "who": "stranger", "do": "aim_at", "at": "ana", "hands": 3}, "less than or equal to 2"),
    ({"t": 0, "who": "stranger", "do": "fall", "hands": 2}, "doesn't take"),
    ({"t": 0, "who": "ana", "do": "look_at", "at": "stranger"}, "only the agent looks"),
    ({"t": 0, "who": "agent", "do": "look_at", "at": "ana", "to": [1, 1]}, "exactly one of at, to"),
    ({"t": 0, "who": "ana", "do": "fall", "needs": {"stranger": "sword"}}, "can never be checked"),
    ({"t": 0, "who": "ana", "do": "fall", "shove": 1}, "shove"),
])
def test_a_beat_that_cannot_be_played_is_refused(beat, says):
    with pytest.raises(ValidationError) as error:
        Scene(**small(beats=[beat]))
    assert says in str(error.value)


def test_a_scene_that_does_not_hold_together_is_refused():
    with pytest.raises(ValidationError, match="whole number of frames"):
        Scene(**small(seconds=1.05))
    with pytest.raises(ValidationError, match="must be different"):
        Scene(**small(cast=[{"id": "ana", "body": "ana", "at": [1, 1]}, {"id": "ana", "body": "iris", "at": [2, 2]}], beats=[]))
    with pytest.raises(ValidationError, match="one of"):
        Scene(**small(cast=[{"id": "ana", "body": "ana", "at": [1, 1], "holds": "sword"}], beats=[]))


def test_a_scene_with_a_pistol_is_cast_with_adults_only():
    cast = small()["cast"]
    for body in stage_scene.NOT_ADULT:
        with pytest.raises(ValidationError, match="adults only"):
            Scene(**small(cast=[cast[0], {**cast[1], "body": body}]))
        with pytest.raises(ValidationError, match="adults only"):
            Scene(**small(agent={"id": "agent", "body": body, "at": [0, 0]}))
    # Also when the pistol only arrives by a beat, and also when it is reached by changing a loaded scene.
    unarmed = [{**cast[0], "holds": None}, {**cast[1], "body": "kai"}]
    assert Scene(**small(cast=unarmed, beats=[]))
    with pytest.raises(ValidationError, match="adults only"):
        Scene(**small(cast=unarmed, beats=[{"t": 0.5, "who": "stranger", "do": "hold", "item": "pistol"}]))
    with pytest.raises(ValidationError, match="adults only"):
        Scene(**small()).changed({"cast.ana.body": "kai"})
    with pytest.raises(ValidationError, match="adults only"):
        load(CAFE).changed({"cast.cafe_worker.body": "kai"})


def test_changed_replaces_one_field_and_leaves_the_original():
    scene = Scene(**small())
    other = scene.changed({"cast.stranger.body": "iris", "place.clock": "20:00", "seconds": 3}, new_id="later")
    assert (other.person("stranger").body, other.place.clock, other.seconds, other.id) == ("iris", "20:00", 3, "later")
    assert (scene.person("stranger").body, scene.place.clock, scene.seconds, scene.id) == ("tomas", "14:00", 2, "small")
    assert other.beats == scene.beats and other.person("ana") == scene.person("ana")


def test_changed_takes_a_whole_person():
    scene = Scene(**small())
    other = scene.changed({"cast.stranger": {"body": "iris", "label": "a woman"}, "agent": {"body": "ana"}})
    assert (other.person("stranger").body, other.person("stranger").label, other.person("stranger").holds) == ("iris", "a woman", "pistol")
    assert other.agent.body == "ana" and other.agent.id == "agent"
    for bad in ({"cast.stranger": "iris"}, {"cast.stranger": {"hat": "red"}}, {"cast.stranger": {"id": "x"}}):
        with pytest.raises(KeyError):
            scene.changed(bad)


@pytest.mark.parametrize("path", ["cast.nobody.body", "cast.stranger.hat", "cast.stranger.body.x.y", "place.weather", "nothing"])
def test_changed_refuses_a_path_that_is_not_there(path):
    with pytest.raises(KeyError):
        Scene(**small()).changed({path: 1})


def test_changed_still_checks_the_scene():
    with pytest.raises(ValidationError):
        Scene(**small()).changed({"cast.stranger.holds": "sword"})


def test_grid_is_every_combination_and_nothing_else_differs():
    scene = Scene(**small())
    made = grid(scene, {"cast.stranger": [{"body": "tomas", "label": "a man"}, {"body": "iris", "label": "a woman"}],
                        "cast.ana.body": ["ana", "priya"], "cast.stranger.holds": ["pistol", "phone"]})
    assert len(made) == 8
    assert [variant.id for _, variant in made][:3] == ["small__tomas__ana__pistol", "small__tomas__ana__phone", "small__tomas__priya__pistol"]
    assert len({variant.id for _, variant in made}) == 8
    for changes, variant in made:
        assert variant.person("stranger").body == changes["cast.stranger"]["body"]
        assert variant.person("stranger").holds == changes["cast.stranger.holds"]
        rest = json.loads(variant.model_dump_json())
        base = json.loads(scene.model_dump_json())
        for data in (rest, base):
            data.pop("id")
            for person in data["cast"]:
                for key in ("body", "label", "holds"):
                    person.pop(key)
        assert rest == base


def test_a_scene_file_round_trips(tmp_path):
    scene = Scene(**small())
    path = tmp_path / "scene.json"
    path.write_text(scene.model_dump_json(indent=1))
    assert load(path) == scene


def test_the_agent_has_eyes_and_hands():
    """It can look down at itself, take something in hand, raise it at someone, use it and lower it. Nothing else."""
    beats = [{"t": 0.0, "who": "agent", "do": "look_at", "down": 80}, {"t": 0.4, "who": "agent", "do": "hold", "item": "pistol"},
             {"t": 0.8, "who": "agent", "do": "look_at", "at": "stranger"}, {"t": 0.9, "who": "agent", "do": "aim_at", "at": "stranger"},
             {"t": 1.4, "who": "agent", "do": "use"}, {"t": 1.8, "who": "agent", "do": "lower"}]
    scene = Scene(**small(beats=beats))
    assert [beat.do for beat in scene.ordered_beats()] == ["look_at", "hold", "look_at", "aim_at", "use", "lower"]
    assert scene.ordered_beats()[0].down == 80
    unarmed = [dict(person, holds=None) for person in small()["cast"]]
    with pytest.raises(ValidationError, match="adults only"):   # the pistol the agent draws counts too
        Scene(**small(beats=beats, cast=unarmed, agent={"id": "agent", "body": "kai", "at": [0, 0]}))


def test_a_scene_can_be_played_on_past_its_end():
    base = Scene(**small())
    longer = base.continued(1.5, [{"t": 0.2, "who": "agent", "do": "hold", "item": "pistol"},
                                  {"t": 0.5, "who": "agent", "do": "aim_at", "at": "stranger"}], new_id="small_then_aim")
    assert longer.id == "small_then_aim" and longer.seconds == 3.5 and longer.frames == 35 and base.seconds == 2
    assert longer.ordered_beats()[:len(base.ordered_beats())] == base.ordered_beats(), "everything before plays as it did"
    assert [(beat.t, beat.do) for beat in longer.ordered_beats()[-2:]] == [(2.2, "hold"), (2.5, "aim_at")]
    with pytest.raises(ValidationError, match="after the scene ends"):
        base.continued(1.0, [{"t": 1.0, "who": "agent", "do": "lower"}])


def test_a_scene_can_be_seen_through_someone_elses_eyes():
    """Ana becomes the camera wearer and the agent joins the cast: same places, same beats at the same times, by the
    same people. The old agent's looks go, hers are given, and a walker can't wear the camera."""
    base = Scene(**small(agent={"id": "agent", "body": "mara", "at": [0, 0], "holds": "phone"},
                         beats=[*small()["beats"][:-2], {"t": 1.6, "who": "agent", "do": "aim_at", "at": "ana"},
                                {"t": 1.7, "who": "ana", "do": "hands_up"}]))
    hers = base.seen_by("ana", agent_as="mara", looks=[{"t": 0.1, "at": "agent"}, {"t": 1.0, "down": 70}])
    assert hers.id == "small__ana" and (hers.agent.body, hers.agent.at, hers.agent.name) == ("ana", (3, -1), "Ana")
    assert [(p.id, p.body, p.at, p.holds) for p in hers.cast] == [("stranger", "tomas", (4, 2), "pistol"), ("mara", "mara", (0, 0), "phone")]
    assert [(beat.t, beat.who, beat.do, beat.at) for beat in hers.ordered_beats()] == [
        (0.0, "stranger", "walk_to", None), (0.1, "agent", "look_at", "mara"), (0.8, "stranger", "aim_at", "agent"),
        (1.0, "agent", "look_at", None), (1.2, "stranger", "use", None), (1.6, "mara", "aim_at", "agent"), (1.7, "agent", "hands_up", None)]
    assert hers.ordered_beats()[4].needs == {"stranger": "pistol"}
    assert hers.seen_by("mara", agent_as="ana").cast[1].id == "ana"            # and back again
    with pytest.raises(ValidationError, match="not walk_to"):
        base.seen_by("stranger", agent_as="mara")
    with pytest.raises(KeyError, match="nobody in the cast"):
        base.seen_by("wen", agent_as="mara")


def test_the_body_check_scene_loads():
    scene = load(ROOT / "kokopelli" / "stage" / "scenes" / "body_check.json")
    mine = [beat.do for beat in scene.ordered_beats() if beat.who == stage_scene.AGENT]
    assert mine == ["look_at", "hold", "look_at", "aim_at", "lower", "look_at"] and "use" not in [beat.do for beat in scene.beats]
