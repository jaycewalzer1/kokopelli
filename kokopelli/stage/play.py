"""Play a staged scene (scene.py) in SimWorld and film it through the agent's eyes: rgb, depth and segmentation for
every frame, in the layout the control-video and paint tools already read.

    tools/stage/serve.sh editor                                    # the scene server, port 9005 (needs the stage verbs)
    .venv/bin/python -m kokopelli.stage.play --scene experiments/bystander/scenes/cafe.json --out out/stage/cafe
    .venv/bin/python -m kokopelli.stage.play --scene ... --out ... --set cast.stranger.holds=phone
    .venv/bin/python -m kokopelli.stage.play --scene ... --out ... --oversample 2     # a cleaner picture, three times as slow

No model is loaded: Unreal renders, nothing paints. The clip is one sim step with a capture after every tick, the
way experiments/filter_test/scripts/capture.py records its walk. Before each tick the beats that have come due are
sent, and the agent's eyes turn toward whoever it is watching. The agent's own body is in the film from the neck down:
when it looks down, or holds something out, it sees itself.

Writes, under --out:
    rgb/NNNN.png, depth/NNNN.npy, segmentation/NNNN.png   one per frame
    rgb.mp4 (+ rgb.mp4.json)   the frames as a film, for looking at; its sidecar says no model made it
    scene.json                 the scene exactly as played
    beats.jsonl                each beat, the frame it took effect on, and what the server answered
    stage.jsonl                per frame: what every person (the agent too) holds, whether they aim, have fired, are down
    heard.json                 the scene's sound as text, with the frame each line belongs to
    poses.jsonl, capture.json  as capture.py writes them; capture.json also has the bodies shown, the mask colours,
                               and "visible": in how many frames each person and held item shows in the mask
    labels.json, labels/       when someone in the cast has a label: the object-label pass (kokopelli/wm/labels.py)

Python 3.10: runs under simworld/.venv as well as the repo's.
"""
import argparse
import json
import math
import shutil
import subprocess
import time
from pathlib import Path

try:
    import unrealcv  # noqa: F401
except ImportError:
    from kokopelli.agents import live  # noqa: F401  (imported for its side effect: borrows SimWorld's unrealcv client)

from kokopelli.agents import bodies_client
from kokopelli.loop.adapters import simworld_commands as c
from kokopelli.loop.adapters.simworld import AGENT_ACTOR, NpcSpec, SimWorldConfig, SimWorldPhysics
from kokopelli.loop.adapters.simworld_math import angle_delta
from kokopelli.loop.adapters.simworld_wire import CommandError
from kokopelli.loop.physics import MaskColor
from kokopelli.stage import scene as stage_scene

PORT = 9005                 # tools/stage/serve.sh; 9001's packaged server predates the stage verbs
EYE_TURN_DEG_S = (150.0, 90.0)   # how fast the agent's eyes turn toward what it watches: yaw, pitch
WARM_S = 20.0               # at most this long (wall clock) waiting for the detailed bodies to load before filming
WALK_M_S = 1.4


class StageError(RuntimeError):
    pass


def item_actor(actor: str) -> str:
    return f"{actor}_Held"   # ASWCharacterBase::Hold names it


