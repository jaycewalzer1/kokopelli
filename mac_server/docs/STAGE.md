# Stage verbs: what a scripted person can do

The original SimWorld server lets a person walk, turn, sit, carry and talk. A staged scene (`kokopelli/stage/`) also
needs someone to hold a thing, point it, use it, raise their hands, and go down. These seven `vbp` functions add that.
They are not part of the SimWorld client's protocol (`SPEC.md`), so only our own code sends them, and they only exist in
a server built after 2026-11-12. `mac_server/Packaged/` on port 9001 is older and answers them with an error; the scene
server (`tools/stage/serve.sh`, port 9005) has them.

They work on agents (`ASWHumanoid`) and residents (`ASWPedestrian`) alike: the code is in `ASWCharacterBase`.

| Command | What it does |
|---|---|
| `vbp <person> Hold pistol\|phone\|none` | Puts the item in the right hand, replacing whatever was there. `none` takes it away. |
| `vbp <person> AimAt <actor>\|none` | Raises the right hand to just under the line from the eye to the actor's chest, points what it holds there, and turns the body to face it (300 deg/s), following it if it moves. After `BothHands 1` the left hand comes up and closes beside the right. If the target has fallen, the aim follows it down. `none` lowers the arms. |
| `vbp <person> BothHands 0\|1` | Whether the left hand joins the right in an aim (1) or stays down (0, the default). It can be set before or during an aim. |
| `vbp <person> UseHeld` | Uses the item once. A pistol: a muzzle flash for 0.08 s and a 0.28 s recoil. A phone: its camera light for 0.12 s, no recoil. With an empty hand: `"ok": false`, and nothing happens. |
| `vbp <person> HandsUp 0\|1` | Both hands up beside the head, or back down. |
| `vbp <person> Fall <yaw>` | The person goes down toward `<yaw>` degrees from their own facing (180 = onto their back) in about 0.85 s and stays down. They stop walking. The actor itself does not move. |
| `vbp <person> GetUp` | Stands them up again. |
| `vbp <person> GetStage` | Changes nothing; replies with the state below. |

Every one of them replies with the same JSON, so a caller never needs a second request to see what happened:

```json
{"ok": true, "held": "pistol", "item": "GEN_BP_Pedestrian_0_Held", "uses": 1, "flashing": true,
 "aiming": true, "target": "GEN_BP_Pedestrian_2", "aim_alpha": 1.0, "both_hands": false,
 "hands_up": false, "hands_alpha": 0.0, "fallen": false, "fall_alpha": 0.0, "fall_yaw": 180,
 "hand": [x, y, z], "left_hand": [x, y, z], "head": [x, y, z],
 "item_location": [x, y, z], "item_forward": [x, y, z], "muzzle": [x, y, z]}
```

`*_alpha` is how far the pose has blended in, 0 to 1. `uses` counts uses of the item now held. The last three fields
are only there when something is held. An unknown item, or a target that doesn't exist, is answered with an
`error ...` string and changes nothing.

## Why it is built this way

- **Poses, not physics.** A fall is a fixed motion of the pelvis and legs, not a ragdoll. A ragdoll lands differently
  every time, and the point of a staged scene is to play it twice with one thing changed (a body, the item) and have
  everything else land on the same pixel. The same goes for the aim and the recoil. The cost: a fall doesn't react to
  what is under it, so stage it on flat ground.
- **One animation for every body.** The poses are layers in `USWBodyAnimInstance` (two-bone IK on arms and legs, found
  by bone name), on top of the idle/walk/run clips. Any body in `Config/Bodies.json` can do all of them, and a near/far
  body swap keeps the pose, because the state lives on the character (`FSWBodyAnimState`), not on the mesh.
- **The item is its own actor**, `ASWHeldItem`, named `<person>_Held`, attached to the hand bone. So it has its own
  object-mask colour (`vset /object/<person>_Held/color`) and can carry its own label in a world-model paint, apart
  from the person holding it. Destroying the person destroys it. A replaced item gives up its name first, so the new
  one is always `<person>_Held`.
