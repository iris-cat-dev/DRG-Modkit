"""Exercise both report surfaces, stale recipes and the generated/manual asset boundary."""
from core.engine import read_json
from core.mod import json_text, sha256
from tests import require


def regression(sdk, run):
    run('new-report', 'QABadReport', '--row', '计数', 'K2_DestroyActor', reject=True)
    run('new-report', 'QABadReport', '--row', '甲', 'TotalKills', '--row', '乙', 'TotalKills', reject=True)
    run('new-report', 'QAReport', '--row', '自定义显示', 'TotalMineralsMined')
    run('acceptance-plan', 'QAReport', '--scenario', 'Mission', '--metric', 'TotalMineralsMined',
        '--event', 'OnMatchEnded', '--require', 'L1', 'L2', 'L3')
    run('build', 'QAReport')
    run('acceptance-collect', 'QAReport')
    folder, = (sdk / 'Saved/Modkit/QAReport/Acceptance').iterdir()
    result = read_json(folder / 'Report.json')
    require(result['required_passed'] and not result['business_passed'] and result['levels']['L2']['synthetic'],
            '报表验收必须区分 SDK 和实机')
    run('report-check', 'QAReport')
    run('report-preview', 'QAReport', '--width', '0', '--height', '600', reject=True)
    path = sdk / 'Examples/Mods/QAReport.json'
    recipe = read_json(path)
    recipe['title'] = '变更后的标题'
    path.write_text(json_text(recipe), encoding='utf-8')
    run('report-check', 'QAReport', reject=True)
    recipe['style'] = 'native'
    path.write_text(json_text(recipe), encoding='utf-8')
    run('build', 'QAReport')
    run('verify', 'QAReport')
    panel = sdk / 'Content/QAReport/WBP_Report.uasset'
    with panel.open('ab') as stream:
        stream.write(b'editor change')
    changed = sha256(panel)
    run('generate', 'QAReport', reject=True)
    require(sha256(panel) == changed, '重建报表覆盖了手改面板')
