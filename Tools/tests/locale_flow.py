"""Real CLI, generated Polyglot CDOs and live widget FText across culture changes."""
import csv

from core.engine import read_json
from core.mod import sha256
from tests import require


def regression(sdk, run):
    name = 'QALocale'
    recipe = sdk / 'Examples/Mods/QALocale.json'
    table = sdk / 'locale.csv'
    export = sdk / 'translated.csv'
    columns = ['Key', 'en', 'zh-CN', 'ja']
    ready = ['Panel.Ready', ' Ready, "miner"\r\nnow! ', ' 就绪，"矿工"\r\n出发！ ', '']
    count = ['Panel.Lines[1].Count', '{Count} / {Max} / {Count}', '{Max} 中的 {Count}（{Count}）', '{Count}/{Max}/{Count}']

    def write(rows):
        with table.open('w', encoding='utf-8-sig', newline='') as stream:
            csv.writer(stream).writerows(rows)

    for bad in [[columns, ready, ready], [columns + ['ja'], ready + ['値']], [columns, ready[:-1]],
                [columns, [ready[0], '', *ready[2:]]], [columns, [*count[:3], '{Count}/{Max}']],
                [columns, [*count[:3], '{Max}/{Count}/{COUNT}']], [columns, [*ready[:3], 'abc{']]]:
        write(bad)
        run('locale-import', name, str(table), reject=True)
    require(not recipe.exists(), '拒绝的首表不应创建 locale 清单')
    write([columns, ready, count])
    run('locale-check', name, str(table))
    run('locale-import', name, str(table), '--namespace', 'QA.Locale', '--preview-key', ready[0])
    initial = sha256(recipe)
    run('locale-check', name, '--strict', reject=True)
    run('locale-check', name)
    run('locale-export', name, '--out', str(export))
    run('locale-export', name, '--out', str(export), reject=True)
    with export.open(encoding='utf-8-sig', newline='') as stream:
        header, first, second = csv.reader(stream)
    require(header[2:] == columns and first[2:] == ready and second[2:] == count and
            first[:2] == second[:2] == ['QA.Locale', initial], '导出改变空白、换行、引号、键或缺译状态')
    run('locale-import', name, str(export))
    run('locale-import', name, str(table), reject=True)
    for bad in [[header, first], [header[:-1], first[:-1], second[:-1]],
                [header, ['QA.Other', *first[1:]], second], [header, [*first[:3], 'Changed', *first[4:]], second],
                [header, first, [*second[:-1], '']]]:
        write(bad)
        run('locale-import', name, str(table), reject=True)
    require(sha256(recipe) == initial, '拒绝破坏性导入或无改动往返时不应重写清单')
    run('build', name)
    run('verify', name)
    check = (sdk / 'Saved/Modkit/QALocale/Verify.log').read_text(encoding='utf-8-sig', errors='replace')
    for code in columns[1:]:
        require(check.count('DRG_LOCALE_CULTURE ' + code + ' ') >= 2, '未在两个入口验证切换语言：' + code)
    first[-1] = '準備完了'
    write([header, second, first])
    run('locale-import', name, str(table), '--strict')
    run('locale-check', name, '--strict')
    run('locale-import', name, str(export), reject=True)
    updated = read_json(recipe)
    require(updated['rows'] == [second[2:], first[2:]] and updated['preview_key'] == ready[0], '重排后键与译文错位')
    run('pack', name, reject=True)
    write([columns, count])
    run('locale-import', 'QARegister', str(table))
    run('generate', 'QARegister')
    require(not (sdk / 'Content/QARegister/WBP_Locale.uasset').exists(), '纯注册模式不应生成控件')
