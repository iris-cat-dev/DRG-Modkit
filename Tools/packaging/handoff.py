"""Build a portable template, never zip the working directory wholesale."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from core.engine import DIST, REPAK, ROOT, TOOLS, UAS, WORK, read_json
from core.mod import Mod, sha256
from packaging.pack import verify


def template_files():
    for name in ('README.md', 'AGENTS.md', 'CLAUDE.md', 'LICENSE', '.gitignore', 'FSD.uproject',
                 'BlueprintNativeCalls.csv', 'modkit.cmd', 'Start.cmd', 'Content/.gitkeep',
                 'Mods/HelloMiner.json', 'dist/HelloMiner.pak', 'dist/HelloMiner.manifest.json',
                 'Mods/HubMiner.json', 'dist/HubMiner.pak', 'dist/HubMiner.manifest.json',
                 'Mods/HealthWatch.json', 'Mods/PeerProbe.json', 'Mods/DamageTrace.json',
                 'Examples/Virtual.json'):
        yield ROOT / name
    yield from (ROOT / 'Config').glob('Default*.ini')
    yield REPAK
    yield REPAK.with_name('LICENSE-MIT')
    yield UAS
    yield TOOLS / 'modkit.py'
    for package in ('core', 'commands', 'analysis', 'packaging', 'tests'):
        yield from (TOOLS / package).rglob('*.py')
    for folder in ('docs', '.agents/skills', '.claude/skills'):
        yield from (ROOT / folder).rglob('*.md')
    plugins = list((ROOT / 'Plugins').rglob('*.uplugin'))
    yield from plugins
    for folder in [ROOT] + [p.parent for p in plugins]:
        for file in (folder / 'Source').rglob('*'):
            if file.suffix in ('.cs', '.cpp', '.h', '.inl'):
                yield file
        manifest = folder / 'Binaries/Win64/UE4Editor.modules'
        yield manifest
        for dll in read_json(manifest)['Modules'].values():
            yield manifest.parent / dll


def handoff():
    for name, with_hub in (('HelloMiner', False), ('HubMiner', True)):
        sample = Mod(name)
        if not sample.starter or sample.hub != with_hub:
            raise ValueError('交接包需要普通 HelloMiner 和带 Mod Hub 的 HubMiner 两个 starter。')
        verify(sample)
    temp = WORK / 'DRG-Modkit.zip'
    dest = DIST / temp.name
    with ZipFile(temp, 'w', compression=ZIP_DEFLATED) as archive:
        for path in sorted(template_files()):
            if path.is_symlink() or ROOT not in path.resolve().parents:
                raise ValueError('拒绝打包外部链接：' + str(path))
            archive.write(path, Path('DRG-Modkit') / path.relative_to(ROOT))
    temp.replace(dest)
    print('模板：{}\nSHA-256 {}'.format(dest, sha256(dest)))
