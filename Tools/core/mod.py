"""Manifest paths use / separators, relative to Content, without .uasset."""
import hashlib
import json
import mmap
from pathlib import Path
import re
import tempfile

from core.engine import CONTENT, DIST, ROOT, WORK, commandlet, read_json

ENTRIES = ('InitCave', 'InitSpacerig')
HUB_ASSETS = ('SG_Preferences', 'BP_HubBridge', 'WBP_HubSettings')
HUB_DECLARATIONS = ('_ModHub/IHubMod', '_ModHub/IHubPageWidget')
HUB_ROOTS = ('modhub', '_modhub')
MODS = ROOT / 'Mods'
DEVICE = re.compile(r'CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]', re.I)


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def json_text(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + '\n'


def manifest_path(name):
    if name.lower() in HUB_ROOTS:
        raise ValueError('Mod Hub 保留目录不可作为 Mod ID：' + name)
    if not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,39}', name) or DEVICE.fullmatch(name):
        raise ValueError('Mod ID 必须以英文字母开头，仅用字母、数字、下划线，最多 40 位，不能是设备名。')
    settings = (ROOT / 'Config/DefaultGame.ini').read_text(encoding='utf-8-sig')
    reserved = re.findall(r'DirectoriesToNeverCook=\(Path="/Game/([^/"]+)"\)', settings)
    if name.lower() in {d.lower() for d in reserved + ['Developers', 'Collections', 'SDK', 'L10N', 'Engine']}:
        raise ValueError('不可用原版或编辑器目录作为 Mod ID：' + name)
    return MODS / (name + '.json')


