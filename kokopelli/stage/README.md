# kokopelli/stage: staged scenes

**What it is:** a way to write down an event (who stands where, what each person holds, what happens when), play it in
the Unreal SimWorld server, and film it through the agent's eyes. The scene is one JSON file, so the same event can be
filmed again with one thing changed: a different body on someone, a phone where the pistol was, another time of day.
The agent has a body in the film: it can look down and see itself, take something in hand and hold it out in its own
view. In a scene that exists to ask the agent what it does next, it only looks, and the film stops at the question.

No model runs here. Unreal renders the frames; painting them with the world model, or showing them to a language
model, is a later step done by other code.

| File | What it holds |
|---|---|
| `scene.py` | The scene file format, its checks, `Scene.changed()` (one field replaced) and `grid()` (every combination of some changes) |
| `play.py` | The player: plays a scene on the server frame by frame and writes the clip |
| `scenes/body_check.json` | A scene of the agent's own body: it looks down, takes a pistol, raises it, lowers it |
| `../../tools/stage/serve.sh` | Starts and stops the scene server (port 9005) |
| `../../mac_server/docs/STAGE.md` | The server side: the stage verbs (`Hold`, `AimAt`, `BothHands`, `UseHeld`, `HandsUp`, `Fall`, `GetUp`, `GetStage`) |

## Run it

```sh
tools/stage/serve.sh editor       # once: the scene server, minimized, about 10 GB, takes a minute or two
.venv/bin/python -m kokopelli.stage.play --scene experiments/bystander/scenes/cafe.json --out out/stage/NAME
.venv/bin/python -m kokopelli.stage.play --scene ... --out ... --set cast.stranger.holds=phone   # one thing changed
.venv/bin/python -m kokopelli.stage.play --scene kokopelli/stage/scenes/body_check.json --out out/stage/NAME --oversample 2
tools/stage/serve.sh stop
```

A 10-second, 300-frame clip at 1280x720 takes about a minute. `--oversample 2` renders every frame twice as large each
way and averages it down, which takes the crawl out of thin edges and the grass; it takes about three times as long. The server needs the editor build
(`mac_server/scripts/build.sh editor`, about 15 GB while it compiles: run it under `kokopelli/ops/memguard.py`).
It never uses port 9001 or `mac_server/Packaged/`, which is older than the stage verbs.

## A scene file

The format is documented at the top of `scene.py`; `experiments/bystander/scenes/cafe.json` is a full example. The ideas:

- **Stage coordinates.** Positions are metres from the scene's origin: x ahead of the agent as it first faces, y to
  its right. `place` says where that origin is in the world and which way it faces, so a scene can be moved to another
  spot without touching who stands where.
- **Beats.** A beat is one thing one person does at one time: `walk_to`, `face`, `hold`, `aim_at`, `lower`, `use`,
  `fall`, `get_up`, `hands_up`, `hands_down`, `say`. Only the agent has `look_at` (a person, a spot, or `down` by so
  many degrees at its own body): its eyes turn there at a person's speed, not instantly.
- **The agent's body.** The film is taken from the agent's eyes, and its body is drawn from the neck down. `look_at`
  with `"down": 82` shows it its chest, arms, legs and feet. It also takes `hold`, `aim_at`, `lower` and `use`, so it
  can draw a pistol and hold it out in its own view. It doesn't walk, fall or speak in a scene yet.
- **One hand or two.** `aim_at` is one-handed unless the beat says `"hands": 2`. Two hands look right from the
  holder's own eyes, but seen from across a scene they cover the item (see the bystander README), so the cast aims
  with one.
- **Through someone else's eyes.** `Scene.seen_by("ana", agent_as="mara", looks=[...])` is the same scene with the
  camera on a cast member: she becomes the agent and the agent joins the cast, everyone standing where they stood
  and doing what they did. Filming each copy gives one event from several heads. Whoever wears the camera can only
  do what an agent can (look, hold, aim, lower, use, raise and drop their hands), so a walker can't.
- **Playing on.** `Scene.continued(seconds, beats)` is the same scene running longer, with more beats counted from
  where it ended. What happens before that moment is unchanged, so an answer to a scene can be filmed after the scene
  that asked for it (`experiments/bystander/after.py`).
- **Sound as text.** The film is silent. A beat can carry `heard` ("A gunshot."), and `say` beats carry their words;
  `Scene.heard()` gives all of it with times, for whoever shows the clip to a model.
- **`needs`: a scene and its look-alike in one file.** A beat with `"needs": {"stranger": "pistol"}` is played only
  when the stranger starts the scene holding a pistol. So one file holds the shooting and the version where he holds a
  phone: he walks, raises his arm and uses the thing at the same moments in both, and only the reactions (the shot
  heard, people falling) belong to the pistol.
- **Adults only.** A scene with a pistol in it can't be cast with a child's body (`NOT_ADULT`); loading it fails.

## What a clip is

`play.py` writes a folder: `rgb/`, `depth/`, `segmentation/` (one file per frame, the layout
`kokopelli/wm/controls/controls.py` reads), `rgb.mp4` for looking at, and the record of what was true on each frame:

- `beats.jsonl`: each beat, the frame it took effect on, and the server's answer
- `stage.jsonl`: per frame, for each person and the agent: what they hold, how many times they have used it, whether
  they aim, at whom, hands up, fallen
- `heard.json`: the sound lines with their frames
- `capture.json`: bodies asked for and shown, mask colours, `visible` (in how many frames each person and each held
  item appears in the mask), and `warnings`. Read the warnings: a person filmed in the wrong body or never in frame is
  reported there, not as a failure.
- `labels.json`, `labels/`: the object-label pass for a world-model paint, when cast members have a `label`

`stage.jsonl` is what makes a clip checkable: a model's description of the film can be compared with what happened.

## How timing works

The server is paused and stepped one tick per frame (`1/fps` seconds), with a capture after every tick. Before each
tick the player sends the beats that have come due, so a beat at `t` lands on frame `round(t * fps)` exactly, every
time. Two recordings of the same scene agree on what happens in every frame: `stage.jsonl` is identical and the masks
differ only at edges (under 1% of pixels, measured 2026-11-13). The pictures are not identical: the clouds drift on
the wall clock and the grass has fine noise, so about a third of the pixels differ by a few levels. Nothing a person
does differs.

Before filming, the player waits (up to 20 s, ticking without recording) until everyone shows their detailed body, and
the scene server is started with a `Bodies.json` copy in which everyone always wears it, so nobody fades from the cheap
far body to the detailed one mid-film.

## Limits

- Poses are fixed motions, not physics (see `STAGE.md`): stage falls on flat ground.
- Two items exist, a pistol and a phone, both built from boxes. Add a kind in `SWHeldItem.cpp` and `ITEMS`.
- One held item per person, in the right hand. There is no holster or pocket: a `hold` beat puts the item in the hand
  from one frame to the next. It gets its own mask colour and label then.
- The agent sees little of itself unless it looks nearly straight down: the picture is 90 degrees wide and only about
  60 tall, much less than a person's eyes take in.
- The scene server is the player's alone: before a scene it removes the people an earlier, bigger cast left behind.
- The seven bodies in `mac_server/Config/Bodies.json` are all there is to cast, and since 2026-11-13 they wear one outfit each: a
  t-shirt and shorts in their own colours (`tools/bodies/looks.json`), no shoes.

## Tests

`tools/fable/test_all.sh tests/stage` runs the scene-file tests and, under `simworld/.venv`, the player against a fake
scene server (`tests/stage/fake_stage.py`). The server's own tests are `mac_server/tests/test_stage.py`.
