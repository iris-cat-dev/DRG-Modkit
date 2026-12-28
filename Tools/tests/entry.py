"""Build the cave starter, then switch scenes without overwriting local edits."""
from core.engine import read_json
from core.mod import json_text, sha256
from tests import require


def build_entry(sdk, run):
    run('new', '../Outside', reject=True)
    run('new', 'QAEntry', '--message', '洞穴 验收 01')
    run('build', 'QAEntry')
    run('verify', 'QAEntry')
    pak = sdk / 'dist/QAEntry.pak'
    original = sha256(pak)
    run('new', 'QAEntry', reject=True)
    return pak, original


def switch_entry(sdk, run, pak, original):
    recipe = sdk / 'Examples/Mods/QAEntry.json'
    cfg = read_json(recipe)
    cfg.update(entry='InitSpacerig', message='Station 02')
    recipe.write_text(json_text(cfg), encoding='utf-8')
    run('verify', 'QAEntry', reject=True)
    run('generate', 'QAEntry')
    content = sdk / 'Content/QAEntry'
    require(not (content / 'InitCave.uasset').exists(), '切换场景后旧入口仍在')
    source = content / 'WBP_Greeting.uasset'
    clean = source.read_bytes()
    source.write_bytes(clean + b'changed')
    run('build', 'QAEntry', reject=True)
    require(source.read_bytes() == clean + b'changed' and sha256(pak) == original, '误覆盖手改资产或旧发布包')
    source.write_bytes(clean)
