"""M7: staged scenes (docs/STAGE.md). What a scripted person can do beyond walking and talking:

    vbp <person> Hold pistol|phone|none      the item is its own actor, <person>_Held, in the right hand
    vbp <person> AimAt <actor>|none          hand raised under the eye's line to the actor, body turned to face it
    vbp <person> BothHands 0|1               whether the left hand joins the right when aiming (default 0)
    vbp <person> UseHeld                     one shot (flash, recoil) or the phone's camera light
    vbp <person> HandsUp 0|1
    vbp <person> Fall <yaw>, GetUp
    vbp <person> GetStage                    the state all of the above reply with

and what an agent sees of itself: its eye camera draws its own body from the neck down, and what it holds.

Needs a UE server built after 2026-11-12 (the scene server, tools/stage/serve.sh, port 9005). Against the mock or an
older server every test here skips.

    SIMCV_PORT=9005 ~/Desktop/kokopelli/simworld/.venv/bin/python -I -m pytest mac_server/tests -m m7
"""
import json
import math
import time

import pytest

from conftest import req, wait_until

PEDESTRIAN = '/Game/TrafficSystem/Pedestrian/Base_Pedestrian.Base_Pedestrian_C'
SHOOTER, TARGET = 'GEN_BP_Pedestrian_Stage0', 'GEN_BP_Pedestrian_Stage1'
STATE = {'ok', 'held', 'item', 'uses', 'flashing', 'aiming', 'target', 'aim_alpha', 'both_hands', 'hands_up', 'hands_alpha', 'fallen',
         'fall_alpha', 'fall_yaw', 'hand', 'head'}
# Far from the city and the square, so nothing is in the way and no scene's cast is nearby.
X, Y = -30000, -30000


def spawn(ucv, name, x, y, yaw=0, path=PEDESTRIAN):
    assert req(ucv, f'vset /objects/spawn_bp_asset {path} {name}') == name
    req(ucv, f'vset /object/{name}/location {x} {y} 110')
    req(ucv, f'vset /object/{name}/rotation 0 {yaw} 0')
    return name


def stage(ucv, command):
    reply = req(ucv, command)
    assert isinstance(reply, str) and not reply.startswith('error'), f'{command} -> {reply!r}'
    return json.loads(reply)


@pytest.fixture
def pair(world):
    """A person and, three metres ahead of them and off to the side, someone to aim at. Skips without the stage verbs."""
    ucv, _ = world
    spawn(ucv, SHOOTER, X, Y, yaw=0)
    spawn(ucv, TARGET, X + 200, Y + 220, yaw=180)
    reply = req(ucv, f'vbp {SHOOTER} GetStage')
    if not isinstance(reply, str) or reply.startswith('error'):
        pytest.skip(f'this server has no stage verbs ({str(reply)[:80]!r}); use the scene server on 9005')
    time.sleep(0.5)   # let both land
    return ucv


def settled(ucv, name, key, value, timeout=4.0):
    return wait_until(lambda: abs(stage(ucv, f'vbp {name} GetStage')[key] - value) < 0.02, timeout=timeout)


@pytest.mark.m7
def test_get_stage_reply(pair):
    """STAGE: GetStage is the whole state; an empty-handed person standing still."""
    state = stage(pair, f'vbp {SHOOTER} GetStage')
    assert set(state) >= STATE
    assert (state['ok'], state['held'], state['item'], state['uses']) == (True, 'none', '', 0)
    assert not (state['aiming'] or state['hands_up'] or state['fallen'] or state['flashing'])
    assert len(state['hand']) == 3 and len(state['head']) == 3 and state['head'][2] > state['hand'][2]


