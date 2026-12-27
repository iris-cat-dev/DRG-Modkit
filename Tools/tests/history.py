"""Compare the real QA starter and its cooked padding override, including negative controls."""
from core.engine import read_json
from core.mod import json_text, sha256
from tests import require


def regression(sdk, run):
    old, new = 'dist/QAEntry.pak', 'dist/QAStyle.pak'
    entry, widget = '/Game/QAEntry/InitCave', '/Game/QAEntry/WBP_Greeting'
    originals = [sha256(sdk / p) for p in (old, new)]
    run('pak-diff', old, new, '--details', '--allow', widget, '--out', 'changes.json', reject=True)
    changes = read_json(sdk / 'changes.json')
    require(changes['unexpected'] == ['FSD/Content/QAEntry/InitCave.uasset', 'FSD/Content/QAEntry/InitCave.uexp'],
            '包白名单未限制到精确资产和伴随文件')
    removed = changes['packages'][entry]
    require(removed['status'] == 'removed' and widget in removed['dependencies']['removed']
            and any('Default__InitCave_C' in path for path in removed['cdo']['removed'])
            and any('ReceiveBeginPlay' in path for path in removed['functions']['removed']),
            '移除入口时漏报依赖、CDO 或蓝图函数')
    widgets = changes['packages'][widget]['widgets']['changed']
    border, = [row for path, row in widgets.items() if path.endswith('.Border_0')]
    require(border['fields']['changed']['Padding.Left']['after']['value'] == 31.5
            and 'FSD/Content/QAEntry/WBP_Greeting.uexp' in changes['entries']['changed'], '未识别同名条目中的控件变化')
    run('pak-diff', old, old, '--details', '--out', 'same.json')
    same = read_json(sdk / 'same.json')
    require(not same['packages'] and not any(same['entries'].values()), '相同包产生差异')
    run('pak-diff', old, new, '--out', 'same.json', reject=True)
    run('pak-diff', old, new, '--allow', '/Game/QAEntry/../InitCave', reject=True)
    require(read_json(sdk / 'same.json') == same, '覆盖了旧报告')

    # Simulate only the offline API export. Disk bytes are the actual cooked PAKs above.
    rows = [{'id': i, 'mod_id': 77, 'date_added': 1700000000 + i, 'version': '1.0' if i < 3 else '2.0',
             'changelog': '调整 Padding' if i == 3 else None, 'download': {'binary_url': 'must-not-copy'}}
            for i in (3, 2, 1)]
    for offset, page in [(0, rows[:2]), (2, rows[2:])]:
        (sdk / ('page%d.json' % offset)).write_text(json_text({'data': page, 'result_offset': offset,
                                                               'result_count': len(page), 'result_total': 3}), encoding='utf-8')
    history = ('mod-history', 'page0.json', '--page', 'page2.json')
    run(*history, '--version', '1.0', '--out', 'versions.json')
    require(read_json(sdk / 'versions.json')['matches'] == [1, 2], '不应把同版号的两个文件当成同一份')
    run(*history, '--search', 'padding', '--pak', '3=' + new, '--pak', '1=' + old,
        '--allow', entry, '--allow', widget, '--out', 'history.json')
    result = read_json(sdk / 'history.json')
    pair, = result['comparisons']
    require(result['matches'] == [3] and 'must-not-copy' not in json_text(result) and pair['skipped'] == [2]
            and pair['from'] == 1 and pair['to'] == 3 and pair['diff']['entries'] == changes['entries'],
            '版本定位、隐私过滤或时间序列对照错误')
    run(*history, '--page', 'page0.json', reject=True)
    run(*history, '--pak', '4=' + old, reject=True)
    run(*history, '--file-id', '4', reject=True)
    run('mod-history', '--pak', 'A=' + new, '--pak', 'B=' + old, '--out', 'offline.json')
    require(read_json(sdk / 'offline.json')['comparisons'][0]['diff']['packages'][entry]['status'] == 'added',
            '无元数据时未按显式顺序比较')
    require([sha256(sdk / p) for p in (old, new)] == originals, '对照流程改写了 PAK')