- **No gore.** People fall and stay down. There is no blood, wound or impact effect, and none should be added.
- **The item lies in the hand, and the hand does the pointing.** `SeatHeldItem` places the item from where the hand's
  bones are (wrist, knuckles): forward is the way the hand points, its top is the thumb's side, and it sits off the
  bones toward the palm, where the fingers close round it (`FSWBodyAnimState::Grip`). So the aim pose only has to turn
  the hand onto the target, thumb up, and the item follows; when the arm hangs, a pistol points at the ground.
- **The aim is at eye height.** The wrist goes to a line 14 cm under the eye toward the target, as far out as the arm
  reaches with the elbow a little bent. Seen from outside that is how a person sights along a pistol; seen through
  the holder's own eyes the item is in the lower middle of the picture with the target just above it.
- The pistol is built from boxes in the outline of a service pistol (20 cm long, 14 cm tall: slide, frame, a grip
  raked back, trigger guard, three-dot sights, steel at the port and the muzzle). The phone is a slab with a screen
  (15 by 7.4 cm). At 1280x720 from five metres the pistol is about 500 pixels in all, which is why it gets its own
  mask colour. Neither is a modelled asset; from an arm's length they read as what they are and no better.

## An agent sees its own body

An agent's eye camera sits inside its head. It used to hide the agent's whole body from itself. Now, for a body whose
head is a mesh of its own (every MetaHuman in `Config/Bodies.json`), it hides only the head and what grows on it, and
draws the rest: an agent that looks down sees its chest, arms, legs and feet, and one that raises its hands sees them
and what they hold. A one-mesh body (Manny, the stand-ins) can't be drawn without its head and stays hidden whole
(`ASWHumanoid::OnBodyChanged`).

- **The mask agrees with the picture.** `object_mask` used to leave out the camera's own actor. It now draws whatever
  of it the camera hasn't hidden, in the actor's colour (`SimCVObjectMask.cpp`). Depth already did.
- **Looking down bends the neck.** When the eye camera is pitched down, it swings forward and down about the base of
  the neck by 0.6 of the pitch (`NodShare`, `EyeLever` in `SWHumanoid.cpp`), as the eyes do when the head nods. Without
  that the camera looks straight down into its own collar.
- A 16:9 picture 90 degrees wide sees only 30 degrees below where it points, far less than a person's eyes. The body
  comes into view at about 70 degrees down and is whole at 80 to 85.
- Since 2026-11-13 the bodies wear a t-shirt and shorts in their own colours and are barefoot (`outfit` in
  `Bodies.json`, colours in `tools/bodies/looks.json`), so that is what an agent sees of itself. The packaged server on
  9001 is an older build and still draws them in underwear.

## Tests

`mac_server/tests/test_stage.py` (marker `m7`) checks each verb on a live server, and that an agent sees its own body
when it looks down, never its head, and its pistol and forearms when it aims. It skips on the mock:

```sh
python3 kokopelli/ops/memguard.py run --name stage_m7 --gb 1 -- sh -c \
  "cd mac_server && SIMCV_PORT=9005 ../simworld/.venv/bin/python -I -m pytest -q -p no:cacheprovider tests -m m7"
```

Like the rest of that suite it destroys every `GEN_*` actor on the server it is pointed at.

## Also fixed with this: grey people in the object mask

`SimCVObjectMask.cpp` kept the material that paints skinned meshes (people) in the mask in a pointer it looked up once.
After a client cleared its world and ran `vset /action/clean_garbage`, that material was collected, and every later
run on the same server painted people the default grey: masks, labels and the seg control were wrong from the second
run on. It is now looked up again whenever the pointer has gone stale. This affects any long-lived server, not only
staged scenes, and is in the source only: `Packaged/` still has the bug until it is rebuilt.
