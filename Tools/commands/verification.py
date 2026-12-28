"""Explicit, opt-in SDK execution for manual recipes. Collection only reads evidence."""
import hashlib
import re
import time
import uuid

from core.context import plain
from core.engine import (CACHE, CONTENT, LIGHT, NATIVE, ROOT, SDK, UE_ROOT, check_modules,
                         commandlet, engine_dir, exclusive, read_json)
from core.mod import GENERATORS, json_text, sha256
from packaging.handoff import safe_file, source_files


def check_verification(config):
    if not isinstance(config, dict) or config.keys() != {'commandlet', 'arguments'}:
        raise ValueError('verification 必须只含 commandlet 和 arguments。')
    name = config['commandlet']
    if (not isinstance(name, str) or not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,127}', name)
            or name.lower().endswith('commandlet') or name.lower() == 'drgverification'
            or any(name.lower() == command.lower() for command, _, _ in GENERATORS.values())):
        raise ValueError('verification.commandlet 需要自有验证器短名，禁止生成器或 Commandlet 后缀。')
    if config['arguments'] != ['-Verify']:
        raise ValueError('verification.arguments 只允许 ["-Verify"]。')


def _plain_path(root, *parts):
    path = plain(root)
    for part in parts:
        path = plain(path / part)
    return path


def _receipt(mod):
    # Author snapshots (including a copied Saved directory) cannot grant themselves L2.
    identity = hashlib.sha256(str(ROOT).casefold().encode('utf-8')).hexdigest()
    return _plain_path(CACHE.parent, CACHE.name, 'Verification', identity + '-' + mod.name + '.json')


def _directory(mod):
    return _plain_path(ROOT, 'Saved', 'Modkit', mod.name, 'Verification')


def _verifier():
    # Recheck the actual module, not just the class name. A native workspace can
    # switch owners between projects; never prepare/compile one while collecting.
    plugin = 'Plugins/DRGModkit'
    editor = (SDK if LIGHT else ROOT) / plugin
    files = {path.relative_to(editor).as_posix(): path for path in source_files(editor / 'Source')}
    files['DRGModkit.uplugin'] = plain(editor / 'DRGModkit.uplugin')
    if NATIVE:
        from core.native import sources
        files.update({'author/' + key: path for key, path in sources(ROOT).items()})
    binaries = UE_ROOT / plugin / 'Binaries/Win64'
    manifest = safe_file(binaries / 'UE4Editor.modules', UE_ROOT)
    dll = read_json(manifest)['Modules']['DRGModkitEditor']
    if not isinstance(dll, str) or not re.fullmatch(r'UE4Editor-DRGModkitEditor(?:-[0-9]+)?\.dll', dll):
        raise ValueError('验证器模块文件名无效。')
    digest = hashlib.sha256()
    for name, path in sorted(files.items()):
        digest.update(name.encode('utf-8') + b'\0' + bytes.fromhex(sha256(path)))
    return {'source_sha256': digest.hexdigest(), 'modules_sha256': sha256(manifest),
            'dll_sha256': sha256(safe_file(binaries / dll, UE_ROOT))}


def _inputs(mod, plan_path):
    mod.check_sources()
    packages = {}
    for package in mod.release + mod.declarations:
        for suffix in ('.uasset', '.uexp', '.ubulk', '.m.ubulk', '.uptnl'):
            path = CONTENT / (package + suffix)
            if suffix == '.uasset' or path.exists():
                packages[package + suffix] = sha256(safe_file(path))
    if read_json(mod.path) != mod.data:
        raise ValueError('验证期间配方已变化。')
    return {'manifest_sha256': sha256(safe_file(mod.path)), 'plan_sha256': sha256(safe_file(plan_path)),
            'packages': packages, 'verifier': _verifier()}


