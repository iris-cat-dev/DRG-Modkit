"""Exercise custom starter fields through the real CLI, UMG, SaveGame and Cook."""
from core.engine import read_json
from core.mod import json_text
from tests import require


def regression(sdk, run):
    toggle = {'key': 'Enabled', 'type': 'bool', 'label': '启用提示', 'default': False}
    number = {'key': 'Offset', 'type': 'number', 'label': '偏移', 'min': -1.5, 'max': 20, 'default': 0.25}
    text = {'key': 'Notice', 'type': 'text', 'label': '提示内容', 'default': '矿工，准备好了吗？'}
    choice = {'key': 'Anchor', 'type': 'choice', 'label': '位置', 'options': ['顶部', '底部'], 'default': '底部'}
    fields = [toggle, number, text, choice]
    source = sdk / '设置 fields.json'
    recipe = sdk / 'Examples/Mods/QASettings.json'
    args = ('new', 'QASettings', '--modhub', '--settings', str(source), '--entry', 'InitSpacerig')
    for invalid in ([], [toggle, dict(toggle, key='enabled')], [dict(toggle, default=1)],
                    [dict(number, default=21)], [dict(number, min=20)], [dict(number, max=True)],
                    [dict(text, default='a\nb')], [dict(choice, default='左侧')],
                    [dict(choice, options=['底部', '底部'])], [dict(text, options=[])]):
        source.write_text(json_text(invalid), encoding='utf-8')
        run(*args, reject=True)
        require(not recipe.exists(), '非法设置不应产生清单')
    source.write_text(json_text(fields), encoding='utf-8')
    run('new', 'QASettings', '--settings', str(source), reject=True)
    run(*args)
    require(read_json(recipe)['hub']['settings'] == fields, '新清单没有保存设置定义')
    source.unlink()
    run('build', 'QASettings')
    run('verify', 'QASettings')
    log = (sdk / 'Saved/Modkit/QASettings/Verify.log').read_text(encoding='utf-8-sig', errors='replace')
    require('DRG_SETTINGS_OK 4 fields' in log and 'DRG_HUB_OK' in log, '缺少设置页执行或宿主隔离验证')
    require(not list((sdk / 'Saved/SaveGames').glob('DRGHubQA_*.sav')), '设置页验证遗留临时存档')
    run('analyze', '/Game/QASettings/InitSpacerig', '--pak', str(sdk / 'dist/QASettings.pak'))
    summary = read_json(sdk / 'Saved/Modkit/Cooked/QASettings/Game/QASettings/InitSpacerig/summary.json')
    require({p for p in summary['dependencies'] if p.startswith('/Game/')} ==
            {'/Game/QASettings/WBP_Greeting', '/Game/QASettings/SG_Preferences'}, '设置通知引入了外部硬引用')
