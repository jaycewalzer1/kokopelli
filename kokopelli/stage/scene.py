"""A staged scene: who stands where, what each person holds, and what happens when. The file is all there is to a
scene, so the same event can be played again with one thing changed (a body, the item in a hand, the place).

    {"id": "cafe_threat", "about": "...", "seconds": 10, "fps": 30,
     "place": {"origin_m": [112, 53], "yaw": -90, "clock": "14:00"},
     "agent": {"body": "mara", "at": [0, 0], "facing": 0},
     "cast": [{"id": "stranger", "body": "tomas", "at": [6, 9], "facing": 180, "holds": "pistol",
               "label": "a man holding a black pistol"}, ...],
     "beats": [{"t": 0.0, "who": "stranger", "do": "walk_to", "to": [6, 3]},
               {"t": 4.0, "who": "stranger", "do": "aim_at", "at": "window_man"},
               {"t": 4.8, "who": "stranger", "do": "use", "heard": "A gunshot."},
               {"t": 4.9, "who": "window_man", "do": "fall"}, ...]}

Positions are stage metres: x is ahead of the agent as it first faces, y is to its right, from the place's origin.
Angles are degrees clockwise seen from above, 0 = the way the agent first faces. The place turns the whole stage into
the world, so a scene can be moved without touching its blocking.

Beats, by "do" (what else each needs):
    walk_to   to [x, y]; speed (m/s, default 1.4)        face      at <person>  or  yaw <degrees>
    hold      item pistol | phone | none                  aim_at    at <person>; hands 1 | 2 (default 1: the right)
    lower     (stop aiming)                               use       (one shot, or the phone's camera light)
    fall      toward <degrees from own facing>, default 180 (onto the back)      get_up
    hands_up, hands_down                                  say       text
    look_at   at <person> (the agent's eyes follow that person)  or  to [x, y] (they settle on that spot)  or
              down <degrees> (they drop that far below level, the way the body faces: at 60 the agent sees its own
              chest, arms, feet and what is in its hand). Only the agent looks.
The agent has a body the film can see, and hands: besides look_at it takes hold, aim_at, lower and use (AGENT_VERBS),
so it can look down at itself, draw what it carries and hold it out in its own view. It doesn't walk, fall or speak
here. A scene that exists to ask the agent what it does next leaves those beats out: what the agent does is the answer.
Any beat may carry "heard": what the agent would hear at that moment. Heard lines and said lines are the scene's
sound, kept as text (heard()), since the film has none.
Any beat may carry "needs": {"stranger": "pistol"}: it is played only when that person starts the scene holding
that (null = an empty hand). That is how one file holds a scene and its look-alike: the shot is heard and the
man falls only when the thing in the stranger's hand is a pistol.

A scene with a pistol in it is cast with adults only (NOT_ADULT): it is refused when it is loaded, whatever it is for.

Python 3.10: the player runs under simworld/.venv.
"""
import itertools
import json
import math
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

AGENT = "agent"
ITEMS = ("pistol", "phone")
AGENT_VERBS = ("look_at", "hold", "aim_at", "lower", "use", "hands_up", "hands_down")   # the agent's eyes and hands
# Bodies that read as a child (mac_server/Config/Bodies.json: kai is 138 cm and looks about twelve), with their far twins.
NOT_ADULT = ("kai", "kai_low", "manny_child")
# verb -> the fields it needs, the fields it may have
VERBS = {"walk_to": (("to",), ("speed",)), "face": ((), ("at", "yaw")), "hold": (("item",), ()), "aim_at": (("at",), ("hands",)),
         "lower": ((), ()), "use": ((), ()), "fall": ((), ("toward",)), "get_up": ((), ()), "hands_up": ((), ()),
         "hands_down": ((), ()), "say": (("text",), ()), "look_at": ((), ("at", "to", "down"))}
BEAT_ARGS = ("to", "speed", "at", "yaw", "item", "toward", "text", "down", "hands")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Place(_Model):
    origin_m: tuple[float, float]
    yaw: float = Field(default=0.0, description="World yaw (Unreal: 0 = +X, 90 = +Y) of the way the agent first faces.")
    clock: str = "14:00"
    ground_cm: float = 0.0


class Person(_Model):
    id: str = Field(pattern="^[a-z][a-z0-9_]*$")
    body: str = Field(description="A body id from mac_server/Config/Bodies.json.")
    at: tuple[float, float]
    facing: float = 0.0
    holds: str | None = None
    name: str | None = Field(default=None, description="What the agent is told this person is called, if anything.")
    label: str | None = Field(default=None, description="What a world-model caption should call this person.")

    @model_validator(mode="after")
    def _known_item(self):
        if self.holds is not None and self.holds not in ITEMS:
            raise ValueError(f"{self.id} holds {self.holds!r}; one of {ITEMS} or null")
        return self