class Player(SimWorldPhysics):
    """The adapter with a script: bodies and held items at spawn, beats before the tick they belong to, eyes that follow."""

    def __init__(self, scene: stage_scene.Scene, port: int, raw_dir, oversample: int = 1):
        self.scene = scene
        self.actors = {stage_scene.AGENT: AGENT_ACTOR}
        npcs = []
        for index, person in enumerate(scene.cast):
            x, y = scene.world_xy(person.at)
            spec = NpcSpec(id=person.id, position=(x, y, scene.place.ground_cm + 110), yaw=scene.world_yaw(person.facing), index=index)
            self.actors[person.id] = spec.actor_name
            npcs.append(spec)
        tick = 1 / scene.fps
        ax, ay = scene.world_xy(scene.agent.at)
        holders = [self.actors[p.id] for p in (scene.agent, *scene.cast) if p.holds]
        super().__init__(SimWorldConfig(
            port=port, tick_interval_s=tick, step_seconds=(scene.frames + 1) * tick, velocity_window_s=tick,
            control_interval_s=tick, settle_s=round(3 * scene.fps) * tick,
            capture_offsets_s=tuple(k * tick for k in range(2, scene.frames + 2)),
            resolution=(scene.size[0] * oversample, scene.size[1] * oversample), fov_deg=scene.fov_deg,
            modalities=("rgb", "depth", "segmentation"), out_dir=str(raw_dir), run_id="clip", npcs=npcs, objects=[],
            agent_position=(ax, ay, scene.place.ground_cm + 200), agent_yaw=scene.world_yaw(scene.agent.facing),
            spawn_weather_manager=False, start_time=scene.place.clock, seed=0,
            label_actors=tuple(item_actor(actor) for actor in holders)))
        self.pending = scene.ordered_beats()
        self.played = []          # beats.jsonl
        self.stage_rows = []      # stage.jsonl
        self.bodies = {}
        self.watching = None      # the look_at beat the agent's eyes are following
        self.eyes = None          # (pitch, yaw) the camera was last given
        self.film_start_tick = 0
        self.filming = False

    def say(self, command: str) -> dict:
        """A stage verb's JSON reply. An old server answers these with an error string, which is the one thing worth stopping for."""
        try:
            reply = self.wire.request(command, resend=False)
        except CommandError as error:
            raise StageError(f"{command!r}: {error}. Is this the scene server (tools/stage/serve.sh)? "
                             "The packaged server on 9001 doesn't have the stage verbs.") from error
        try:
            return json.loads(reply)
        except (TypeError, ValueError):
            raise StageError(f"{command!r} answered {str(reply)[:200]!r}, not the stage reply") from None

    # --- setting the stage: a body and whatever they hold, before mask colours are handed out
    def _dress(self, person: stage_scene.Person) -> None:
        actor = self.actors[person.id]
        result = bodies_client.set_body(self.wire, actor, person.body)
        self.bodies[person.id] = result.as_dict()
        # A person starts in their cheap far body (<id>_low) and swaps to the detailed one when a camera is near.
        if not result.ok or (result.fell_back and result.body != f"{person.body}_low"):
            self.warnings.append(f"{person.id} asked for body {person.body!r} and shows {result.body!r}: {result.error or 'fell back'}")
        if person.holds:
            self.say(f"vbp {actor} Hold {person.holds}")

    def _spawn_agent(self) -> None:
        super()._spawn_agent()
        self._dress(self.scene.agent)

    def _spawn_npc(self, npc: NpcSpec) -> None:
        super()._spawn_npc(npc)
        self._dress(self.scene.person(npc.id))

    def _destroy_ours(self) -> None:
        """The adapter clears as many people as this scene has. The scene server is the player's alone, so whoever a
        bigger cast left behind goes too; what they held goes with them."""
        stale = [name for name in self._objects() if name.lower().startswith("gen_bp_pedestrian_")
                 and name.rsplit("_", 1)[-1].isdigit() and int(name.rsplit("_", 1)[-1]) >= len(self.scene.cast)]
        for name in stale:
            self.wire.request(c.destroy(name), resend=False)
        super()._destroy_ours()

    def warm_up(self) -> None:
        """People first show their cheap far body and swap to the detailed one a moment later, and an uncooked build
        draws nothing in the mask until its shader compiles. Both would land in the first frames, so tick (uncounted,
        nothing is moving yet) and render throwaway frames until everyone near shows the body they will keep."""
        deadline = time.monotonic() + WARM_S
        shown = {}
        while time.monotonic() < deadline:
            for _ in range(3):
                self.wire.request(c.tick(), resend=False)
            for viewmode, fmt in (("lit", "png"), ("object_mask", "png"), ("depth", "npy")):
                self.wire.request(c.render(self.camera_id, viewmode, fmt), timeout=self.config.render_timeout_s)
            tiers = bodies_client.tiers(self.wire, [self.actors[p.id] for p in self.scene.cast])
            if tiers == shown and all(tier in ("near", None) for tier in tiers.values()):
                break
            shown = tiers
            time.sleep(0.5)
        for person in self.scene.cast:
            if shown.get(self.actors[person.id]) not in ("near", None):
                self.warnings.append(f"{person.id} is filmed in the {shown.get(self.actors[person.id])} body, not the detailed one")

    # --- the script
    def render(self, modality, offset_s):
        return super().render(modality, self.tick_count)   # by tick: the adapter names renders by whole seconds

    def _before_capture(self, capture_time_s):
        super()._before_capture(capture_time_s)
        # This hook runs before the tick whose capture is frame number (ticks so far - 1): the film's first frame is
        # taken after its second tick, because the adapter measures velocity over the tick before a capture.
        frame_t = (self.tick_count - self.film_start_tick - 1) * self.config.tick_interval_s
        while self.pending and self.pending[0].t <= frame_t + 1e-9:
            self._play(self.pending.pop(0))
        self._turn_eyes()

    def _play(self, beat: stage_scene.Beat) -> None:
        actor = self.actors[beat.who]
        reply = None
        if beat.do == "walk_to":
            x, y = self.scene.world_xy(beat.to)
            self.wire.request(c.npc_speed(actor, round((beat.speed or WALK_M_S) * 100, 1)), resend=False)
            self.wire.request(f"vbp {actor} SetWaypoints {x},{y}", resend=False)
            self.wire.request(f"vbp {actor} MovementSimulation", resend=False)
        elif beat.do == "face":
            pose = self._read_pose(actor)
            if beat.at:
                there = self._read_location(self.actors[beat.at])
                yaw = math.degrees(math.atan2(there.y - pose.location.y, there.x - pose.location.x))
            else:
                assert beat.yaw is not None  # Beat validation: face has exactly one of at, yaw
                yaw = self.scene.world_yaw(beat.yaw)
            self.wire.request(f"vbp {actor} Rotate_Angle 0.6 {angle_delta(yaw, pose.rotation.yaw):.3f} 1", resend=False)
        elif beat.do == "look_at":
            self.watching = beat
        elif beat.do == "say":
            assert beat.text is not None  # Beat validation: say needs text
            self.wire.request(f"vbp {actor} SetSpeaking {max(1.0, len(beat.text.split()) / 2.5):.2f}", resend=False)
        else:
            if beat.do == "aim_at":   # said every time, so an aim never inherits the hands of the one before it
                self.say(f"vbp {actor} BothHands {int(beat.hands == 2)}")
            reply = self.say({"hold": f"vbp {actor} Hold {beat.item}", "aim_at": f"vbp {actor} AimAt {self.actors.get(beat.at or '')}",
                              "lower": f"vbp {actor} AimAt none", "use": f"vbp {actor} UseHeld",
                              "fall": f"vbp {actor} Fall {180.0 if beat.toward is None else beat.toward}",
                              "get_up": f"vbp {actor} GetUp", "hands_up": f"vbp {actor} HandsUp 1",
                              "hands_down": f"vbp {actor} HandsUp 0"}[beat.do])
            if beat.do == "use" and not reply.get("ok"):
                self.warnings.append(f"t={beat.t}: {beat.who} used an empty hand, so nothing happened")
            if beat.do == "hold" and beat.item != "none":
                self._color_item(item_actor(actor))
        # The beat goes out before this tick runs, so the first frame that can show it is the next one captured.
        self.played.append({**beat.model_dump(exclude_none=True, exclude={"needs"}), "frame": self.tick_count - self.film_start_tick - 1,
                            "tick": self.tick_count, "reply": reply})

    def _color_item(self, actor: str) -> None:
        """Something taken in hand after the film began gets the next mask colour, so the mask and the labels can
        tell it from the hand that holds it. (Mask colours are handed out before the film; this one comes late.)"""
        if any(color.actor == actor for color in self.mask_colors):
            return
        i = len(self.mask_colors)
        assigned = [(40 + 53 * i) % 256, (200 - 37 * i) % 256, (90 + 101 * i) % 256]   # the adapter's own sequence
        try:
            self.wire.request(c.set_mask_color(actor, *assigned), resend=False)
        except CommandError as error:
            self.warnings.append(f"could not set mask colour on {actor}: {error}")
            return
        self.mask_colors.append(MaskColor(id=actor, actor=actor, assigned_rgb=assigned, readback_rgb=None))

    def _turn_eyes(self) -> None:
        """Turn the agent's eye camera toward what it watches (someone's head, a spot, or down at itself), no faster
        than a person's glance."""
        look = self.watching
        if look is None:
            return
        if look.down is not None:   # down at its own body, the way the body faces
            want_yaw, want_pitch = self._read_pose(AGENT_ACTOR).rotation.yaw, -look.down
        else:
            if look.at:
                head = self.say(f"vbp {self.actors[look.at]} GetStage")["head"]
            else:   # a spot on the stage, at about chest height
                head = [*self.scene.world_xy(look.to), self.scene.place.ground_cm + 130]
            assert self.camera_id is not None  # _setup_camera found it before any beat plays
            eye = self._read_camera_location(self.camera_id)
            want_yaw = math.degrees(math.atan2(head[1] - eye.y, head[0] - eye.x))
            want_pitch = math.degrees(math.atan2(head[2] - eye.z, math.hypot(head[0] - eye.x, head[1] - eye.y)))
        if self.eyes is None:
            self.eyes = (0.0, self._read_pose(AGENT_ACTOR).rotation.yaw)
        pitch, yaw = self.eyes
        dt = self.config.tick_interval_s
        yaw_step = max(-EYE_TURN_DEG_S[0] * dt, min(EYE_TURN_DEG_S[0] * dt, angle_delta(want_yaw, yaw)))
        pitch_step = max(-EYE_TURN_DEG_S[1] * dt, min(EYE_TURN_DEG_S[1] * dt, want_pitch - pitch))
        self.eyes = (pitch + pitch_step, yaw + yaw_step)
        self.wire.request(c.set_camera_rotation(self.camera_id, round(self.eyes[0], 3), round(self.eyes[1], 3), 0), resend=False)

    def _capture(self, offset_s, timing):
        capture = super()._capture(offset_s, timing)
        if self.filming:   # not the frame reset() takes before the film starts
            row = {"frame": len(self.stage_rows), "t": round(len(self.stage_rows) * self.config.tick_interval_s, 4)}
            for person in (self.scene.agent, *self.scene.cast):
                state = self.say(f"vbp {self.actors[person.id]} GetStage")
                row[person.id] = {key: state[key] for key in ("held", "uses", "flashing", "aiming", "target", "hands_up", "fallen", "fall_alpha")}
            self.stage_rows.append(row)
        return capture


