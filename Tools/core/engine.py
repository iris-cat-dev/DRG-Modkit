"""UE 4.27.2 launcher. Also runs under the engine's Python 3.7."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parent
PROJECT = ROOT / 'FSD.uproject'
CONTENT = ROOT / 'Content'
WORK = ROOT / 'Saved/Modkit'
DIST = ROOT / 'dist'
REPAK = TOOLS / 'bin/repak/repak.exe'
UAS = TOOLS / 'bin/UAssetStudio/UAssetStudio.Cli.exe'


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def engine_dir():
    install = os.environ.get('DRG_UE')
    if not install and os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\EpicGames\Unreal Engine\4.27') as key:
                install = winreg.QueryValueEx(key, 'InstalledDirectory')[0]
        except OSError:
            pass
    if not install:
        install = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Epic Games/UE_4.27'
    folder = Path(install).resolve() / 'Engine'
    version = folder / 'Build/Build.version'
    if not version.is_file():
        raise ValueError('找不到 {}。请安装 UE 4.27.2 或将 DRG_UE 指向 UE_4.27（不是 Engine）。'.format(version))
    v = read_json(version)
    if (v['MajorVersion'], v['MinorVersion'], v['PatchVersion']) != (4, 27, 2):
        raise ValueError('需要 UE 4.27.2，请检查 DRG_UE：' + str(folder))
    return folder


def check_modules(engine):
    # Use the engine's module ID, not the patch's changelist (they can differ).
    win64 = Path('Binaries/Win64')
    build = read_json(engine / win64 / 'UE4Editor.modules')['BuildId']
    plugin_dirs = {p.stem: p.parent for p in (ROOT / 'Plugins').rglob('*.uplugin')}
    project = read_json(PROJECT)
    modules = {ROOT: project['Modules']}
    for item in project['Plugins']:
        name = item['Name']
        if not item['Enabled'] or name not in plugin_dirs:
            continue
        folder = plugin_dirs[name]
        modules[folder] = read_json(folder / (name + '.uplugin')).get('Modules', [])
    problems = []
    for name in ('DRGModkit', 'Streamline', 'SimpleUGC', 'PS5_Mock', 'Modio', 'MSDFSupport',
                 'FSR2', 'FSDRawInput', 'FSDAnsel', 'DiscordSDK', 'DLSS', 'CrossPlatform'):
        if name not in plugin_dirs or plugin_dirs[name] not in modules:
            problems.append('缺少或未启用项目插件 ' + name)
    for folder, declarations in modules.items():
        manifest = folder / win64 / 'UE4Editor.modules'
        rel = manifest.relative_to(ROOT)
        if not manifest.is_file():
            problems.append('缺少 ' + str(rel))
            continue
        data = read_json(manifest)
        if data['BuildId'] != build:
            problems.append('{} 与 UE BuildId {} 不匹配'.format(rel, build))
        for module in declarations:
            name = module['Name']
            dll = data['Modules'].get(name)
            if not dll or not (manifest.parent / dll).is_file():
                problems.append('缺少模块 ' + name)
    if problems:
        raise ValueError('\n'.join(problems) + '\n恢复交接包中的 Binaries 或配置 VS 后运行 modkit.cmd compile。不要手改 BuildId。')
    return build


def editor_binary():
    engine = engine_dir()
    exe = engine / 'Binaries/Win64/UE4Editor-Cmd.exe'
    if not exe.is_file():
        raise ValueError('缺少 UE 编辑器：' + str(exe))
    return exe


def doctor():
    print('工程：{}\nPython {}：{}'.format(PROJECT, sys.version.split()[0], sys.executable))
    print(subprocess.check_output([str(REPAK), '--version'], encoding='utf-8').strip(), REPAK)
    print('UE 4.27.2：', editor_binary())
    print('编辑器模块就绪，BuildId：', check_modules(engine_dir()))
    print('预编译路径不需要 Visual Studio。修改 C++ 才需要 VS 2022、MSVC 14.38.33130、Windows SDK。')


@contextmanager
def exclusive():
    WORK.mkdir(parents=True, exist_ok=True)
    lock = WORK / 'Editor.lock'
    try:
        stream = lock.open('x', encoding='utf-8')
    except FileExistsError:
        raise ValueError('工程正在使用：{}。确认没有构建和编辑器进程后才可清除 {}'.format(
            lock.read_text(encoding='utf-8'), lock))
    try:
        with stream:
            stream.write('PID={} {}'.format(os.getpid(), sys.argv[1]))
        yield
    finally:
        lock.unlink()


def compile_editor():
    ubt = engine_dir() / 'Binaries/DotNET/UnrealBuildTool.exe'
    subprocess.run([str(ubt), 'FSDEditor', 'Win64', 'Development', '-Project=' + str(PROJECT),
                    '-MaxParallelActions=4', '-NoHotReloadFromIDE', '-WaitMutex'], cwd=str(ROOT), check=True)
    check_modules(engine_dir())


def commandlet(name, log, *args, marker=None, project=PROJECT):
    if not re.fullmatch('[A-Za-z][A-Za-z0-9_]*', name):
        raise ValueError('无效的 Commandlet 名称：' + name)
    log.parent.mkdir(parents=True, exist_ok=True)
    print('{} → {}'.format(name, log), flush=True)
    plugins = 'TextureFormatOodle'
    if name.lower() == 'pythonscript':
        plugins += ',PythonScriptPlugin,EditorScriptingUtilities'
    cmd = [str(editor_binary()), str(project), '-run=' + name, '-unattended', '-nop4', '-nosplash', '-nosound',
           # Installed UE uses a single writable Boot.ddc across otherwise isolated FSD projects.
           '-DDCNoSaveBoot', '-UTF8Output', '-NoLoadStartupPackages', '-EnablePlugins=' + plugins,
           '-abslog=' + log.as_posix(), *args]
    if log.exists():
        log.unlink()
    result = subprocess.run(cmd, cwd=str(project.parent), stdout=subprocess.DEVNULL)
    if not log.is_file():
        raise RuntimeError('UE 未产生日志（退出码 {}），请先运行 modkit.cmd doctor'.format(result.returncode))
    found = not marker
    with log.open(encoding='utf-8-sig', errors='replace') as stream:
        for line in stream:
            if ': Error:' in line or 'LogBlueprint: Warning:' in line or 'failed to compile material' in line.lower():
                raise RuntimeError('{}\n日志：{}'.format(line.strip(), log))
            if marker and marker in line:
                found = True
    if result.returncode or not found:
        raise RuntimeError('{} 退出码 {}，{}查看 {}'.format(name, result.returncode,
                           '' if found else '未找到 ' + marker + '，', log))