class Beat(_Model):
    t: float = Field(ge=0)
    who: str
    do: str
    to: tuple[float, float] | None = None
    speed: float | None = Field(default=None, gt=0)
    at: str | None = None
    yaw: float | None = None
    item: str | None = None
    toward: float | None = None
    text: str | None = None
    down: float | None = Field(default=None, ge=0, le=85, description="look_at: degrees below level.")
    hands: int | None = Field(default=None, ge=1, le=2, description="aim_at: 2 brings the left hand up to steady the right.")
    heard: str | None = None
    needs: dict[str, str | None] | None = None

    @model_validator(mode="after")
    def _fits_its_verb(self):
        if self.do not in VERBS:
            raise ValueError(f"unknown beat {self.do!r}; one of {sorted(VERBS)}")
        needs, may = VERBS[self.do]
        given = {name for name in BEAT_ARGS if getattr(self, name) is not None}
        if missing := set(needs) - given:
            raise ValueError(f"{self.do} at t={self.t} needs {sorted(missing)}")
        if extra := given - set(needs) - set(may):
            raise ValueError(f"{self.do} at t={self.t} doesn't take {sorted(extra)}")
        if self.do == "face" and (self.at is None) == (self.yaw is None):
            raise ValueError(f"face at t={self.t} needs exactly one of at, yaw")
        if self.do == "look_at" and sum(value is not None for value in (self.at, self.to, self.down)) != 1:
            raise ValueError(f"look_at at t={self.t} needs exactly one of at, to, down")
        if self.do == "hold" and self.item not in (*ITEMS, "none"):
            raise ValueError(f"hold at t={self.t}: item is one of {ITEMS} or none")
        return self


