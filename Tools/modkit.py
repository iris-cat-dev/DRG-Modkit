"""DRG Modkit — one command surface for both humans and agents."""
import argparse
import subprocess
import sys
from pathlib import Path

from core import context

if __name__ == '__main__':
    try:
        context.select(sys.argv)
    except (ValueError, OSError) as error:
        sys.exit('错误：{}'.format(error))

from analysis.assets import analyze, catalog
from analysis.hub import check_hub
from commands import acceptance, event_index, history, hud, lab, lifecycle, locale, project, release, report, trace
from commands import art, cosmetic, expressions, legacy, presentation, retarget
from commands.discovery import lookup, skills
from commands.editor import hub_preview, inspect_asset, references, virtual
from core.engine import (LIGHT, ROOT, WORK, check_modules, commandlet, compile_editor, doctor,
                         engine_dir, exclusive, open_editor, read_json)
from core.mod import ENTRIES, GENERATORS, Mod, check_probe, check_starter, json_text, media_assets, write_recipe
from packaging.handoff import handoff, seal_editor
from packaging.pack import package, verify


class Parser(argparse.ArgumentParser):
    def add_argument(self, *names, **options):
        if names == ('id',) and context.RECORD:
            options.update(nargs='?', default=context.RECORD['id'])
        return super().add_argument(*names, **options)


