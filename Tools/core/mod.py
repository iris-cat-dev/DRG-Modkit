"""Manifest paths use / separators, relative to Content, without .uasset."""
import hashlib
import json
import mmap
from pathlib import Path
import re
import tempfile

from core.context import RECORD, plain
from core.engine import CONTENT, DIST, LIGHT, ROOT, SDK, WORK, commandlet, read_json

EXAMPLE_MODS = 'Examples/Mods'
ENTRIES = ('InitCave', 'InitSpacerig')
HUB_ASSETS = ('SG_Preferences', 'BP_HubBridge', 'WBP_HubSettings')
HUB_DECLARATIONS = ('_ModHub/IHubMod', '_ModHub/IHubPageWidget')
HUB_ROOTS = ('modhub', '_modhub')
PROBES = {'watch': ('WBP_Watch',), 'peer': ('BP_PeerBeacon', 'SG_PeerRecord')}
REPORT_ASSETS = ('BP_ReportData', 'DA_ReportData', 'WBP_Report')
MEDIA = {'audio': ('SW_Audio', 'SC_Audio'), 'model': ('SM_Model',)}
EVENT_LOG = 'SG_WatchEvents'
GENERATORS = {'starter': ('DRGStarter', 'DRG_STARTER_OK', 'DRG_VERIFY_OK'),
              'watch': ('DRGWatch', 'DRG_WATCH_GENERATED', 'DRG_WATCH_OK'),
              'hud': ('DRGHud', 'DRG_HUD_GENERATED', 'DRG_HUD_OK'),
              'report': ('DRGReport', 'DRG_REPORT_GENERATED', 'DRG_REPORT_OK'),
              'locale': ('DRGLocale', 'DRG_LOCALE_GENERATED', 'DRG_LOCALE_OK'),
              'trace': ('DRGWatch', 'DRG_TRACE_GENERATED', 'DRG_TRACE_OK'),
              'media': ('DRGMedia', 'DRG_MEDIA_GENERATED', 'DRG_MEDIA_OK'),
              'presentation': ('DRGPresentation', 'DRG_PRESENTATION_GENERATED', 'DRG_PRESENTATION_OK'),
              'peer': ('DRGPeer', 'DRG_PEER_OK', 'DRG_PEER_OK')}
DEVICE = re.compile(r'CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]', re.I)


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def json_text(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + '\n'


def check_id(name):
    if name.lower() in HUB_ROOTS:
        raise ValueError('Mod Hub 保留目录不可作为 Mod ID：' + name)
    if not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,39}', name) or DEVICE.fullmatch(name):
        raise ValueError('Mod ID 必须以英文字母开头，仅用字母、数字、下划线，最多 40 位，不能是设备名。')
    settings = (SDK / 'Config/DefaultGame.ini').read_text(encoding='utf-8-sig')
    reserved = re.findall(r'DirectoriesToNeverCook=\(Path="/Game/([^/"]+)"\)', settings)
    if name.lower() in {d.lower() for d in reserved + ['Developers', 'Collections', 'SDK', 'L10N', 'Engine']}:
        raise ValueError('不可用原版或编辑器目录作为 Mod ID：' + name)


def manifest_path(name):
    check_id(name)
    if LIGHT:
        if name != ROOT.name:
            raise ValueError('轻量工程只能操作自己的 Mod：' + ROOT.name)
        return ROOT / 'Mod.json'
    # Standalone author projects keep their own recipe separate from the bundled examples.
    folder = 'Mods' if RECORD and name == RECORD['id'] else EXAMPLE_MODS
    return ROOT / folder / (name + '.json')