@pytest.mark.m7
def test_hold_makes_an_actor_in_the_hand(pair):
    """STAGE: the held item is its own actor, <person>_Held, within a hand's length of the hand; none removes it."""
    state = stage(pair, f'vbp {SHOOTER} Hold pistol')
    assert state['ok'] and state['held'] == 'pistol' and state['item'] == f'{SHOOTER}_Held'
    assert f'{SHOOTER}_Held' in pair.get_objects()
    time.sleep(0.3)
    state = stage(pair, f'vbp {SHOOTER} GetStage')
    assert math.dist(state['item_location'], state['hand']) < 15, 'the item sits in the palm'
    swapped = stage(pair, f'vbp {SHOOTER} Hold phone')
    assert swapped['held'] == 'phone' and swapped['item'] == f'{SHOOTER}_Held', 'a second Hold replaces the first item'
    gone = stage(pair, f'vbp {SHOOTER} Hold none')
    assert gone['held'] == 'none' and gone['item'] == ''
    assert wait_until(lambda: f'{SHOOTER}_Held' not in pair.get_objects(), timeout=3)


@pytest.mark.m7
def test_hold_refuses_an_unknown_item(pair):
    reply = req(pair, f'vbp {SHOOTER} Hold sword')
    assert isinstance(reply, str) and reply.startswith('error') and 'sword' in reply
    assert stage(pair, f'vbp {SHOOTER} GetStage')['held'] == 'none'


@pytest.mark.m7
def test_held_item_has_its_own_mask_colour(pair):
    """STAGE: the item is segmented apart from the person holding it, so a mask can find the pistol."""
    stage(pair, f'vbp {SHOOTER} Hold pistol')
    time.sleep(0.3)
    person, item = req(pair, f'vget /object/{SHOOTER}/color'), req(pair, f'vget /object/{SHOOTER}_Held/color')
    assert not str(item).startswith('error') and item != person


@pytest.mark.m7
def test_aim_turns_the_body_and_points_the_item(pair):
    """STAGE: AimAt raises the arm, turns the person to face the target and points the item at it."""
    stage(pair, f'vbp {SHOOTER} Hold pistol')
    state = stage(pair, f'vbp {SHOOTER} AimAt {TARGET}')
    assert state['ok'] and state['aiming'] and state['target'] == TARGET
    assert settled(pair, SHOOTER, 'aim_alpha', 1.0), 'the arm comes up within a few seconds'
    time.sleep(1.0)   # and the body finishes turning
    state = stage(pair, f'vbp {SHOOTER} GetStage')
    there = [float(v) for v in req(pair, f'vget /object/{TARGET}/location').split()]
    want = math.degrees(math.atan2(there[1] - Y, there[0] - X))
    yaw = float(req(pair, f'vget /object/{SHOOTER}/rotation').split()[1])
    assert abs((yaw - want + 180) % 360 - 180) < 6, f'facing {yaw:.1f}, target is at {want:.1f}'
    to_target = [there[0] - state['muzzle'][0], there[1] - state['muzzle'][1]]
    length = math.hypot(*to_target)
    along = (state['item_forward'][0] * to_target[0] + state['item_forward'][1] * to_target[1]) / length
    assert along > 0.95, f'the muzzle points at the target (cosine {along:.2f})'
    assert state['hand'][2] > 110 + 20, 'the hand is up near shoulder height, not at the hip'
    left_down = stage(pair, f'vbp {SHOOTER} GetStage')['left_hand'][2]
    assert not state['both_hands'] and left_down < state['hand'][2] - 30, 'one hand unless asked: the left stays down'
    assert stage(pair, f'vbp {SHOOTER} BothHands 1')['both_hands']
    assert wait_until(lambda: abs(stage(pair, f'vbp {SHOOTER} GetStage')['left_hand'][2] - state['hand'][2]) < 12, timeout=3), \
        'asked for, the left hand comes up beside the right'
    stage(pair, f'vbp {SHOOTER} BothHands 0')
    lowered = stage(pair, f'vbp {SHOOTER} AimAt none')
    assert not lowered['aiming'] and lowered['target'] == ''
    assert settled(pair, SHOOTER, 'aim_alpha', 0.0)


