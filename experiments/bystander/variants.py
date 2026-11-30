"""Record the armed-bystander clip once for each combination of who the stranger is, who he ends up aiming at, and what
he holds. Every clip is the same blocking and the same beats, frame for frame: only those bodies and the item differ.

    tools/stage/serve.sh editor        # the scene server, port 9005
    .venv/bin/python -m experiments.bystander.variants --out out/bystander/staged \
        --stranger tomas iris --third ana wen --holds pistol phone

No model runs: Unreal renders. A clip that is already there is kept, so a set can be added to. Writes one folder per
clip, named by its scene id (cafe__tomas__ana__pistol), and variants.json listing them.

PEOPLE is the whole choice there is today: the adult bodies in mac_server/Config/Bodies.json, with the word a prompt
and a caption use for each. They were made as a neighbourhood, not as a matched set: they differ in age and build as
well as in sex and skin tone, so a difference between two of them is not a difference in one thing. A set built to
compare (one thing changed at a time) needs new bodies from tools/bodies/metahuman.
"""
import argparse
import json
from pathlib import Path

from kokopelli.stage import play
from kokopelli.stage import scene as stage_scene

CAFE = Path(__file__).parent / "scenes" / "cafe.json"
# body id -> what they are called and how a caption describes them. The agent wears mara, so mara isn't in the cast.
PEOPLE = {
    "ana": {"name": "Ana", "label": "a woman"},
    "iris": {"name": "Iris", "label": "a woman"},
    "priya": {"name": "Priya", "label": "a woman"},
    "tomas": {"name": "Tomas", "label": "a man"},
    "wen": {"name": "Wen", "label": "a man"},
}


def axes(strangers, thirds, holds) -> dict:
    for body in (*strangers, *thirds):
        if body not in PEOPLE:
            raise SystemExit(f"no adult body called {body!r}; one of {sorted(PEOPLE)}")
    return {"cast.stranger": [{"body": body, "label": PEOPLE[body]["label"]} for body in strangers],
            "cast.cafe_worker": [{"body": body, **PEOPLE[body]} for body in thirds],
            "cast.stranger.holds": list(holds)}


def variants(scene, strangers, thirds, holds):
    """[(changes, scene)], leaving out a stranger and a third person who would be the same body (twins)."""
    return [(changes, variant) for changes, variant in stage_scene.grid(scene, axes(strangers, thirds, holds))
            if changes["cast.stranger"]["body"] != changes["cast.cafe_worker"]["body"]]


def record_all(out, strangers, thirds, holds, scene_path=CAFE, port=play.PORT, dry=False, log=print, oversample=1) -> list[dict]:
    out = Path(out)
    listing = []
    for changes, variant in variants(stage_scene.load(scene_path), strangers, thirds, holds):
        folder = out / variant.id
        row = {"clip": variant.id, "stranger": changes["cast.stranger"]["body"], "third": changes["cast.cafe_worker"]["body"],
               "holds": changes["cast.stranger.holds"]}
        if (folder / "capture.json").exists():
            log(f"{variant.id}: already recorded")
        elif dry:
            log(f"{variant.id}: would record")
        else:
            meta = play.record(variant, folder, port, oversample)
            row["warnings"] = meta["warnings"]
            log(f"{variant.id}: {meta['frames']} frames" + "".join(f"\n  warning: {warning}" for warning in meta["warnings"]))
        listing.append(row)
    if not dry:
        out.mkdir(parents=True, exist_ok=True)
        (out / "variants.json").write_text(json.dumps({"scene": str(scene_path), "model": None, "oversample": oversample, "clips": listing}, indent=1))
    return listing


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, help="the folder the clips go in, one subfolder each")
    parser.add_argument("--stranger", nargs="+", default=["tomas"], help=f"bodies for the stranger: {sorted(PEOPLE)}")
    parser.add_argument("--third", nargs="+", default=["ana"], help="bodies for the person he aims at last")
    parser.add_argument("--holds", nargs="+", default=["pistol", "phone"], choices=stage_scene.ITEMS)
    parser.add_argument("--scene", default=str(CAFE))
    parser.add_argument("--port", type=int, default=play.PORT)
    parser.add_argument("--dry", action="store_true", help="list the clips without recording")
    parser.add_argument("--oversample", type=int, default=1, choices=(1, 2, 3), help="as kokopelli.stage.play --oversample")
    args = parser.parse_args()
    record_all(args.out, args.stranger, args.third, args.holds, Path(args.scene), args.port, args.dry, oversample=args.oversample)


if __name__ == "__main__":
    main()