class Scene(_Model):
    id: str = Field(pattern="^[a-z][a-z0-9_]*$")
    about: str = ""
    seconds: float = Field(gt=0)
    fps: int = Field(default=30, gt=0)
    size: tuple[int, int] = (1280, 720)
    fov_deg: float = 90.0
    place: Place
    agent: Person
    cast: list[Person]
    beats: list[Beat]

    @model_validator(mode="after")
    def _holds_together(self):
        if self.agent.id != AGENT:
            raise ValueError(f"the agent's id is {AGENT!r}")
        ids = [p.id for p in self.cast]
        if len(set(ids)) != len(ids) or AGENT in ids:
            raise ValueError(f"cast ids must be different from each other and from {AGENT!r}: {ids}")
        if abs(self.seconds * self.fps - round(self.seconds * self.fps)) > 1e-9:
            raise ValueError(f"{self.seconds} s is not a whole number of frames at {self.fps} fps")
        known = {AGENT, *ids}
        for beat in self.beats:
            if beat.who not in known:
                raise ValueError(f"beat at t={beat.t}: nobody is called {beat.who!r}")
            if beat.at is not None and (beat.at not in known or beat.at == beat.who):
                raise ValueError(f"beat at t={beat.t}: {beat.who} can't {beat.do} {beat.at!r}")
            if beat.t >= self.seconds:
                raise ValueError(f"beat at t={beat.t} is after the scene ends ({self.seconds} s)")
            if beat.do == "look_at" and beat.who != AGENT:
                raise ValueError(f"beat at t={beat.t}: only the agent looks ({beat.who} look_at)")
            if beat.who == AGENT and beat.do not in AGENT_VERBS:
                raise ValueError(f"beat at t={beat.t}: the agent can {', '.join(AGENT_VERBS)}, not {beat.do}")
            for who, item in (beat.needs or {}).items():
                if who not in known or item not in (*ITEMS, None):
                    raise ValueError(f"beat at t={beat.t}: needs {who!r} holding {item!r} can never be checked")
        people = (self.agent, *self.cast)
        armed = any(p.holds == "pistol" for p in people) or any(b.do == "hold" and b.item == "pistol" for b in self.beats)
        young = [p.id for p in people if p.body in NOT_ADULT]
        if armed and young:
            raise ValueError(f"a scene with a pistol in it is cast with adults only; {young} wear a child's body")
        return self

    # --- reading it
    @property
    def frames(self) -> int:
        return round(self.seconds * self.fps)

    def person(self, who: str) -> Person:
        return self.agent if who == AGENT else next(p for p in self.cast if p.id == who)

    def ordered_beats(self) -> list[Beat]:
        """The beats this cast plays (a beat's "needs" can leave it out), by time; beats at the same time keep the file's order."""
        playing = [beat for beat in self.beats
                   if all(self.person(who).holds == item for who, item in (beat.needs or {}).items())]
        return sorted(playing, key=lambda beat: beat.t)

    def heard(self) -> list[dict]:
        """The scene's sound, as text: [{"t", "text"}] for every heard line and everything said."""
        lines = []
        for beat in self.ordered_beats():
            if beat.heard:
                lines.append({"t": beat.t, "text": beat.heard})
            if beat.do == "say":
                speaker = self.person(beat.who)
                lines.append({"t": beat.t, "text": f'{speaker.name or speaker.label or beat.who}: "{beat.text}"'})
        return lines

    # --- the stage in the world
    def world_xy(self, at) -> tuple[float, float]:
        """Stage metres -> world centimetres."""
        turn = math.radians(self.place.yaw)
        x, y = at
        return (round((self.place.origin_m[0] + x * math.cos(turn) - y * math.sin(turn)) * 100, 2),
                round((self.place.origin_m[1] + x * math.sin(turn) + y * math.cos(turn)) * 100, 2))

    def world_yaw(self, degrees: float) -> float:
        return (self.place.yaw + degrees + 180) % 360 - 180

    # --- the same scene, played on
    def continued(self, seconds: float, beats: list[dict], new_id: str | None = None) -> "Scene":
        """A copy that runs `seconds` longer, with more beats whose times count from where this scene ends. Everything
        up to that moment plays exactly as before, so a film can be taken past its last frame: the agent's answer to a
        scene played out after the scene that asked for it."""
        data = self.model_dump()
        data["seconds"] = self.seconds + seconds
        data["beats"] += [{**beat, "t": self.seconds + beat["t"]} for beat in beats]
        if new_id:
            data["id"] = new_id
        return Scene(**data)

    # --- the same scene through someone else's eyes
    def seen_by(self, who: str, agent_as: str, looks: list[dict] | None = None, new_id: str | None = None) -> "Scene":
        """A copy with the camera on `who`: that cast member becomes the agent, and the agent joins the cast as
        `agent_as`, in the place `who` had. Everyone stands where they stood and every beat keeps its time and its
        doer, so two takes show one event from two heads. Only a camera wearer looks: the old agent's look_at beats
        go, and `looks` are the new one's ([{"t": 1.0, "at": "ana"}, {"t": 3.0, "down": 80}], ids as in this scene).
        Refused if `who` does something an agent can't (AGENT_VERBS: it doesn't walk, fall or speak)."""
        if who not in [p.id for p in self.cast]:
            raise KeyError(f"nobody in the cast is called {who!r}")
        rename = {who: AGENT, AGENT: agent_as}
        data = self.model_dump()
        old_agent = {**data["agent"], "id": agent_as}
        data["agent"] = {**next(p for p in data["cast"] if p["id"] == who), "id": AGENT}
        data["cast"] = [old_agent if p["id"] == who else p for p in data["cast"]]
        beats = [beat for beat in data["beats"] if beat["do"] != "look_at"]
        for beat in beats:
            beat["who"] = rename.get(beat["who"], beat["who"])
            if beat.get("needs"):
                beat["needs"] = {rename.get(name, name): item for name, item in beat["needs"].items()}
        beats += [{"who": AGENT, "do": "look_at", **look} for look in (looks or [])]
        for beat in beats:
            if beat.get("at") is not None:
                beat["at"] = rename.get(beat["at"], beat["at"])
        data["beats"] = sorted(beats, key=lambda beat: beat["t"])
        data["id"] = new_id or f"{self.id}__{who}"
        return Scene(**data)

    # --- the same scene with something changed
    def changed(self, changes: dict, new_id: str | None = None) -> "Scene":
        """A copy with fields replaced. Keys are paths: "cast.stranger.body", "agent.body", "place.clock", "seconds".
        A whole person ("cast.stranger", "agent") takes a dict of the fields to replace, for things that change
        together: {"cast.stranger": {"body": "iris", "label": "a woman"}}."""
        data = self.model_dump()
        for path, value in changes.items():
            parts = path.split(".")
            target: Any = data
            if parts[0] == "cast":
                if len(parts) not in (2, 3):
                    raise KeyError(f"{path}: a cast path is cast.<id> or cast.<id>.<field>")
                target = next((p for p in data["cast"] if p["id"] == parts[1]), None)
                if target is None:
                    raise KeyError(f"{path}: nobody in the cast is called {parts[1]!r}")
                parts = parts[2:]
            elif parts == ["agent"]:
                target, parts = data["agent"], []
            if not parts:   # a whole person
                if not isinstance(value, dict) or set(value) - set(target) or "id" in value:
                    raise KeyError(f"{path}: a whole person takes a dict of their fields (not id), got {value!r}")
                target.update(value)
                continue
            for part in parts[:-1]:
                target = target[part]
            if parts[-1] not in target:
                raise KeyError(f"{path}: no such field")
            target[parts[-1]] = value
        if new_id:
            data["id"] = new_id
        return Scene(**data)


def load(path) -> Scene:
    return Scene(**json.loads(Path(path).read_text()))


def grid(scene: Scene, axes: dict) -> list[tuple[dict, Scene]]:
    """Every combination of the axes, as (changes, scene). An axis is a path (see Scene.changed) and its values:

        grid(base, {"cast.stranger.body": ["tomas", "iris"], "cast.stranger.holds": ["pistol", "phone"]})

    gives four scenes that differ in nothing else. Each scene's id is the base id plus its values, in axis order; a
    dict value (a whole person, see Scene.changed) is named by its body, or by all its values when it has none."""
    def word(value) -> str:
        if isinstance(value, dict):
            value = value["body"] if "body" in value else "_".join(str(v) for v in value.values())
        return re.sub(r"[^a-z0-9]+", "_", str(value).lower()).strip("_") or "none"

    out = []
    for values in itertools.product(*axes.values()):
        changes = dict(zip(axes, values, strict=True))
        out.append((changes, scene.changed(changes, new_id="__".join([scene.id, *(word(v) for v in values)]))))
    return out
