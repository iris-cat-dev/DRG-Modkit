"""Mission report recipes: read per-player replicated counters, never modify retail UI assets."""
from core.engine import check_modules, commandlet, engine_dir, exclusive
from core.mod import ENTRIES, REPORT_ASSETS, Mod, write_recipe

CARD = 'UI/Menu_MIssionCompleteMK2/UI_MissionComplete_CharacterBox'
DEFAULTS = {
    'overlay': [('击杀', 'TotalKills'), ('开采', 'TotalMineralsMined'),
                ('救援', 'TotalRevived'), ('死亡', 'TotalDeaths')],
    'native': [('补给舱', 'TotalSupplypodsRequested'), ('黄金', 'TotalGoldMined')],
}
METRICS = tuple(member for rows in DEFAULTS.values() for _, member in rows) + ('TotalXPGained', 'TotalMOMsMined')


def _caption(value, limit):
    return isinstance(value, str) and value.strip() and value.isprintable() and len(value) <= limit


def layout(data):
    style = data.get('style')
    if style not in ('overlay', 'native') or not _caption(data.get('title'), 40):
        raise ValueError('报表 style 为 overlay 或 native，title 为 1–40 个可打印字符。')
    native = style == 'native'
    rows = data.get('rows')
    limit = 2 if native else len(METRICS)
    if not isinstance(rows, list) or not 1 <= len(rows) <= limit:
        raise ValueError('{} 报表需要 1–{} 项统计。'.format(style, limit))
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or row.keys() != {'label', 'member'} or
                not _caption(row['label'], 12 if native else 32) or row['member'] not in METRICS):
            raise ValueError('每项需短标签和原生统计字段：' + '、'.join(METRICS))
        if row['member'] in seen:
            raise ValueError('重复的报表统计字段：' + row['member'])
        seen.add(row['member'])
    imports = {entry: ['DA_ReportData', 'WBP_Report'] for entry in ENTRIES}
    imports['DA_ReportData'] = ['BP_ReportData']
    return {'generator', 'style', 'title', 'rows'}, [*ENTRIES, *REPORT_ASSETS], [CARD] if native else [], imports


def _create(args):
    data = dict(generator='report', style=args.style, title=args.title,
                rows=[dict(label=label, member=member) for label, member in args.row or DEFAULTS[args.style]])
    layout(data)
    write_recipe(args.id, data)


def _check(args):
    mod = Mod(args.id)
    if mod.generator != 'report':
        raise ValueError('需要 new-report 创建的 report 清单。')
    with exclusive(ue=True):
        check_modules(engine_dir())
        mod.check_sources()
        flags, images = ['-nullrhi'], []
        if args.preview:
            if (args.width is None) != (args.height is None):
                raise ValueError('自定义分辨率请同时指定 --width 和 --height。')
            sizes = [(1280, 720), (1920, 1080)] if args.width is None else [(args.width, args.height)]
            flags = ['-Preview', '-AllowCommandletRendering']
            for width, height in sizes:
                if not (640 <= width <= 4096 and 360 <= height <= 2160):
                    raise ValueError('预览宽度 640–4096，高度 360–2160。')
                image = mod.work / 'Report-{}x{}.png'.format(width, height)
                if image.exists():
                    image.unlink()
                images.append(image)
            if args.width is not None:
                flags.extend(['-ReportWidth=' + str(args.width), '-ReportHeight=' + str(args.height)])
        log = mod.work / ('ReportPreview.log' if args.preview else 'ReportCheck.log')
        commandlet('DRGReport', log, '-ModId=' + mod.name, '-Verify', *flags, marker='DRG_REPORT_OK')
        for image in images:
            if not image.is_file() or not image.stat().st_size:
                raise RuntimeError('未生成预览：' + str(image))
            print('结算预览（SDK 模拟值）：', image)
    print('报表重载、逐人快照与界面场景通过；未运行零售游戏。')


def register(commands):
    new = commands.add_parser('new-report', help='创建按 PlayerId 归属的任务结算报表配方')
    new.add_argument('id')
    new.add_argument('--style', choices=tuple(DEFAULTS), default='overlay')
    new.add_argument('--title', default='任务统计')
    new.add_argument('--row', nargs=2, action='append', metavar=('LABEL', 'MEMBER'),
                     help='按展示顺序重复指定：' + '、'.join(METRICS))
    new.set_defaults(handler=_create)
    for name, help_text in [('report-check', '执行报表重载、统计和界面场景'),
                            ('report-preview', '用 GPU 渲染报表；默认 720p 和 1080p')]:
        parser = commands.add_parser(name, help=help_text)
        parser.add_argument('id')
        parser.set_defaults(handler=_check, preview=name == 'report-preview')
        if name == 'report-preview':
            parser.add_argument('--width', type=int)
            parser.add_argument('--height', type=int)