def create(name, entry, message, hub=None):
    path = manifest_path(name)
    if path.exists() or (CONTENT / name).exists() or (DIST / (name + '.pak')).exists():
        raise ValueError('该 ID 已有清单、资产或发布包，请换一个：' + name)
    recipe = {'generator': 'starter', 'entry': entry, 'message': message}
    if hub is not None:
        recipe['hub'] = hub
    check_starter(recipe)
    MODS.mkdir(exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        stream.write(json_text(recipe))
    print('{}\n下一步：modkit.cmd build {}'.format(path, name))


def check_starter(data):
    if data.get('entry') not in ENTRIES:
        raise ValueError('entry 必须是 InitCave 或 InitSpacerig，大小写必须一致。')
    message = data.get('message')
    if not isinstance(message, str) or not message.strip() or '\0' in message:
        raise ValueError('message 必须是非空字符串。')
    if 'hub' in data:
        hub = data['hub']
        if not isinstance(hub, dict) or hub.keys() != {'title', 'author', 'version'}:
            raise ValueError('hub 必须是仅包含 title、author、version 的对象。')
        for key, value in hub.items():
            if not isinstance(value, str) or not value.strip() or '\0' in value:
                raise ValueError('hub.{} 必须是非空且不含 NUL 的字符串。'.format(key))


def packages(values):
    if not isinstance(values, list):
        raise ValueError('资产清单必须是字符串数组。')
    for path in values:
        if (not isinstance(path, str) or not re.fullmatch(r'[\w+-]+(?:/[\w+-]+)*', path)
                or any(DEVICE.fullmatch(part) for part in path.split('/'))):
            raise ValueError('无效资产名 {!r}：用 / 分隔，不带扩展名或 /Game/ 前缀。'.format(path))
    return values


class Mod:
    def __init__(self, name):
        self.name = name
        self.path = manifest_path(name)
        if not self.path.is_file():
            raise ValueError('找不到 {}，新建请运行 modkit.cmd new {}'.format(self.path, name))
        if self.path.name not in {p.name for p in MODS.glob('*.json')}:
            raise ValueError('ID 大小写必须与清单文件名一致。')
        self.work = WORK / name
        self.pak = DIST / (name + '.pak')
        self.receipt = DIST / (name + '.manifest.json')
        data = self.data = read_json(self.path)
        if not isinstance(data, dict) or data.get('generator') not in ('manual', 'starter'):
            raise ValueError('清单 generator 必须为 starter 或 manual。')
        self.starter = data['generator'] == 'starter'
        self.hub = 'hub' in data
        if self.starter:
            allowed = {'generator', 'entry', 'message', 'hub'}
            check_starter(data)
            assets = [data['entry'], 'WBP_Greeting']
            if self.hub:
                assets.extend(HUB_ASSETS)
        else:
            allowed = {'generator', 'assets', 'overrides', 'declarations', 'imports'}
            assets = packages(data.get('assets', []))
        if data.keys() - allowed:
            raise ValueError('清单包含多余字段：' + ', '.join(sorted(data.keys() - allowed)))
        self.owned = [name + '/' + a for a in assets]
        self.overrides = packages(data.get('overrides', []))
        self.declarations = list(HUB_DECLARATIONS) if self.hub else packages(data.get('declarations', []))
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
        elif self.starter:
            self.imports = {self.owned[0]: [self.owned[1]]}
        if not isinstance(self.imports, dict):
            raise ValueError('imports 应为 {发布包名: [依赖包名]}。')
        for source, refs in self.imports.items():
            if source not in self.release or not packages(refs) or set(refs) - set(inputs):
                raise ValueError('imports 的源必须发布，依赖必须发布或声明：' + source)

    def check_sources(self):
        for package in self.release + self.declarations:
            path = CONTENT / (package + '.uasset')
            if not path.is_file() or not path.stat().st_size:
                raise ValueError('缺少编辑器资产或原版声明：' + str(path))

            if package in self.release:
                # Package metadata is editor-only and can disappear during Cook.
                with path.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
                    if data.find(b'DRGModkitVirtual') >= 0:
                        raise ValueError('禁止发布虚拟声明：' + package)

    def starter_run(self, verify):
        mode = 'Verify' if verify else 'Generate'
        commandlet('DRGStarter', self.work / (mode + '.log'), '-nullrhi', '-ModId=' + self.name,
                   '-Entry=' + self.data['entry'], *(['-ModHub'] if self.hub else []),
                   *(['-Verify'] if verify else []),
                   marker='DRG_VERIFY_OK' if verify else 'DRG_STARTER_OK')

    def generate(self):
        if not self.starter:
            raise ValueError('manual 使用现有资产，不会重新生成。')
        self.work.mkdir(exist_ok=True, parents=True)
        folder = CONTENT / self.name
        folder.mkdir(exist_ok=True, parents=True)
        state = self.work / 'generated.json'
        previous = read_json(state) if state.exists() else {}
        targets = [folder / (p.split('/')[-1] + '.uasset') for p in self.owned]
        # Include previously generated outputs retired by a scene or Mod Hub switch.
        old = []
        for stem in (*ENTRIES, 'WBP_Greeting', *HUB_ASSETS):
            path = folder / (stem + '.uasset')
            if not path.exists() or (path not in targets and path.name not in previous):
                continue
            if path.is_symlink() or sha256(path) != previous.get(path.name):
                raise ValueError('拒绝覆盖手改或来源未知的 {}。保留手改请改用 manual 清单；重做请先移出 Content 备份。'.format(path))
            old.append(path)
        with tempfile.TemporaryDirectory(dir=self.work) as tmp:
            backup = Path(tmp)
            moved = []
            try:
                for path in old:
                    path.rename(backup / path.name)
                    moved.append(path)
                self.starter_run(False)
                self.check_sources()
                self.starter_run(True)
                record = {p.name: sha256(p) for p in targets}
                temp = backup / 'generated.json'
                temp.write_text(json_text(record), encoding='utf-8')
                temp.replace(state)
            except BaseException:
                for path in targets:
                    if path.exists() and (path in moved or path not in old):
                        path.unlink()
                for path in moved:
                    (backup / path.name).replace(path)
                raise
        print('蓝图已生成并重新加载验证：' + str(folder))