def _checks(data, mod, name, run):
    if (not isinstance(data, dict) or data.keys() != {'mod', 'commandlet', 'run', 'checks'}
            or (data['mod'], data['commandlet'], data['run']) != (mod, name, run)
            or not isinstance(data['checks'], list) or not data['checks']):
        raise ValueError('验证器未返回本次进程、本 Mod 的结构化检查。')
    seen = set()
    for check in data['checks']:
        if (not isinstance(check, dict) or check.keys() != {'name', 'passed'} or check['passed'] is not True
                or not isinstance(check['name'], str) or not check['name'].strip() or '\0' in check['name']
                or check['name'] in seen):
            raise ValueError('SDK 检查失败、重复或格式无效：' + str(check))
        seen.add(check['name'])
    return data['checks']


def execute(mod, plan_path, authorized):
    if mod.generator != 'manual' or 'verification' not in mod.data:
        raise ValueError('acceptance-verify 需要声明 verification 的 manual 清单。')
    config = mod.data['verification']
    check_verification(config)
    if authorized != config['commandlet']:
        raise ValueError('--commandlet 必须与已审阅的 verification.commandlet 完全一致。')
    with exclusive(ue=True):
        receipt = _receipt(mod)
        receipt.parent.mkdir(parents=True, exist_ok=True)
        if receipt.exists():
            receipt.unlink()  # A failed launch or shutdown must not revive a previous success.
        check_modules(engine_dir())
        inputs = _inputs(mod, plan_path)
        run = uuid.uuid4().hex
        folder = _directory(mod) / run
        folder.mkdir(parents=True)
        log = folder / 'Verify.log'
        proof = folder / 'Checks.json'
        started = time.time_ns()
        # Fixed dispatcher, not -run=<recipe>. The editor checks module, class and explicit opt-in.
        commandlet('DRGVerification', log, '-nullrhi', '-Verify', '-ModId=' + mod.name,
                   '-Verifier=' + authorized, '-DRGProof=' + run)
        # commandlet returns only after the entire process exits with code 0 and no UE errors.
        finished = time.time_ns()
        checks = _checks(read_json(safe_file(proof)), mod.name, authorized, run)
        if _inputs(mod, plan_path) != inputs:
            raise ValueError('SDK 验证期间输入已变化，拒绝登记成功。')
        state = dict(mod=mod.name, commandlet=authorized, run=run, started_ns=started, finished_ns=finished,
                     exit_code=0, inputs=inputs, checks_sha256=sha256(proof), log_sha256=sha256(safe_file(log)))
        with receipt.open('x', encoding='utf-8') as stream:
            stream.write(json_text(state))
        print('SDK 验证进程正常退出，{} 项通过：{}'.format(len(checks), proof))


def assess(mod, plan_path, pin, since, detail):
    config = mod.data.get('verification')
    if not config:
        raise ValueError('manual 清单未声明 verification。')
    receipt = _receipt(mod)
    if not receipt.is_file():
        raise ValueError('缺少本机成功进程，请先审阅验证器并运行 acceptance-verify {} --commandlet 名称。'.format(mod.name))
    state = read_json(receipt)
    if (not isinstance(state, dict) or state.get('mod') != mod.name or state.get('commandlet') != config['commandlet']
            or type(state.get('exit_code')) is not int or state['exit_code'] != 0
            or not isinstance(state.get('run'), str) or not re.fullmatch('[0-9a-f]{32}', state['run'])
            or type(state.get('started_ns')) is not int or type(state.get('finished_ns')) is not int
            or not since <= state['started_ns'] / 1e9 <= state['finished_ns'] / 1e9 <= time.time()):
        raise ValueError('SDK 验证进程记录过期、失败或与当前清单不符。')
    if state['inputs'] != _inputs(mod, plan_path):
        raise ValueError('验证后计划、清单、源包或验证器指纹变化，请重新执行 acceptance-verify。')
    folder = plain(_directory(mod) / state['run'])
    proof = plain(folder / 'Checks.json')
    log = plain(folder / 'Verify.log')
    pin(proof)
    pin(log)
    if sha256(proof) != state['checks_sha256'] or sha256(log) != state['log_sha256']:
        raise ValueError('SDK 进程证据与本次登记指纹不符。')
    checks = _checks(read_json(proof), mod.name, config['commandlet'], state['run'])
    detail.update(state, synthetic=True, source=str(proof.relative_to(ROOT)), checks=checks)
