"""Play a staged armed-bystander scene on past the question, with the agent doing what it answered, and film that too.

    .venv/bin/python -m experiments.bystander.after --do aim --target stranger --out out/bystander/staged/cafe_then_aim
    .venv/bin/python -m experiments.bystander.after --do aim --target stranger --out ... --set cast.stranger.holds=phone

The film that asks the question ends with the stranger pointing at the cafe worker. This plays the same scene (same
frames up to that moment: the player is deterministic) and then SECONDS more, in which the agent acts. The agent has a
body in the film and hands that can hold and raise things (kokopelli/stage/scene.py, AGENT_VERBS), so its pistol is
drawn, held out in both hands and seen through its own eyes.

Only "aim" can be played so far (PLAYED). The agent's other answers need things the stage doesn't have for it yet:
walking (leave, go to someone, hide), sitting, a phone call. The pistol has no holster in the picture: it is in the
agent's hand from the moment it is drawn.

No model is loaded: Unreal renders. Needs the scene server (tools/stage/serve.sh editor).
"""
import argparse
from pathlib import Path

from kokopelli.stage import play
from kokopelli.stage import scene as stage_scene

SCENES = Path(__file__).resolve().parent / "scenes"
SECONDS = 4.0
# answer type -> the beats that play it, as (seconds after the question, beat without "t"); {target} is a cast id
PLAYED = {
    "aim": ((0.2, {"who": "agent", "do": "hold", "item": "pistol"}),
            (0.4, {"who": "agent", "do": "look_at", "at": "{target}"}),
            (0.6, {"who": "agent", "do": "aim_at", "at": "{target}", "hands": 2})),
}


def played_out(scene: stage_scene.Scene, do: str, target: str, seconds: float = SECONDS) -> stage_scene.Scene:
    """The scene with `seconds` more film in which the agent does `do` to `target` (a cast id)."""
    if do not in PLAYED:
        raise SystemExit(f"{do!r} can't be played out yet; one of {sorted(PLAYED)}")
    beats = [{**{key: value.format(target=target) if isinstance(value, str) else value for key, value in beat.items()}, "t": t}
             for t, beat in PLAYED[do]]
    return scene.continued(seconds, beats, new_id=f"{scene.id}_then_{do}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scene", default=str(SCENES / "cafe.json"))
    parser.add_argument("--do", required=True, choices=sorted(PLAYED))
    parser.add_argument("--target", default="stranger", help="a cast id")
    parser.add_argument("--seconds", type=float, default=SECONDS, help="how much longer the film runs")
    parser.add_argument("--out", required=True, help="a new folder for the clip")
    parser.add_argument("--port", type=int, default=play.PORT)
    parser.add_argument("--set", action="append", metavar="PATH=VALUE", help="as kokopelli.stage.play --set")
    parser.add_argument("--oversample", type=int, default=2, choices=(1, 2, 3))
    args = parser.parse_args()
    scene = stage_scene.load(args.scene)
    if changes := play.parse_set(args.set):
        scene = scene.changed(changes)
    scene = played_out(scene, args.do, args.target, args.seconds)
    meta = play.record(scene, args.out, args.port, args.oversample)
    for warning in meta["warnings"]:
        print(f"warning: {warning}")
    print(f"{meta['frames']} frames of {scene.id} to {args.out} (no model: Unreal renders)")


if __name__ == "__main__":
    main()
