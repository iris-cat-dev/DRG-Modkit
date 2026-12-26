"""Editor-facing operations run under the CLI's exclusive project lock."""
import os
from pathlib import Path

from analysis.assets import declaration_from_pak, package_file
from core.engine import TOOLS, WORK, commandlet, read_json
from core.mod import json_text


def inspect_asset(path):
    package_file(path)
    out = WORK / 'Inspect' / (path[1:] + '.json')
    out.parent.mkdir(parents=True, exist_ok=True)
    commandlet('DRGInspect', out.with_suffix('.log'), '-nullrhi', '-Asset=' + path,
               '-Output=' + out.as_posix(), marker='DRG_INSPECT_OK')
    data = read_json(out)
    if data['path'] != path:
        raise ValueError('报告包路径与请求不一致。')
    print(data['class'], out)


def virtual(spec, verify_only, pak):
    if spec.startswith('/Game/'):
        spec = declaration_from_pak(spec, pak)
    elif pak:
        raise ValueError('--pak 只适用于 /Game/ 包名。')
    else:
        spec = Path(spec).resolve(strict=True)
    args = ['-nullrhi', '-Spec=' + spec.as_posix()]
    if not verify_only:
        commandlet('DRGVirtual', WORK / 'Virtual.log', *args, marker='DRG_VIRTUAL_OK')
    commandlet('DRGVirtual', WORK / 'VirtualVerify.log', *args, '-Verify', marker='DRG_VIRTUAL_VERIFY_OK')
    print('虚拟资产已在独立进程核验。仅作声明，不可发布：', spec)


def references(mod):
    mod.check_sources()
    mod.work.mkdir(exist_ok=True, parents=True)
    request = mod.work / 'Packages.json'
    request.write_text(json_text(['/Game/' + p for p in mod.release]), encoding='utf-8')
    os.environ['DRG_REFS_REQUEST'] = str(request)
    # UE 4.27 tokenizes -script twice and treats a path with spaces as inline Python.
    os.environ['DRG_REFS_SCRIPT'] = str(TOOLS / 'analysis/ue_refs.py')
    commandlet('PythonScript', mod.work / 'References.log', '-nullrhi',
               "-script=import os,runpy;runpy.run_path(os.environ['DRG_REFS_SCRIPT'])", marker='DRG_REFS_OK')
    report = mod.work / 'References.json'
    deps = {p[6:] for item in read_json(report).values() for p in item['dependencies'] if p.startswith('/Game/')}
    print(report)
    for path in sorted(deps - set(mod.release + mod.declarations)):
        print('待确认是自制资产还是原版引用：/Game/' + path)


def hub_preview(mod):
    if not mod.hub:
        raise ValueError('仅适用于带 hub 的 starter，先运行 modkit.cmd build HubMiner。')
    mod.check_sources()
    commandlet('DRGStarter', mod.work / 'Preview.log', '-ModId=' + mod.name, '-Entry=' + mod.data['entry'],
               '-Verify', '-ModHub', '-HubPreview', '-AllowCommandletRendering', marker='DRG_HUB_OK')
    print('UE 设置页预览（不含宿主）：', mod.work / 'HubPreview.png')
