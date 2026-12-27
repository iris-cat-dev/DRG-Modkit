"""Generate local read-only HUDs. Runtime logic lives in the two generated blueprints."""
import re

from core.engine import check_modules, commandlet, engine_dir, exclusive


DECLARATIONS = ['UI/MainOnscreenHUD/HUD_Main', 'UI/HUDVisibility/HG_Objectives']
STYLES = ('native', 'overlay')
ANCHORS = ('left', 'right')
DEFAULT_ROWS = [('Health', '/Script/FSD.HealthComponentBase', 'GetHealth'),
                ('Server time (s)', '/Script/Engine.GameStateBase', 'GetServerWorldTimeSeconds')]


def _caption(text):
    return isinstance(text, str) and text.strip() and text.isprintable() and len(text) <= 64


def layout(data):
    from core.mod import check_entry
    check_entry(data)
    if data.get('style') not in STYLES or data.get('anchor') not in ANCHORS:
        raise ValueError('HUD style 为 native 或 overlay；anchor 为 left 或 right。')
    if not _caption(data.get('title')):
        raise ValueError('HUD title 必须为 1–64 字符非空单行文本。')
    for key, low, high in [('scale', 0.5, 2), ('avoid', 0.18, 0.55)]:
        number = data.get(key)
        if type(number) not in (float, int) or not low <= number <= high:
            raise ValueError('HUD {} 需要 {} 到 {} 之间的数字。'.format(key, low, high))
    rows = data.get('rows')
    if not isinstance(rows, list) or not 1 <= len(rows) <= 8:
        raise ValueError('HUD rows 需要 1–8 行。')
    member = r'[A-Za-z_][A-Za-z_0-9]{0,127}'
    for index, row in enumerate(rows, 1):
        if (not isinstance(row, dict) or row.keys() != {'label', 'target', 'member'}
                or not _caption(row['label']) or not isinstance(row['target'], str)
                or not re.fullmatch(r'/Script/(?:Engine|FSD|FSDEngine)\.' + member, row['target'])
                or not isinstance(row['member'], str) or not re.fullmatch(member, row['member'])):
            raise ValueError('HUD 第 {} 行需要单行 label、原生类 target 和只读 member。'.format(index))
    keys = {'generator', 'entry', 'style', 'anchor', 'avoid', 'scale', 'title', 'rows'}
    declarations = list(DECLARATIONS) if data['style'] == 'native' else []
    return keys, [data['entry'], 'WBP_HudPanel'], declarations, {data['entry']: ['WBP_HudPanel']}


def _create(args):
    from core.mod import write_recipe
    rows = [dict(label=label, target=target, member=member) for label, target, member in args.row or DEFAULT_ROWS]
    data = dict(generator='hud', entry=args.entry, style=args.style, anchor=args.anchor, avoid=args.avoid,
                scale=args.scale, title=args.title, rows=rows)
    layout(data)
    write_recipe(args.id, data)


def _verify(args):
    from core.mod import Mod
    mod = Mod(args.id)
    if mod.generator != 'hud':
        raise ValueError('需要 new-hud 创建的 hud 清单。')
    flags = ['-nullrhi']
    if args.preview:
        if not (640 <= args.width <= 4096 and 360 <= args.height <= 2160):
            raise ValueError('预览宽度 640–4096，高度 360–2160。')
        flags = ['-AllowCommandletRendering', '-Preview', '-HudWidth=' + str(args.width),
                 '-HudHeight=' + str(args.height)]
    with exclusive(ue=True):
        check_modules(engine_dir())
        mod.check_sources()
        output = mod.work / 'HudPreview.png'
        if args.preview and output.exists():
            output.unlink()
        log = mod.work / ('HudPreview.log' if args.preview else 'HudCheck.log')
        commandlet('DRGHud', log, '-ModId=' + mod.name, '-Entry=' + mod.data['entry'], '-Verify',
                   *flags, marker='DRG_HUD_OK')
        if args.preview:
            if not output.is_file() or not output.stat().st_size:
                raise RuntimeError('预览没有生成 PNG：' + str(log))
            print('UMG 预览（SDK 模拟值）：', output)
    print('HUD 重载和 SDK 场景通过；未运行零售游戏。')


def register(commands):
    from core.mod import ENTRIES
    new = commands.add_parser('new-hud', help='创建原生容器或独立覆盖层 HUD 蓝图配方')
    new.add_argument('id')
    new.add_argument('--style', choices=STYLES, default='native')
    new.add_argument('--entry', choices=ENTRIES, default='InitCave')
    new.add_argument('--title', default='FIELD READINGS')
    new.add_argument('--anchor', choices=ANCHORS, default='right')
    new.add_argument('--scale', type=float, default=1.0, help='UMG 样式缩放 0.5–2')
    new.add_argument('--avoid', type=float, default=0.32, help='避让顶部的高度比例 0.18–0.55')
    new.add_argument('--row', nargs=3, action='append', metavar=('LABEL', 'CLASS', 'MEMBER'),
                     help='可重复；标签、完整原生类路径、只读数值字段或纯取值函数')
    new.set_defaults(handler=_create)
    for name, help_text in [('hud-check', '重载并执行 HUD 蓝图检查'), ('hud-preview', '渲染 HUD 蓝图为 PNG')]:
        parser = commands.add_parser(name, help=help_text)
        parser.add_argument('id')
        parser.set_defaults(handler=_verify, preview=name == 'hud-preview')
        if name == 'hud-preview':
            parser.add_argument('--width', type=int, default=1920)
            parser.add_argument('--height', type=int, default=1080)
