"""Optional single-player diagnostics. Never install into a user game or approve a MintCat job."""
import os
from pathlib import Path

from commands import lab_preview
from commands.lab_files import EXE, STOCK, check, digest, fingerprint, safe
from core.mod import ENTRIES, Mod

BIN = EXE.rsplit('/', 1)[0] + '/'
SETTINGS = '''[General]
EnableHotReloadSystem=0
UseCache=1
bUseUObjectArrayCache=false
DefaultExecuteInGameThreadMethod=EngineTick
[EngineVersionOverride]
MajorVersion=4
MinorVersion=27
[Debug]
ConsoleEnabled=0
GuiConsoleEnabled=0
GuiConsoleVisible=0
[Hooks]
HookEngineTick=1
'''


def destinations(name):
    return (STOCK[:-4] + '_' + name + '_P.pak', BIN + 'dwmapi.dll', BIN + 'ue4ss/UE4SS.dll',
            BIN + 'ue4ss/UE4SS-settings.ini', BIN + 'ue4ss/Mods/mods.txt', BIN + 'ue4ss/Mods/ModkitLab/Scripts/main.lua')


def audit(run):
    state = run.state
    names = destinations(state['mod'])
    expected = {name: state['owned']['Game/' + name]['sha256'] for name in names}
    check(state['role'] == 'solo' and not state.get('mint') and not state.get('requests') and
          state['receipt']['kind'] == 'diagnostic' and state['receipt']['files'] == expected and
          expected[names[0]] == state['pak_sha256'], '诊断场次包、加载器或记录不符。')
    return expected


def distribution(directory):
    root = safe(Path(os.path.abspath(directory)))
    files = (root / 'dwmapi.dll', root / 'ue4ss/UE4SS.dll')
    check(all(safe(p).is_file() and p.stat().st_size for p in files),
          '请选择包含 dwmapi.dll 与 ue4ss/UE4SS.dll 的本地 UE4SS 发行目录。')
    return files


def install(run, args):
    state = run.state
    check(os.name == 'nt' and not state.get('requests') and not state.get('mint') and
          not state.get('apply_pending') and not state['deployed'] and not state['pid'],
          'UE4SS 诊断只接受尚未部署或申请过安装的独立 Windows 场次。')
    binaries = distribution(args.ue4ss)
    mod = Mod(state['mod'])
    check(fingerprint(mod.path)['sha256'] == state['owned']['Input/' + mod.path.name]['sha256'], '登记后配方已变化。')
    maps = {'InitCave': 'LVL_Procedural', 'InitSpacerig': 'LVL_SpaceRig'}
    entries = {maps[item]: '/Game/{0}/{1}.{1}_C'.format(mod.name, item)
               for item in ENTRIES if item in maps and mod.name + '/' + item in mod.release}
    user = (run.root / 'User').as_posix()
    check(user.isascii(), 'UE4SS Lua 文件协议需要 ASCII 实验根路径。')
    script = Path(__file__).with_suffix('.lua').read_text(encoding='utf-8')
    script = script.replace('@ENTRIES@', ', '.join("{}='{}'".format(k, v) for k, v in entries.items()))
    motion = '/Game/{}/A_Motion.A_Motion'.format(mod.name) if mod.name + '/A_Motion' in mod.release else ''
    script = script.replace('@MOTION@', motion)
    preview = getattr(args, 'preview', None)
    script = script.replace('@PREVIEW@', lab_preview.settings(preview) if preview else 'nil')
    script = script.replace('@USER@', user.replace("'", "\\'"))
    names = destinations(mod.name)
    sources = (run.input, *binaries)
    check(all(not run.owned('Game/' + name).exists() for name in names), '诊断部署目标已被占用。')
    for name, source in zip(names, sources):
        run.copy(source, 'Game/' + name)
    for name, text in zip(names[3:], (SETTINGS, 'ModkitLab : 1\n', script)):
        key = 'Game/' + name
        path = run.owned(key)
        path.parent.mkdir(exist_ok=True, parents=True)
        with path.open('x', encoding='utf-8', newline='\n') as out:
            out.write(text)
        state['owned'][key] = fingerprint(path)
    deployed = {name: state['owned']['Game/' + name]['sha256'] for name in names}
    check(deployed[names[0]] == state['pak_sha256'], '诊断副本 PAK 与登记不符。')
    state.update(scene_probe=True, deployed=True, deployed_files=deployed,
                 receipt=dict(kind='diagnostic', files=deployed, entries=entries))
    if preview:
        state['receipt']['preview_sha256'] = digest(preview)
    print('仅供单机诊断：不使用 MintCat，不计作 L4–L6 正式验收。')


def environment(user):
    config = safe(user / 'Saved/Config/WindowsNoEditor')
    config.mkdir(parents=True)
    # Keep login and network services out of the probe. Some retail builds stop at the title screen.
    with (config / 'Engine.ini').open('x', encoding='ascii') as out:
        out.write('[OnlineSubsystem]\nDefaultPlatformService=Null\n[OnlineSubsystemSteam]\nbEnabled=false\n'
                  '[OnlineSubsystemSteamSockets]\nbEnabled=false\n[SystemSettings]\nt.MaxFPS=80\nr.MotionBlurQuality=0\n')
    with (config / 'GameUserSettings.ini').open('x', encoding='ascii') as out:
        out.write('[/Script/FSD.FSDGameUserSettings]\nVersion=5\nResolutionSizeX=1280\nResolutionSizeY=720\n'
                  'LastUserConfirmedResolutionSizeX=1280\nLastUserConfirmedResolutionSizeY=720\n'
                  'FullscreenMode=2\nLastConfirmedFullscreenMode=2\nPreferredFullscreenMode=2\n')
    env = os.environ.copy()
    for key in ('LOCALAPPDATA', 'APPDATA', 'USERPROFILE', 'TEMP', 'TMP'):
        path = safe(user / key)
        path.mkdir(exist_ok=True)
        env[key] = str(path)
    return env