def write_recipe(name, recipe, pak=None, target_pak=None):
    path = manifest_path(name)
    if path.exists() or (CONTENT / name).exists() or (DIST / (name + '.pak')).exists():
        raise ValueError('该 ID 已有清单、资产或发布包，请换一个：' + name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        stream.write(json_text(recipe))
    flags = (' --pak "{}"'.format(pak) if pak else '') + (' --target-pak "{}"'.format(target_pak) if target_pak else '')
    print('{}\n下一步：modkit.cmd build {}{}'.format(path, name, flags))


def check_entry(data):
    if data.get('entry') not in ENTRIES:
        raise ValueError('entry 必须是 InitCave 或 InitSpacerig，大小写必须一致。')


def check_starter(data):
    check_entry(data)
    message = data.get('message')
    if not isinstance(message, str) or not message.strip() or '\0' in message:
        raise ValueError('message 必须是非空字符串。')
    if 'hub' in data:
        hub = data['hub']
        fields = {'title', 'author', 'version'}
        if not isinstance(hub, dict) or not fields <= hub.keys() <= fields | {'settings'}:
            raise ValueError('hub 包含 title、author、version 和可选的 settings 数组。')
        if 'settings' in hub:
            from commands.settings import validate
            validate(hub['settings'])
        for key in fields:
            value = hub[key]
            if not isinstance(value, str) or not value.strip() or '\0' in value:
                raise ValueError('hub.{} 必须是非空且不含 NUL 的字符串。'.format(key))


def check_probe(data):
    check_entry(data)
    if data['generator'] == 'watch':
        if type(data.get('capture', False)) is not bool or (data.get('capture') and 'event' not in data):
            raise ValueError('capture 必须是布尔值，启用采集必须指定 event。')
        target = data.get('target')
        if not isinstance(target, str) or not re.fullmatch(r'/Script/(?:Engine|FSD|FSDEngine)\.[A-Za-z_]\w*', target):
            raise ValueError('target 必须是 /Script/Engine、FSD 或 FSDEngine 下的类路径。')
        for field in ('member', 'event') if 'event' in data else ('member',):
            if not isinstance(data.get(field), str) or not re.fullmatch(r'[A-Za-z_]\w*', data[field]):
                raise ValueError('无效的观测名称：' + field)


def media_assets(data):
    assets = []
    for key, stems in MEDIA.items():
        if key not in data:
            continue
        source = data[key]
        suffixes = ('.wav',) if key == 'audio' else ('.fbx', '.obj')
        if not isinstance(source, str) or Path(source).suffix.lower() not in suffixes:
            raise ValueError('{} 需要本地 {} 文件。'.format(key, ' / '.join(suffixes)))
        assets.extend(stems)
    if not assets:
        raise ValueError('media 至少需要一个 --audio 或 --model。')
    return assets


def source_fields(data):
    """Yield writable (container, key) pairs, including nested local art sources."""
    if data.get('generator') not in ('media', 'presentation'):
        return
    for fields in (('audio',), ('model',), ('animation', 'source'), ('material', 'texture'),
                   ('equipment', 'icons', 'source')):
        parent = data
        for field in fields[:-1]:
            parent = parent.get(field, {})
            if not isinstance(parent, dict):
                raise ValueError('表现配置必须是对象：' + field)
        key = fields[-1]
        if key in parent:
            if not isinstance(parent[key], str) or not parent[key] or '\0' in parent[key]:
                raise ValueError('源文件必须是本地路径：' + '.'.join(fields))
            yield parent, key


def generated_key(name, package):
    # Preserve historical keys for flat assets. External packages may have equal leaf names.
    return (package[len(name) + 1:] if package.startswith(name + '/') else package) + '.uasset'


def packages(values):
    if not isinstance(values, list):
        raise ValueError('资产清单必须是字符串数组。')
    for path in values:
        if (not isinstance(path, str) or not re.fullmatch(r'[\w+-]+(?:/[\w+-]+)*', path)
                or any(DEVICE.fullmatch(part) for part in path.split('/'))):
            raise ValueError('无效资产名 {!r}：用 / 分隔，不带扩展名或 /Game/ 前缀。'.format(path))
    return values


class Mod:
    def __init__(self, name, path=None):
        self.name = name
        self.path = path or manifest_path(name)
        if not self.path.is_file():
            raise ValueError('找不到 {}，新建请运行 modkit.cmd new {}'.format(self.path, name))
        if self.path.name not in {p.name for p in self.path.parent.glob('*.json')}:
            raise ValueError('ID 大小写必须与清单文件名一致。')
        self.work = WORK / name
        self.pak = DIST / (name + '.pak')
        self.receipt = DIST / (name + '.manifest.json')
        data = self.data = read_json(self.path)
        self.generator = data.get('generator') if isinstance(data, dict) else None
        if self.generator not in (*GENERATORS, 'manual', 'patch'):
            raise ValueError('清单 generator 必须为 {}、manual 或 patch。'.format('、'.join(GENERATORS)))
        self.starter = self.generator == 'starter'
        self.hub = 'hub' in data
        generated_imports = None
        declarations = data.get('declarations', [])
        overrides = data.get('overrides', [])
        if self.starter:
            allowed = {'generator', 'entry', 'message', 'hub'}
            check_starter(data)
            assets = [data['entry'], 'WBP_Greeting']
            if self.hub:
                assets.extend(HUB_ASSETS)
        elif self.generator in ('hud', 'locale', 'trace', 'report'):
            from commands import hud, locale, report, trace
            layout = {'hud': hud.layout, 'locale': locale.layout, 'trace': trace.layout, 'report': report.layout}[self.generator]
            allowed, assets, declarations, generated_imports = layout(data)
        elif self.generator in PROBES:
            allowed = {'generator', 'entry'}
            if self.generator == 'watch':
                allowed.update(('target', 'member', 'event', 'capture'))
            check_probe(data)
            assets = [data['entry'], *PROBES[self.generator]]
            if data.get('capture'):
                assets.append(EVENT_LOG)
        elif self.generator == 'media':
            allowed = {'generator', *MEDIA}
            assets = media_assets(data)
        elif self.generator == 'presentation':
            from commands import presentation
            allowed = presentation.FIELDS
            assets, declarations, overrides, generated_imports = presentation.layout(data)
        elif self.generator == 'patch':
            allowed = {'generator', 'patches'}
            if not isinstance(data.get('patches'), dict) or not data['patches']:
                raise ValueError('patches 必须是以目标包名为键的非空对象。')
            assets = []
        else:
            allowed = {'generator', 'assets', 'overrides', 'declarations', 'imports', 'verification'}
            if 'verification' in data:
                from commands.verification import check_verification
                check_verification(data['verification'])
            assets = packages(data.get('assets', []))
        if data.keys() - allowed:
            raise ValueError('清单包含多余字段：' + ', '.join(sorted(data.keys() - allowed)))
        self.owned = [name + '/' + a for a in assets]
        self.overrides = packages(list(data['patches']) if self.generator == 'patch' else overrides)
        self.declarations = list(HUB_DECLARATIONS) if self.hub else packages(declarations)
        for path in self.overrides:
            if path.split('/')[0].lower() in HUB_ROOTS:
                raise ValueError('禁止发布 Mod Hub 保留目录：' + path)
        self.release = self.owned + self.overrides
        if not self.release:
            raise ValueError('assets 或 overrides 至少需要一个资产。')
        for path in self.overrides + self.declarations:
            if '/' not in path or path.split('/')[0].lower() == name.lower():
                raise ValueError('外部包必须在自己的 Mod 目录之外：' + path)
        inputs = self.release + self.declarations
        if len(set(p.lower() for p in inputs)) != len(inputs):
            raise ValueError('资产重复，或同一路径同时作为声明和发布内容。')
        self.imports = data.get('imports', {})
        if self.hub:
            entry, greeting, preferences, bridge, settings = self.owned
            self.imports = {entry: [greeting, preferences],
                            bridge: [*HUB_DECLARATIONS, settings],
                            settings: [HUB_DECLARATIONS[1], entry]}
        elif generated_imports is not None:
            def qualify(package):
                return package if '/' in package else name + '/' + package
            self.imports = {qualify(src): [qualify(dst) for dst in targets]
                            for src, targets in generated_imports.items()}
            if self.generator == 'hud':
                self.imports[self.owned[0]].extend(self.declarations)
            elif self.generator == 'report':
                for entry in ENTRIES:
                    self.imports[name + '/' + entry].extend(self.declarations)
        elif self.generator == 'media':
            if 'audio' in data:
                wave, cue = self.owned[:2]
                self.imports = {cue: [wave]}
        elif self.generator == 'watch':
            self.imports = {self.owned[0]: self.owned[1:]}
        elif self.generator in GENERATORS:
            self.imports = {src: [dst] for src, dst in zip(self.owned, self.owned[1:])}
        if not isinstance(self.imports, dict):
            raise ValueError('imports 应为 {发布包名: [依赖包名]}。')
        for source, refs in self.imports.items():
            if source not in self.release or not packages(refs) or set(refs) - set(inputs):
                raise ValueError('imports 的源必须发布，依赖必须发布或声明：' + source)

    def check_sources(self, declarations=True):
        if self.generator == 'patch':
            raise ValueError('patch 直接处理 Cook 记录，不使用编辑器源资产。')
        for package in self.release + (self.declarations if declarations else []):
            path = CONTENT / (package + '.uasset')
            if not path.is_file() or not path.stat().st_size:
                raise ValueError('缺少编辑器资产或原版声明：' + str(path))

            if package in self.release and self._virtual(path):
                raise ValueError('禁止发布虚拟声明：' + package)

    @staticmethod
    def _virtual(path):
        # Package metadata is editor-only and can disappear during Cook.
        with path.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
            return data.find(b'DRGModkitVirtual') >= 0

    def run_generator(self, verify):
        command, created, checked = GENERATORS[self.generator]
        mode = 'Verify' if verify else 'Generate'
        commandlet(command, self.work / (mode + '.log'), '-nullrhi', '-ModId=' + self.name,
                   *(['-Entry=' + self.data['entry']] if 'entry' in self.data else []),
                   *(['-ModHub'] if self.hub else []),
                   *(['-Verify'] if verify else []),
                   marker=checked if verify else created)

    def generate(self):
        if self.generator not in GENERATORS:
            raise ValueError('仅 {} 可以生成编辑器资产。'.format('、'.join(GENERATORS)))
        self.work.mkdir(exist_ok=True, parents=True)
        folder = CONTENT / self.name
        folder.mkdir(exist_ok=True, parents=True)
        state = self.work / 'generated.json'
        previous = read_json(state) if state.exists() else {}
        if not isinstance(previous, dict):
            raise ValueError('生成记录不是对象：' + str(state))
        targets = {generated_key(self.name, p): CONTENT / (p + '.uasset') for p in self.release}
        candidates = dict(targets)
        # Retire only packages from known generator families, never a path supplied by the ledger alone.
        known = {*ENTRIES, 'WBP_Greeting', *HUB_ASSETS, *PROBES['watch'], *PROBES['peer'],
                 EVENT_LOG, 'SG_Trace', 'WBP_HudPanel', 'WBP_Locale', *REPORT_ASSETS, *MEDIA['audio'], *MEDIA['model'],
                 'A_Motion', 'BP_Presentation', 'T_Surface', 'M_Surface', 'M_Sprite', 'P_Burst'}
        for key in previous.keys() - targets.keys():
            if not key.endswith('.uasset'):
                continue
            if key[:-7] in known:
                candidates[key] = folder / key
            elif '/' in key:
                from commands.gallery import is_override
                if is_override(key[:-7]):
                    packages([key[:-7]])
                    candidates[key] = CONTENT / key
        old = []
        for key, path in candidates.items():
            for part in reversed(path.relative_to(CONTENT).parents):
                plain(CONTENT / part)
            if not plain(path).exists():
                continue
            if path.stat().st_nlink != 1 or sha256(path) != previous.get(key):
                raise ValueError('拒绝覆盖手改或来源未知的 {}。保留手改请改用 manual 清单；重做请先移出 Content 备份。'.format(path))
            old.append(path)
        # A failed first import must not pin a half-created skeleton for the next attempt.
        missing = []
        if self.generator == 'presentation':
            for package in self.declarations:
                path = CONTENT / (package + '.uasset')
                for part in reversed(path.relative_to(CONTENT).parents):
                    plain(CONTENT / part)
                if not plain(path).exists():
                    missing.append(path)
        with tempfile.TemporaryDirectory(dir=self.work) as tmp:
            backup = Path(tmp)
            moved = []
            try:
                for index, path in enumerate(old):
                    path.rename(backup / str(index))
                    moved.append(path)
                self.run_generator(False)
                self.check_sources()
                self.run_generator(True)
                record = {key: sha256(path) for key, path in targets.items()}
                temp = backup / 'generated.json'
                temp.write_text(json_text(record), encoding='utf-8')
                temp.replace(state)
            except BaseException:
                for path in targets.values():
                    if path.exists() and (path in moved or path not in old):
                        path.unlink()
                for index, path in enumerate(moved):
                    (backup / str(index)).replace(path)
                for path in missing:
                    if plain(path).is_file() and path.stat().st_size and path.stat().st_nlink == 1 and self._virtual(path):
                        path.unlink()
                raise
        print('资产已生成并重新加载验证：' + str(folder))