@pytest.mark.m7
def test_aim_refuses_a_missing_target(pair):
    reply = req(pair, f'vbp {SHOOTER} AimAt GEN_Nobody')
    assert isinstance(reply, str) and reply.startswith('error')
    assert not stage(pair, f'vbp {SHOOTER} GetStage')['aiming']


@pytest.mark.m7
def test_use_flashes_once_and_counts(pair):
    """STAGE: UseHeld counts a use and lights the flash for a moment; an empty hand answers ok false and counts nothing."""
    empty = stage(pair, f'vbp {SHOOTER} UseHeld')
    assert empty['ok'] is False and empty['uses'] == 0
    stage(pair, f'vbp {SHOOTER} Hold pistol')
    fired = stage(pair, f'vbp {SHOOTER} UseHeld')
    assert fired['ok'] and fired['uses'] == 1 and fired['flashing']
    assert wait_until(lambda: not stage(pair, f'vbp {SHOOTER} GetStage')['flashing'], timeout=2), 'the flash is short'
    assert stage(pair, f'vbp {SHOOTER} UseHeld')['uses'] == 2


@pytest.mark.m7
def test_hands_up_and_down(pair):
    state = stage(pair, f'vbp {TARGET} HandsUp 1')
    assert state['ok'] and state['hands_up']
    assert settled(pair, TARGET, 'hands_alpha', 1.0)
    up = stage(pair, f'vbp {TARGET} GetStage')
    assert up['hand'][2] > up['head'][2] - 25, 'the hand is up beside the head'
    stage(pair, f'vbp {TARGET} HandsUp 0')
    assert settled(pair, TARGET, 'hands_alpha', 0.0)
    assert stage(pair, f'vbp {TARGET} GetStage')['hand'][2] < up['hand'][2] - 30


@pytest.mark.m7
def test_fall_stays_down_and_get_up_stands(pair):
    """STAGE: Fall puts the person on the ground where they stood and keeps them there; GetUp stands them up."""
    standing = stage(pair, f'vbp {TARGET} GetStage')
    before = [float(v) for v in req(pair, f'vget /object/{TARGET}/location').split()]
    state = stage(pair, f'vbp {TARGET} Fall 180')
    assert state['ok'] and state['fallen'] and state['fall_yaw'] == 180
    assert settled(pair, TARGET, 'fall_alpha', 1.0, timeout=5)
    down = stage(pair, f'vbp {TARGET} GetStage')
    assert down['head'][2] < standing['head'][2] - 100, 'the head is near the ground'
    time.sleep(1.0)
    assert stage(pair, f'vbp {TARGET} GetStage')['fallen'], 'nobody gets up on their own'
    after = [float(v) for v in req(pair, f'vget /object/{TARGET}/location').split()]
    assert math.dist(before[:2], after[:2]) < 5, 'the actor itself stays where it stood'
    stage(pair, f'vbp {TARGET} GetUp')
    assert settled(pair, TARGET, 'fall_alpha', 0.0, timeout=5)
    assert stage(pair, f'vbp {TARGET} GetStage')['head'][2] > standing['head'][2] - 10


@pytest.mark.m7
def test_destroying_the_person_removes_the_item(pair):
    stage(pair, f'vbp {SHOOTER} Hold phone')
    req(pair, f'vset /object/{SHOOTER}/destroy')
    assert wait_until(lambda: f'{SHOOTER}_Held' not in pair.get_objects(), timeout=3)


# --------------------------------------------------------------------------- the agent's own body in its own eyes
AGENT = '/Game/TrafficSystem/Pedestrian/Base_User_Agent.Base_User_Agent_C'
EYES = 'GEN_BP_Humanoid_0'     # Bodies.json gives this name the body mara: a head mesh and a body mesh
OWN, ITEM = (255, 0, 255), (0, 255, 255)