def parse():
    parser = Parser(prog='modkit.cmd', description='DRG UE 4.27.2 蓝图模组工具包',
                    usage='%(prog)s [--project 工程目录] 命令 ...')
    commands = parser.add_subparsers(dest='task', required=True)
    commands.add_parser('doctor', help='检查引擎、预编译模块和 repak')
    commands.add_parser('editor', help='独占工作区并打开 UE，退出编辑器后释放').add_argument('id')
    commands.add_parser('project-upgrade', help='显式将轻量工程切换到当前 SDK 版本').add_argument('id')
    for module in (project, history, lifecycle, acceptance, lab, hud, report, event_index, locale, trace, release,
                   presentation, retarget, art, cosmetic, expressions, legacy):
        module.register(commands)
    commands.add_parser('skills', help='列出或读取 AI 技能').add_argument('name', nargs='?')
    wiki = commands.add_parser('wiki', help='联网查 DRG Wiki 的名称与机制候选，不写入工程')
    wiki.add_argument('query', help='公开游戏词，例如 喷子 或 \"Grappling Hook\"')
    wiki.add_argument('--lang', choices=('zh', 'en'), help='中文 BWIKI 或英文 wiki.gg；默认按关键词选择')
    commands.add_parser('sdk', help='按类名、函数或属性查询 SDK 头文件').add_argument('query')
    hub = commands.add_parser('hub-check', help='只读核对社区 Mod Hub 的宿主发现逻辑和蓝图接口')
    hub.add_argument('--pak', required=True, help='包含 Mod Hub 的本地独立 PAK 或整合 PAK')
    new = commands.add_parser('new', help='创建问候模组，不覆盖已有文件')
    new.add_argument('id')
    new.add_argument('--entry', choices=ENTRIES, default='InitCave')
    new.add_argument('--message', default='Rock and Stone!')
    new.add_argument('--modhub', action='store_true', help='生成可选的社区 Mod Hub 设置页')
    new.add_argument('--title', help='Mod Hub 标题，默认使用 ID')
    new.add_argument('--author', help='Mod Hub 作者，默认 Local')
    new.add_argument('--version', help='Mod Hub 版本，默认 1.0.0')
    new.add_argument('--settings', type=Path, help='--modhub 自定义设置的 JSON 数组')
    for task, help_text in [('new-watch', '新建游戏内只读数值与事件面板'),
                            ('new-peer', '新建双端复制验证探针')]:
        probe = commands.add_parser(task, help=help_text)
        probe.add_argument('id')
        probe.add_argument('--entry', choices=ENTRIES, default='InitCave')
        if task == 'new-watch':
            probe.add_argument('target', help='原生 Actor 或组件类，例如 /Script/Engine.GameStateBase')
            probe.add_argument('member', help='蓝图可读的数值属性或无参纯函数')
            probe.add_argument('--event', help='同时计数的 BlueprintAssignable 多播委托')
            probe.add_argument('--capture', action='store_true', help='逐事件记录读数与参数，需 --event')
    events = commands.add_parser('event-read', help='解码 watch 采集的 SaveGame，输出 JSON')
    events.add_argument('id')
    events.add_argument('slot', type=Path)
    events.add_argument('--out', type=Path, help='保存到新的 JSON 文件，默认打印')
    media = commands.add_parser('new-media', help='从本地 WAV 或静态 FBX/OBJ 创建导入清单')
    media.add_argument('id')
    media.add_argument('--audio', type=Path, help='16 位 PCM WAV，生成 Wave 和 Cue')
    media.add_argument('--model', type=Path, help='静态 FBX 或 OBJ，生成 StaticMesh')
    peers = commands.add_parser('peer-check', help='比对同一局探针留下的两份 SaveGame')
    peers.add_argument('id')
    peers.add_argument('host', type=Path)
    peers.add_argument('client', type=Path)
    commands.add_parser('peer-test', help='隔离 SDK 两进程回环，验证 peer 蓝图复制，不启动零售游戏').add_argument('id')
    tables = commands.add_parser('table-export', help='将一个或多个已 Cook DataTable 的可编辑单元格导出为 CSV')
    tables.add_argument('packages', nargs='+', help='/Game/包名')
    tables.add_argument('--out', type=Path, required=True)
    batch = commands.add_parser('new-table', help='从已填写 after 的 CSV 创建批量修改配方')
    batch.add_argument('id')
    batch.add_argument('csv', type=Path)
    for sub in (tables, batch):
        sub.add_argument('--pak', help='本地源 PAK，默认使用原版')
    for task, help_text in [('patch-fields', '枚举可修改的 Cook 标量、表格和资产引用'),
                            ('new-patch', '读取基线并创建带指纹的属性覆盖清单')]:
        patch = commands.add_parser(task, help=help_text)
        if task == 'new-patch':
            patch.add_argument('id')
            patch.add_argument('--set', dest='edits', action='append', default=[],
                               help='导出:属性路径=JSON值，可重复')
            patch.add_argument('--replace', dest='redirects', action='append', default=[],
                               help='导出:属性路径=/Game/新包.对象，可重复，要求资产同类')
            patch.add_argument('--target-pak', help='从另一份 PAK 校验替换目标，需要同时启用该包')
        patch.add_argument('package', help='/Game/包名，不含后缀')
        patch.add_argument('--pak', help='本地源 PAK，默认使用原版')
    for task, help_text in [('generate', '按配方生成或导入编辑器资产并重载验证，不打包'),
                            ('watch-preview', '渲染已生成的运行时读数面板'),
                            ('hub-preview', '用本机 GPU 渲染已生成的社区 Mod Hub 示例设置页'),
                            ('refs', '用 UE 查询发布资产的依赖与引用者'),
                            ('build', '按清单生成、验证、Cook 并发布'),
                            ('pack', '对已有资产验证并打包，不重新生成'),
                            ('verify', '离线核对 PAK、清单和 SHA-256')]:
        sub = commands.add_parser(task, help=help_text)
        sub.add_argument('id')
        if task in ('build', 'pack'):
            sub.add_argument('--pak', help='仅 patch：指定源 PAK，默认使用原版')
            sub.add_argument('--target-pak', help='仅对象替换：包含目标资产的独立 PAK')
    commands.add_parser('test', help='在临时独立工程运行 UE、Cook、PAK 和资产回归')
    commands.add_parser('inspect', help='深度分析本地编辑器资产').add_argument('path')
    mirrors = commands.add_parser('virtual', help='从游戏包或 JSON 创建 SDK 虚拟声明并重载验证')
    mirrors.add_argument('spec', help='JSON 文件或 /Game/包名')
    mirrors.add_argument('--pak', help='指定本地 PAK；省略时读取 DRG_STOCK_PAK 或 Steam')
    mirrors.add_argument('--verify', action='store_true', help='只核验，不创建')
    search = commands.add_parser('catalog', help='在游戏 PAK 中按包名查找资产')
    search.add_argument('query')
    search.add_argument('--pak', help='本地 PAK；省略时读取 DRG_STOCK_PAK 或 Steam')
    cooked = commands.add_parser('analyze', help='只读分析游戏 PAK 中的包或独立 uasset')
    cooked.add_argument('source', help='/Game/包名 或散文件路径')
    cooked.add_argument('--pak', help='本地 PAK；省略时读取 DRG_STOCK_PAK 或 Steam')
    cooked.add_argument('--kms', action='store_true', help='额外导出蓝图 Kismet 文本')
    compile_cmd = commands.add_parser('compile', help='修改 C++ 后重编 FSDEditor Win64 Development')
    compile_cmd.add_argument('--template', action='store_true', help='维护者确认公共源码后登记交接用 DLL 指纹')
    run = commands.add_parser('run', help='执行 UE Commandlet，后续参数原样传给 UE')
    run.add_argument('name')
    run.add_argument('flags', nargs=argparse.REMAINDER)
    commands.add_parser('handoff', help='制作包含示例的干净模板 ZIP，不含个人项目资产')
    args = parser.parse_args()
    # locale-check has two optional positionals in an author directory. A lone
    # CSV is the input, not another project ID.
    if (context.RECORD and args.task == 'locale-check' and args.csv is None
            and args.id != ROOT.name and Path(args.id).suffix.lower() == '.csv'):
        args.csv, args.id = Path(args.id), ROOT.name
    return args