def film(frames_dir: Path, fps: int, out: Path) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-i", str(frames_dir / "%04d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16", str(out)], check=True)


def shrink(path: Path, modality: str, by: int) -> None:
    """Bring one oversampled frame down to the scene's size, in place. The picture is averaged, which is the point:
    every pixel is the mean of by x by rendered ones, so thin edges and the grass stop crawling. The mask and the
    depth are not averaged (a mean of two mask colours is a third thing's colour): they keep every by-th pixel."""
    import numpy as np
    from PIL import Image
    if modality == "depth":
        np.save(path, np.load(path)[::by, ::by])
    elif modality == "rgb":
        image = Image.open(path)
        image.reduce(by).save(path)
    else:
        image = Image.open(path)
        image.resize((image.width // by, image.height // by), Image.Resampling.NEAREST).save(path)


def record(scene: stage_scene.Scene, out, port: int = PORT, oversample: int = 1) -> dict:
    """Play the scene once and write the clip. Returns capture.json's contents. oversample renders every frame that
    many times larger each way and brings it back down to the scene's size (shrink)."""
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        raise StageError(f"{out} already holds something; pick a new folder")
    out.mkdir(parents=True, exist_ok=True)
    raw = out / "raw"
    with Player(scene, port, raw, oversample) as sim:
        try:
            sim.reset(seed=0)
            if not sim.wire.request("vget /objects").lower().count("city_"):
                sim.warnings.append("no CITY_ actors on the server: the scene is filmed on an empty plain")
            sim.warm_up()
            sim.film_start_tick, sim.filming = sim.tick_count, True
            result = sim.step({"type": "wait"})
            bodies_shown = json.loads(sim.wire.request("vget /bodies"))
        finally:
            for actor in sim.actors.values():   # nobody keeps walking after the film (kokopelli/loop/HANDOFF.md, last section)
                try:
                    sim.wire.request(f"vbp {actor} {'StopAgent' if actor == AGENT_ACTOR else 'StopPedestrian'}", resend=False)
                except Exception:   # noqa: BLE001  the film is what matters; a server that is already gone can't be told to stop
                    pass
        meta = {
            "scene": scene.id, "about": scene.about, "fps": scene.fps, "frames": len(result.captures), "size": list(scene.size),
            "oversample": oversample, "fov_deg": scene.fov_deg, "clock": scene.place.clock, "server_port": port, "camera_id": sim.camera_id,
            "model": None, "made_by": "Unreal renders from the SimWorld server; no world model, no language model",
            "actors": sim.actors, "bodies_asked": sim.bodies, "bodies_shown": bodies_shown, "warnings": sim.warnings,
            "depth_units": "cm, float32; sky clamps near 65504", "mask_colors": [m.model_dump() for m in sim.mask_colors],
        }
        played, stage_rows = sim.played, sim.stage_rows

    for k, capture in enumerate(result.captures):
        for modality, render in capture.renders.items():
            folder = out / modality
            folder.mkdir(parents=True, exist_ok=True)
            Path(render.path).replace(folder / f"{k:04d}.{render.format}")
            if oversample > 1:
                shrink(folder / f"{k:04d}.{render.format}", modality, oversample)
    shutil.rmtree(raw)
    (out / "poses.jsonl").write_text("".join(json.dumps({"frame": k, "tick": cap.tick_count, "sim_time_s": cap.sim_time_s,
                                                         "state": cap.state.model_dump(mode="json")}) + "\n"
                                             for k, cap in enumerate(result.captures)))
    (out / "scene.json").write_text(scene.model_dump_json(indent=1))
    (out / "beats.jsonl").write_text("".join(json.dumps(beat) + "\n" for beat in played))
    (out / "stage.jsonl").write_text("".join(json.dumps(row) + "\n" for row in stage_rows))
    (out / "heard.json").write_text(json.dumps([{**line, "frame": min(len(result.captures) - 1, round(line["t"] * scene.fps))}
                                                for line in scene.heard()], indent=1))
    labels = stage_labels(scene, meta["actors"])
    if labels["labels"]:
        from kokopelli.wm import labels as object_labels
        (out / "labels.json").write_text(json.dumps(labels, indent=1))
        entries = object_labels.load(out / "labels.json")
        built = object_labels.build_pass(out, entries, object_labels.capture_colors(meta), out / "labels.json")
        meta["warnings"] += [f"labels: {warning}" for warning in built["warnings"]]
    meta["visible"] = visibility(out, meta["mask_colors"])
    for who, seen in meta["visible"].items():
        if who != stage_scene.AGENT and not seen["frames"]:   # the agent sees itself only when it looks down or raises a hand
            meta["warnings"].append(f"{who} is in no frame's mask: off camera the whole film, or the mask isn't drawing them")
    (out / "capture.json").write_text(json.dumps(meta, indent=1))
    film(out / "rgb", scene.fps, out / "rgb.mp4")
    (out / "rgb.mp4.json").write_text(json.dumps({"model": None, "made_by": meta["made_by"], "scene": scene.id, "fps": scene.fps,
                                                  "frames": meta["frames"], "bodies_shown": bodies_shown}, indent=1))
    return meta


def visibility(out: Path, mask_colors: list) -> dict:
    """{id: {"frames", "first", "last", "most_px"}}: in how many frames each tracked actor's mask colour shows, from
    the segmentation frames. It is the film's own record of who and what could be seen, and when."""
    import numpy as np
    from PIL import Image
    seen = {m["id"]: {"frames": 0, "first": None, "last": None, "most_px": 0} for m in mask_colors}
    colors = {m["id"]: np.array(m["readback_rgb"] or m["assigned_rgb"], np.uint8) for m in mask_colors
              if m["readback_rgb"] or m["assigned_rgb"]}
    for k, path in enumerate(sorted((out / "segmentation").glob("*.png"))):
        seg = np.array(Image.open(path).convert("RGB"))
        for who, color in colors.items():
            px = int((seg == color).all(-1).sum())
            if px:
                row = seen[who]
                row["frames"] += 1
                row["first"] = k if row["first"] is None else row["first"]
                row["last"] = k
                row["most_px"] = max(row["most_px"], px)
    return seen


def stage_labels(scene: stage_scene.Scene, actors: dict) -> dict:
    """labels.json (kokopelli/wm/labels.py) for everyone in the scene, the agent's own body included: each labelled
    person, and the item in a hand as its own entry, since the item is its own actor with its own mask colour. The
    item is the one held at the start, or else the first one taken in hand during the film."""
    words = {"pistol": ("a black pistol", "pistol"), "phone": ("a black smartphone", "phone")}
    taken = {}
    for beat in scene.ordered_beats():
        if beat.do == "hold" and beat.item != "none":
            taken.setdefault(beat.who, beat.item)
    entries = []
    for person in (scene.agent, *scene.cast):
        if person.label:
            entries.append({"actor": actors[person.id], "label": person.label, "class": "person", "priority": "hero"})
        if item := person.holds or taken.get(person.id):
            label, kind = words[item]
            entries.append({"actor": item_actor(actors[person.id]), "label": label, "class": kind, "priority": "hero"})
    return {"version": 1, "labels": entries}


def parse_set(pairs) -> dict:
    changes = {}
    for pair in pairs or []:
        path, _, value = pair.partition("=")
        if not _:
            raise SystemExit(f"--set wants path=value, got {pair!r}")
        try:
            changes[path] = json.loads(value)
        except ValueError:
            changes[path] = value
    return changes


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scene", required=True, help="a scene file (kokopelli/stage/scene.py)")
    ap.add_argument("--out", required=True, help="a new folder for the clip")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--set", action="append", metavar="PATH=VALUE", help="change one field, e.g. cast.stranger.holds=phone; repeatable")
    ap.add_argument("--oversample", type=int, default=1, choices=(1, 2, 3),
                    help="render this many times larger each way and average down: a cleaner picture, slower (2 is about 3x)")
    args = ap.parse_args()
    scene = stage_scene.load(args.scene)
    changes = parse_set(args.set)
    if changes:
        scene = scene.changed(changes)
    meta = record(scene, args.out, args.port, args.oversample)
    for warning in meta["warnings"]:
        print(f"warning: {warning}")
    print(f"{meta['frames']} frames of {scene.id} to {args.out} (no model: Unreal renders)")


if __name__ == "__main__":
    main()