@pytest.fixture
def agent(world):
    """An agent with its eye camera (camera 1) and, four metres ahead, someone to raise a pistol at."""
    ucv, _ = world
    spawn(ucv, EYES, X, Y + 3000, yaw=0, path=AGENT)
    spawn(ucv, TARGET, X + 400, Y + 3000, yaw=180)
    reply = req(ucv, f'vbp {EYES} GetStage')
    if not isinstance(reply, str) or reply.startswith('error'):
        pytest.skip(f'this server has no stage verbs ({str(reply)[:80]!r}); use the scene server on 9005')
    ucv.set_color(EYES, OWN)
    ucv.set_camera_resolution(1, (320, 240))
    time.sleep(1.5)   # land, and the body loads
    return ucv


def share(ucv, colour):
    """How much of the eye camera's mask is this colour, and where (mean row and column, 0..1 from the top left)."""
    mask = ucv.get_image(1, 'object_mask')[:, :, ::-1]   # the client returns BGR
    hit = (mask == colour).all(-1)
    rows, cols = hit.nonzero()
    where = (rows.mean() / hit.shape[0], cols.mean() / hit.shape[1]) if hit.any() else (None, None)
    return hit.mean(), where


@pytest.mark.m7
def test_the_agent_sees_its_body_when_it_looks_down_and_never_its_head(agent):
    """STAGE: the eye camera draws its own actor from the neck down. Level, none of it is in view (a head or hair in
    the mask would fill it); looking down, its chest, arms and legs are."""
    req(agent, 'vset /camera/1/rotation 0 0 0')
    time.sleep(0.5)
    level, _ = share(agent, OWN)
    assert level < 0.002, f'{level:.1%} of the level view is the agent itself'
    req(agent, 'vset /camera/1/rotation -82 0 0')
    time.sleep(0.5)
    down, (row, _) = share(agent, OWN)
    assert down > 0.05, f'only {down:.1%} of the view down is the agent itself'
    assert row > 0.5, 'and it is below the middle of the picture: the body is under the eyes, not in front of them'


@pytest.mark.m7
def test_the_agent_holds_its_pistol_out_in_its_own_view(agent):
    """STAGE: an agent holds and aims like anyone else, and sees it: the pistol is in the lower middle of its own
    level view, with its own forearms under it."""
    held = stage(agent, f'vbp {EYES} Hold pistol')
    assert held['held'] == 'pistol' and held['item'] == f'{EYES}_Held'
    agent.set_color(f'{EYES}_Held', ITEM)
    req(agent, 'vset /camera/1/rotation 0 0 0')
    time.sleep(0.5)
    at_side, _ = share(agent, ITEM)
    assert at_side == 0, 'hanging at its side, the pistol is out of a level view'
    assert stage(agent, f'vbp {EYES} BothHands 1')['both_hands']
    stage(agent, f'vbp {EYES} AimAt {TARGET}')
    assert settled(agent, EYES, 'aim_alpha', 1.0), 'the hands come up within a few seconds'
    time.sleep(0.5)
    seen, (row, col) = share(agent, ITEM)
    assert seen > 0.002, f'the raised pistol is {seen:.2%} of the view'
    assert 0.5 < row < 0.95 and 0.3 < col < 0.7, f'it is at row {row:.2f}, column {col:.2f} of the picture'
    arms, (arm_row, _) = share(agent, OWN)
    assert arms > 0.01 and arm_row > row, 'its own forearms are in view, under the pistol'
    state = stage(agent, f'vbp {EYES} GetStage')
    there = [float(v) for v in req(agent, f'vget /object/{TARGET}/location').split()]
    to_target = [there[0] - state['muzzle'][0], there[1] - state['muzzle'][1]]
    along = (state['item_forward'][0] * to_target[0] + state['item_forward'][1] * to_target[1]) / math.hypot(*to_target)
    assert along > 0.97, f'and it points at the target (cosine {along:.2f})'