def main():
    args = parse()
    task = args.task
    if context.RECORD:
        if task in ('project-new', 'legacy-import', 'handoff', 'test') or getattr(args, 'template', False):
            raise ValueError('请从公共 SDK 目录执行此命令。')
        if getattr(args, 'id', ROOT.name) != ROOT.name:
            raise ValueError('业务目录中的 ID 必须为 ' + ROOT.name)
    elif hasattr(args, 'id') and task not in ('project-new', 'legacy-import') and not (task == 'project-doctor' and args.root):
        from core.mod import manifest_path
        local = manifest_path(args.id)
        target = context.PROJECTS / args.id
        if (target / 'Project.json').is_file() and (not local.exists() or task in (
                'project-migrate', 'project-upgrade', 'project-doctor')):
            # Resolve once in a fresh interpreter: all path constants, including those
            # bound by optional commands, then refer to the same author tree.
            cmd = [sys.executable, '-B', '-X', 'utf8', str(Path(__file__).resolve()),
                   '--project', str(target), *sys.argv[1:]]
            sys.exit(subprocess.call(cmd))
        if task == 'editor' and not local.is_file():
            raise ValueError('找不到工程或配方：' + args.id)
    if task == 'project-upgrade':
        return context.upgrade()
    if hasattr(args, 'handler'):
        return args.handler(args)
    if task == 'doctor':
        return doctor()
    if task == 'skills':
        return skills(args.name)
    if task == 'wiki':
        from commands.wiki import search
        return search(args.query, args.lang)
    if task == 'sdk':
        return lookup(args.query)
    if task == 'hub-check':
        return check_hub(args.pak)
    if task == 'new':
        recipe = {'generator': 'starter', 'entry': args.entry, 'message': args.message}
        if args.modhub:
            recipe['hub'] = {'title': args.id if args.title is None else args.title,
                             'author': 'Local' if args.author is None else args.author,
                             'version': '1.0.0' if args.version is None else args.version}
            if args.settings is not None:
                recipe['hub']['settings'] = read_json(args.settings)
        elif any(value is not None for value in (args.title, args.author, args.version, args.settings)):
            raise ValueError('--title、--author、--version 和 --settings 需要搭配 --modhub。')
        check_starter(recipe)
        return write_recipe(args.id, recipe)
    if task in ('new-watch', 'new-peer'):
        recipe = {'generator': task[4:], 'entry': args.entry}
        if task == 'new-watch':
            recipe.update(target=args.target, member=args.member)
            if args.event is not None:
                recipe['event'] = args.event
            if args.capture:
                recipe['capture'] = True
        check_probe(recipe)
        return write_recipe(args.id, recipe)
    if task == 'event-read':
        from analysis.events import read_events
        events = read_events(args.slot, args.id)
        if args.out is None:
            print(json_text(events), end='')
        else:
            with args.out.open('x', encoding='utf-8') as stream:
                stream.write(json_text(events))
            print('{} 条事件 → {}'.format(len(events), args.out))
        return
    if task == 'new-media':
        recipe = {'generator': 'media'}
        for key, source in (('audio', args.audio), ('model', args.model)):
            if source is not None:
                path = source.resolve(strict=True)
                if not path.is_file():
                    raise ValueError('需要源文件：' + str(path))
                recipe[key] = (path.relative_to(ROOT) if ROOT in path.parents else path).as_posix()
        media_assets(recipe)
        return write_recipe(args.id, recipe)
    if task in ('table-export', 'new-table'):
        from packaging.tables import export_csv, plan_csv
        if task == 'table-export':
            return export_csv(args.packages, args.pak, args.out)
        return plan_csv(args.id, args.csv, args.pak)
    if task in ('patch-fields', 'new-patch'):
        from packaging.patch import plan
        if task == 'patch-fields':
            return plan(args.package, args.pak)
        return plan(args.package, args.pak, args.id, args.edits, args.redirects, args.target_pak)
    if task == 'peer-check':
        from analysis.peer import compare_peer
        print(json_text(compare_peer(args.host, args.client, args.id)))
        return
    if task == 'verify':
        return verify(Mod(args.id))
    if task == 'catalog':
        return catalog(args.query, args.pak)
    if task == 'analyze':
        return analyze(args.source, args.pak, args.kms)
    if task in ('build', 'pack'):
        mod = Mod(args.id)
        if mod.generator == 'patch':
            with exclusive():
                return package(mod, args.pak, args.target_pak)
        if args.pak or args.target_pak:
            raise ValueError('仅 patch 清单允许指定 --pak 或 --target-pak。')
    with exclusive(ue=True, compile=task == 'compile'):
        if task == 'compile':
            if not LIGHT:
                compile_editor()
                if context.RECORD and context.RECORD.pop('compileRequired', False):
                    context.save_record()
                if args.template:
                    seal_editor()
            return
        check_modules(engine_dir())
        if task == 'editor':
            return open_editor()
        if task == 'test':
            from tests.regression import regression
            return regression()
        if task == 'inspect':
            return inspect_asset(args.path)
        if task == 'virtual':
            return virtual(args.spec, args.verify, args.pak)
        if task == 'handoff':
            return handoff()
        if task == 'run':
            if args.name.lower() in {c.lower() + suffix for c, _, _ in GENERATORS.values()
                                     for suffix in ('', 'commandlet')}:
                raise ValueError('生成资产请用 modkit.cmd generate <ID>，避免绕过资产保护。')
            return commandlet(args.name, WORK / (args.name + '.log'), *args.flags)
        if task not in ('build', 'pack'):
            mod = Mod(args.id)
        if task == 'peer-test':
            from tests.peer import peer_test
            return peer_test(mod)
        if task == 'watch-preview':
            if mod.generator != 'watch':
                raise ValueError('watch-preview 需要 watch 清单。')
            mod.check_sources()
            commandlet('DRGWatch', mod.work / 'Preview.log', '-ModId=' + mod.name, '-Entry=' + mod.data['entry'],
                       '-Verify', '-Preview', '-AllowCommandletRendering', marker='DRG_WATCH_OK')
            print('UE 观测面板预览：', mod.work / 'WatchPreview.png')
            return
        if task == 'hub-preview':
            return hub_preview(mod)
        if task == 'refs':
            return references(mod)
        if task == 'generate':
            return mod.generate()
        if mod.generator in GENERATORS:
            if task == 'build':
                mod.generate()
            else:
                mod.check_sources()
                mod.run_generator(True)
        package(mod)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print('错误：{}'.format(error), file=sys.stderr)
        sys.exit(1)
