"""The fake UnrealCV server (tests/loop/fake_unrealcv.py) with what the scene server adds: bodies and the stage verbs
(mac_server/docs/STAGE.md). It keeps who holds what, who aims at whom, who is down, and answers in the real server's
reply shape, so the scene player can be tested with no Unreal running.

Python 3.10: it is loaded by the SimWorld test run.
"""
import json
import math

from tests.loop.fake_unrealcv import OK, Actor, FakeUnrealCV

FLASH_TICKS = 3
HEAD_CM = 60.0


class FakeStageServer(FakeUnrealCV):
    def reset_world(self) -> None:
        super().reset_world()
        self.stage = {}       # actor name -> its stage state
        self.bodies = {}      # actor name -> body id
        self.waypoints = {}   # actor name -> (x, y) it is walking to

    def routes(self):
        return [(r"vget /bodies", lambda: json.dumps({"actors": dict(self.bodies)})), *super().routes()]

    def _destroy(self, name):
        self.actors.pop(f"{name}_Held", None)
        for kept in (self.stage, self.bodies, self.waypoints):
            kept.pop(name, None)
        return super()._destroy(name)

    # --- bodies
    def _bp_SetBody(self, a, body):
        self.bodies[a.name] = body
        return json.dumps({"ok": True, "body": body, "tier": "near", "requested": body})

    def _bp_GetBody(self, a):
        body = self.bodies.get(a.name, "ana")
        return json.dumps({"body": body, "tier": "near", "requested": body})

    # --- walking to a point, the way a resident follows its waypoints
    def _bp_SetWaypoints(self, a, point):
        x, y = (float(v) for v in point.split(","))
        self.waypoints[a.name] = (x, y)
        return OK

    def _bp_MovementSimulation(self, a):
        return OK

    def _bp_SetSpeaking(self, a, seconds):
        return OK

    def _advance(self, dt: float) -> None:
        super()._advance(dt)
        for name, (x, y) in list(self.waypoints.items()):
            actor = self.actors.get(name)
            if actor is None or self._state(actor)["fallen"]:
                continue
            dx, dy = x - actor.location[0], y - actor.location[1]
            left, step = math.hypot(dx, dy), actor.max_speed * dt
            if left <= step:
                actor.location[0], actor.location[1] = x, y
                del self.waypoints[name]
            else:
                actor.location[0] += dx / left * step
                actor.location[1] += dy / left * step
                actor.rotation[1] = math.degrees(math.atan2(dy, dx))
        for name, state in self.stage.items():
            state["flash_ticks"] = max(0, state["flash_ticks"] - 1)
            for key, flag in (("aim_alpha", "aiming"), ("hands_alpha", "hands_up"), ("fall_alpha", "fallen")):
                state[key] = 1.0 if state[flag] else 0.0
            item = self.actors.get(f"{name}_Held")
            if item and name in self.actors:
                item.location = list(self.actors[name].location)

    # --- the stage verbs
    def _state(self, a) -> dict:
        return self.stage.setdefault(a.name, {"held": "none", "uses": 0, "flash_ticks": 0, "aiming": False, "target": "",
                                              "aim_alpha": 0.0, "both_hands": False, "hands_up": False, "hands_alpha": 0.0, "fallen": False,
                                              "fall_alpha": 0.0, "fall_yaw": 180.0})

    def _reply(self, a, ok=True) -> str:
        state = self._state(a)
        held = state["held"] != "none"
        head = [a.location[0], a.location[1], a.location[2] + (5.0 if state["fallen"] else HEAD_CM)]
        reply = {"ok": ok, **{key: value for key, value in state.items() if key != "flash_ticks"},
                 "item": f"{a.name}_Held" if held else "", "flashing": state["flash_ticks"] > 0,
                 "hand": [a.location[0], a.location[1], a.location[2]], "head": head}
        if held:
            reply.update(item_location=reply["hand"], item_forward=[1.0, 0.0, 0.0], muzzle=reply["hand"])
        return json.dumps(reply)

    def _bp_Hold(self, a, kind):
        kind = kind.lower()
        if kind not in ("pistol", "phone", "none"):
            return f"error unknown item '{kind}' (pistol, phone or none)"
        state = self._state(a)
        state["held"], state["uses"] = kind, 0
        self.actors.pop(f"{a.name}_Held", None)
        if kind != "none":
            item = Actor(f"{a.name}_Held", "held_item")
            item.location = list(a.location)
            self.actors[item.name] = item
        return self._reply(a)

    def _bp_AimAt(self, a, target):
        state = self._state(a)
        if target.lower() == "none":
            state["aiming"], state["target"] = False, ""
            return self._reply(a)
        if target not in self.actors:
            return f"error Can not aim at '{target}'"
        state["aiming"], state["target"] = True, target
        return self._reply(a)

    def _bp_BothHands(self, a, value):
        self._state(a)["both_hands"] = value.lower() in ("1", "true")
        return self._reply(a)

    def _bp_UseHeld(self, a):
        state = self._state(a)
        if state["held"] == "none":
            return self._reply(a, ok=False)
        state["uses"] += 1
        state["flash_ticks"] = FLASH_TICKS
        return self._reply(a)

    def _bp_HandsUp(self, a, value):
        self._state(a)["hands_up"] = value.lower() in ("1", "true")
        return self._reply(a)

    def _bp_Fall(self, a, yaw):
        state = self._state(a)
        state["fallen"], state["fall_yaw"] = True, float(yaw)
        a.walking = False
        return self._reply(a)

    def _bp_GetUp(self, a):
        self._state(a)["fallen"] = False
        return self._reply(a)

    def _bp_GetStage(self, a):
        return self._reply(a)
