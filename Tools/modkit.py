"""DRG Modkit — one command surface for both humans and agents."""
import argparse
import os
import re
import subprocess
import sys

from assets import analyze, catalog, inspect_asset, virtual
from engine import ROOT, WORK, check_modules, commandlet, compile_editor, doctor, engine_dir, exclusive, read_json
from handoff import handoff
from mod import ENTRIES, Mod, create, json_text
from pack import package, verify


def skills(name):
    found = False
    paths = (ROOT / '.agents/skills').glob('drg-*/SKILL.md')
    for path in sorted(paths, key=lambda p: (p.parent.name != 'drg-requirements', p.parent.name)):
        if name and path.parent.name != name:
            continue
        text = path.read_text(encoding='utf-8-sig')
        header = re.match(r'---\nname: ([a-z0-9-]+)\ndescription: (.+)\n---\n', text)
        if not header or path.parent.name != header.group(1):
            raise ValueError('技能元数据错误：' + str(path))
        found = True
        print(text if name else '{}  {}'.format(*header.groups()))
    if not found:
        raise ValueError('找不到技能。运行 modkit.cmd skills 查看列表。')


def lookup(query):
    # SDK headers are the authoritative local signatures, not implementations.
    term = query.casefold()
    hits = []
    for module in ('FSD', 'FSDEngine'):
        for path in (ROOT / 'Source' / module / 'Public').rglob('*.h'):
            lines = path.read_text(encoding='utf-8-sig', errors='replace').splitlines()
            for i, line in enumerate(lines):
                if term not in line.casefold() or line.startswith('#'):
                    continue
                prev = lines[i-1].strip() if i else ''
                tag = prev + ' ' if prev.startswith(('UFUNCTION(', 'UPROPERTY(', 'UCLASS(', 'USTRUCT(')) else ''
                rank = 0 if term == path.stem.casefold() else 1 if tag else 2
                hits.append((rank, path.relative_to(ROOT).as_posix(), i+1, tag + line.strip()))
    for _, path, number, line in sorted(hits)[:60]:
        print('{}:{}  {}'.format(path, number, line))
    print('匹配 {} 行（最多显示 60）。声明不代表零售行为。'.format(len(hits)))


def references(mod):
    mod.check_sources()
    mod.work.mkdir(exist_ok=True, parents=True)
    request = mod.work / 'Packages.json'
    request.write_text(json_text(['/Game/' + p for p in mod.release]), encoding='utf-8')
    os.environ['DRG_REFS_REQUEST'] = str(request)
    # UE 4.27 tokenizes -script twice and treats a path with spaces as inline Python.
    os.environ['DRG_REFS_SCRIPT'] = str(ROOT / 'Tools/ue_refs.py')
    commandlet('PythonScript', mod.work / 'References.log', '-nullrhi',
               "-script=import os,runpy;runpy.run_path(os.environ['DRG_REFS_SCRIPT'])", marker='DRG_REFS_OK')
    report = mod.work / 'References.json'
    deps = {p[6:] for item in read_json(report).values() for p in item['dependencies'] if p.startswith('/Game/')}
    print(report)
    for path in sorted(deps - set(mod.release + mod.declarations)):
        print('待确认是自制资产还是原版引用：/Game/' + path)


def parse():
    parser = argparse.ArgumentParser(prog='modkit.cmd', description='DRG UE 4.27.2 蓝图模组工具包')
    commands = parser.add_subparsers(dest='task', required=True)
    commands.add_parser('doctor', help='检查引擎、预编译模块和 repak')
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
    for task, help_text in [('generate', '生成并重载验证 starter 蓝图，不打包'),
                            ('hub-preview', '用本机 GPU 渲染已生成的社区 Mod Hub 示例设置页'),
                            ('refs', '用 UE 查询发布资产的依赖与引用者'),
                            ('build', '按清单生成、验证、Cook 并发布'),
                            ('pack', '对已有资产验证并打包，不重新生成'),
                            ('verify', '离线核对 PAK、清单和 SHA-256')]:
        commands.add_parser(task, help=help_text).add_argument('id')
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
    commands.add_parser('compile', help='修改 C++ 后重编 FSDEditor Win64 Development')
    run = commands.add_parser('run', help='执行 UE Commandlet，后续参数原样传给 UE')
    run.add_argument('name')
    run.add_argument('flags', nargs=argparse.REMAINDER)
    commands.add_parser('handoff', help='制作包含示例的干净模板 ZIP，不含个人项目资产')
    return parser.parse_args()


def main():
    args = parse()
    task = args.task
    if task == 'doctor':
        return doctor()
    if task == 'skills':
        return skills(args.name)
    if task == 'wiki':
        from wiki import search
        return search(args.query, args.lang)
    if task == 'sdk':
        return lookup(args.query)
    if task == 'hub-check':
        from hub import check_hub
        return check_hub(args.pak)
    if task == 'new':
        hub = None
        if args.modhub:
            hub = {'title': args.id if args.title is None else args.title,
                   'author': 'Local' if args.author is None else args.author,
                   'version': '1.0.0' if args.version is None else args.version}
        elif any(value is not None for value in (args.title, args.author, args.version)):
            raise ValueError('--title、--author 和 --version 需要搭配 --modhub。')
        return create(args.id, args.entry, args.message, hub)
    if task == 'verify':
        return verify(Mod(args.id))
    if task == 'catalog':
        return catalog(args.query, args.pak)
    if task == 'analyze':
        return analyze(args.source, args.pak, args.kms)
    with exclusive():
        if task == 'compile':
            return compile_editor()
        check_modules(engine_dir())
        if task == 'test':
            from regression import regression
            return regression()
        if task == 'inspect':
            return inspect_asset(args.path)
        if task == 'virtual':
            return virtual(args.spec, args.verify, args.pak)
        if task == 'handoff':
            return handoff()
        if task == 'run':
            if args.name.lower() in ('drgstarter', 'drgstartercommandlet'):
                raise ValueError('生成示例请用 modkit.cmd generate <ID>，避免绕过资产保护。')
            return commandlet(args.name, WORK / (args.name + '.log'), *args.flags)
        mod = Mod(args.id)
        if task == 'hub-preview':
            if not mod.hub:
                raise ValueError('仅适用于带 hub 的 starter，先运行 modkit.cmd build HubMiner。')
            mod.check_sources()
            commandlet('DRGStarter', mod.work / 'Preview.log', '-ModId=' + mod.name, '-Entry=' + mod.data['entry'],
                       '-Verify', '-ModHub', '-HubPreview', '-AllowCommandletRendering', marker='DRG_HUB_OK')
            print('UE 设置页预览（不含宿主）：', mod.work / 'HubPreview.png')
            return
        if task == 'refs':
            return references(mod)
        if task == 'generate':
            return mod.generate()
        if mod.starter:
            if task == 'build':
                mod.generate()
            else:
                mod.check_sources()
                mod.starter_run(True)
        package(mod)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print('错误：{}'.format(error), file=sys.stderr)
        sys.exit(1)
