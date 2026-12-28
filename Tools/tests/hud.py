"""Exercise real generated HUD blueprints in the disposable SDK, not a retail install."""
from core.engine import read_json
from core.mod import json_text, sha256
from tests import require


def regression(sdk, run):
    run('new-hud', 'QABadHud', '--scale', 'nan', reject=True)
    run('new-hud', 'QABadHud', '--avoid', '0.8', reject=True)
    require(not (sdk / 'Examples/Mods/QABadHud.json').exists(), '错误的 HUD 配方不应写入清单')
    run('new-hud', 'QAHud', '--style', 'native', '--title', '矿工状态', '--scale', '1.2',
        '--row', '计时缩放', '/Script/Engine.Pawn', 'CustomTimeDilation',
        '--row', '生命值', '/Script/FSD.HealthComponentBase', 'GetHealth')
    run('build', 'QAHud')
    run('verify', 'QAHud')
    entry = sdk / 'Content/QAHud/InitCave.uasset'
    original = sha256(entry)
    recipe = sdk / 'Examples/Mods/QAHud.json'
    data = read_json(recipe)
    data['anchor'] = 'left'
    recipe.write_text(json_text(data), encoding='utf-8')
    run('hud-check', 'QAHud', reject=True)
    data['rows'][0]['member'] = 'K2_DestroyActor'
    recipe.write_text(json_text(data), encoding='utf-8')
    run('generate', 'QAHud', reject=True)
    require(sha256(entry) == original, '拒绝有副作用的 HUD 数据源后未恢复原入口')
    data['anchor'] = 'right'
    data['rows'][0]['member'] = 'CustomTimeDilation'
    recipe.write_text(json_text(data), encoding='utf-8')
    run('hud-check', 'QAHud')
    run('new-hud', 'QAHudOverlay', '--style', 'overlay', '--entry', 'InitSpacerig', '--anchor', 'left')
    run('generate', 'QAHudOverlay')
