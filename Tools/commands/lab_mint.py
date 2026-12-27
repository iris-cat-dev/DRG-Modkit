"""MintCat 1.0 CLI. Never approve actions; resume durable jobs by their original IDs."""
import json
import os
from pathlib import Path
import re
import subprocess
import uuid

from commands.lab_files import INTEGRATED, check, files, fingerprint, identity, relative, safe

GAME = 'game:drg'


def only(result, label):
    check(not result.get('nextCursor') and len(result['items']) == 1, '需要唯一且无分页的' + label)
    return result['items'][0]


class Mint:
    def __init__(self, run, cli):
        self.run = run
        self.game = run.game
        self.state = run.state
        self.cli = safe(Path(cli).absolute())
        check(self.cli.name.lower() == 'mintcat.exe', '指定配套发行目录的 mintcat.exe。')
        tools = {name: fingerprint(self.cli.with_name(name)) for name in
                 ('mintcat.exe', 'mintcatd.exe', 'mintcat-module.exe')}
        binding = {'cli': str(self.cli), 'tools': tools, 'data': identity(run.data)}
        if 'mint' not in self.state:
            check(not any(run.data.iterdir()), '首次部署需要空白独立 MintCat 目录。')
            self.state.update(mint=binding, requests={})
            run.save()
        check(binding == self.state['mint'], 'MintCat 工具或独立目录已被替换。')
        for _ in files(run.data):  # Reject pre-existing junctions, including nested cache paths.
            pass
        check(run.data.samefile(self.call('environment')['dataDir']), 'MintCat dataDir 与实验不一致。')

    def call(self, command, params=None, key=None):
        args = [str(self.cli), '--data-dir', str(self.run.data), '--json', *command.split()]
        if key:
            args += ['--idempotency-key', key]
        if command == 'install apply':
            # Only after a caller-supplied approvalRef and a verified, already-approved human action.
            args += ['--yes']
        if command == 'jobs wait':
            args += ['--wait-timeout', '600']
        if params is not None:
            args += ['--params-file', '-']
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith('MINTCAT_')}
        result = subprocess.run(args, input=json.dumps(params).encode(), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=env, cwd=str(self.cli.parent))
        text = result.stdout.decode('utf-8-sig').strip()
        if command == 'jobs wait' and text:
            # MintCat emits the snapshot even on ACTION_REQUIRED (non-zero exit).
            payload = json.loads(text.splitlines()[0])
            if 'snapshot' in payload:
                return payload['snapshot']
        if result.returncode:
            raise RuntimeError('MintCat {} ({}): {}'.format(command, result.returncode,
                               result.stderr.decode('utf-8', 'replace') or text))
        return json.loads(text)['result']

    def mutate(self, command, params):
        requests = self.state['requests']
        if command not in requests:
            requests[command] = {'key': uuid.uuid4().hex, 'params': params}
            self.run.save()
        item = requests[command]
        check(item['params'] == params, command + ' 请求或配置已变化，不能重放旧键。')
        if 'result' not in item:
            item['result'] = self.call(command, params, item['key'])
            self.run.save()
        return item['result']

    def job(self, command, params):
        job_id = self.mutate(command, params)['jobId']
        print('MintCat {}：{}；data-dir={}'.format(command, job_id, self.run.data), flush=True)
        snapshot = self.call('jobs wait', {'jobId': job_id})
        check(snapshot['jobId'] == job_id and snapshot['command'] == command.replace(' ', '.'),
              '任务归属不符。')
        status = snapshot['state']
        self.state['requests'][command]['status'] = status
        if command == 'install apply' and status in ('failed', 'cancelled'):
            self.state['apply_pending'] = False
        self.run.save()
        if status == 'awaiting-approval' and command == 'mods importLocal':
            events = self.call('jobs watch', {'jobId': job_id, 'afterSeq': 0})['events']
            actions = [event['details']['actionId'] for event in events if (event.get('details') or {}).get('actionId')]
            raise RuntimeError('请人工处理原任务 {} 的文件选择 {}：{}；完成后重复 lab-deploy。'.format(
                               job_id, actions, self.run.input))
        check(status == 'succeeded' or (command == 'install plan' and status == 'awaiting-approval'),
              '{} {}：{} {}'.format(command, job_id, status, snapshot.get('error', '')))
        return snapshot['result']

    def setup(self):
        registered = self.mutate('games register', {'gameId': GAME, 'rootPath': str(self.run.game),
                                                    'variantId': 'steam'})['installation']
        self.state['installation_id'] = registered['installationId']
        profile = self.mutate('profiles create', {'gameId': GAME, 'name': 'ModkitLab', 'active': False})
        self.state['profile_id'] = profile['profileId']
        self.run.save()
        self.profile()
        if 'profile_mod_id' not in self.state:
            print('人工选择此文件：', self.run.input, flush=True)
            imported = self.job('mods importLocal', {'profileId': profile['profileId'], 'remoteGameKey': 'drg',
                                'inputKind': 'file', 'expectedContentRevision': profile['contentRevision']})
            self.state['profile_mod_id'] = imported['profileModId']
            self.run.save()

    def profile(self):
        query = {'gameId': GAME, 'pageSize': 100}
        game = only(self.call('games list', query), '游戏')
        check(game['gameId'] == GAME and len(game['installations']) == 1, '独立目录内存在其他安装。')
        installation = game['installations'][0]
        check(installation['installationId'] == self.state['installation_id'] and
              self.game.samefile(installation['rootPath']), '注册目标不是本次副本。')
        profiles = self.call('profiles list', query)
        matches = [p for p in profiles['items'] if p['profileId'] == self.state['profile_id']]
        check(not profiles.get('nextCursor') and len(matches) == 1 and matches[0]['gameId'] == GAME,
              '找不到独立 Profile。')
        profile = matches[0]
        status = self.call('profiles content-state', {'profileId': profile['profileId']})
        check(status['writable'] and not status['recoveryRequired'] and
              status['contentRevision'] == profile['contentRevision'], '配置忙、版本变化或需要恢复。')
        return profile, installation

    def request(self):
        profile, installation = self.profile()
        query = {'profileId': profile['profileId']}
        mod = only(self.call('mods list', dict(query, pageSize=100)), '本地 Mod')
        expected = 'sha256:' + self.state['pak_sha256']
        check(mod['enabled'] and mod['profileModId'] == self.state['profile_mod_id'] and
              mod['mod']['sourceId'] == 'local' and mod['appliedArtifactDigest'] == expected,
              '启用项或本地 PAK SHA-256 不符。')
        conflicts = self.call('mods check-conflicts', query)
        check(not conflicts['conflicts'] and not conflicts['skippedProfileModIds'], '存在冲突或跳过的输入。')
        entry = only(self.call('install detect-inputs', query), '整合输入')
        check(entry['profileModId'] == mod['profileModId'] and entry['verified'] and
              entry['format'] == 'pak' and entry['artifactDigest'] == expected, '输入不是已验证的目标包。')
        settings = self.call('settings get', {'scope': {'kind': 'game', 'gameId': GAME}, 'section': 'game'})
        request = dict(query, gameId=GAME, installationId=installation['installationId'],
                       revision=profile['revision'], contentRevision=profile['contentRevision'],
                       options={'variantId': 'steam', 'settingsRevision': settings['revision'],
                                'settings': settings['values'], 'inputMetadata': [
                                    {k: entry[k] for k in ('profileModId', 'format', 'audioOnlyHint')}]})
        return request, profile['incarnationId'], installation['incarnationId']

    def receipts(self):
        return self.call('install receipts', {'installationId': self.state['installation_id']})

    def check_active(self):
        check(list(self.request()) == self.state['config'], '部署后 Profile、输入或设置发生变化。')
        check(self.receipts() == self.state['active'], '部署回执变化或需要重新安装。')


def plan_files(run):
    state = run.state
    request, profile_inc, installation_inc = state['config']
    plan = state['plan']
    profile = plan['profile']
    deployment = plan['deployPlan']
    check(run.game.samefile(profile['rootPath']) and profile['profileId'] == state['profile_id'] and
          profile['installationId'] == state['installation_id'] and profile['gameId'] == GAME and
          profile['profileIncarnationId'] == profile_inc and profile['installationIncarnationId'] == installation_inc and
          profile['profileRevision'] == request['revision'] and profile['contentRevision'] == request['contentRevision'] and
          deployment['gameId'] == GAME and plan['variantId'] == deployment['variantId'] == 'steam' and
          plan['settings']['revision'] == request['options']['settingsRevision'] and
          not plan.get('missingLocalSources') and 'legacy-install-takeover' not in plan['requiredApprovals'],
          '计划中的副本、配置或版本不符，或需要接管已有安装。')
    inputs = profile['orderedInputs']
    check(len(inputs) == 1 and inputs[0]['profileModId'] == state['profile_mod_id'] and
          inputs[0]['input']['artifact']['verified'] and
          inputs[0]['input']['artifact']['digest'] == 'sha256:' + state['pak_sha256'], '计划的输入指纹不符。')
    targets = {}
    for item in deployment['files']:
        name = relative(item['targetRelativePath'])
        artifact = item['artifact']
        check(name.startswith(('FSD/Binaries/Win64/', 'FSD/Content/Paks/')) and item['precondition'] == 'absent'
              and artifact['verified'] and re.fullmatch('sha256:[0-9a-f]{64}', artifact['digest']),
              '不接受覆盖、越界或未经验证的计划目标：' + name)
        targets[name] = artifact['digest'][7:]
    check(INTEGRATED in targets and len({name.lower() for name in targets}) == len(deployment['files']),
          '缺少 DRG 整合包或计划路径重复。')
    return targets


def audit(run):
    state = run.state
    targets = plan_files(run)
    plan, applied, active = state['plan'], state['applied'], state['active']
    receipt = applied['receipt']
    summary = only(active, '活动回执')
    profile = active['deployedProfile']
    check(applied['planId'] == plan['planId'] and applied['disposition'] in ('committed', 'already-committed') and
          applied['planHash'] == plan['planHash'] == receipt['planHash'] == summary['planHash'] and
          receipt['receiptId'] == summary['receiptId'] and run.game.samefile(receipt['rootPath']) and
          receipt['installationId'] == state['installation_id'] == active['installationId'] == summary['installationId'] and
          receipt['profileRevision'] == plan['profile']['profileRevision'] == summary['profileRevision'] and
          not profile.get('reinstallReason') and profile['variantId'] == 'steam' and
          all(profile[k] == plan['profile'][k] for k in ('profileId', 'profileIncarnationId', 'contentRevision',
                                                        'installationIncarnationId')), '部署归属或当前回执不一致。')
    check(len(targets) == len(receipt['files']) == summary['fileCount'] and not receipt.get('prunedFiles') and
          {f['relativePath']: f['installedDigest'] for f in receipt['files'] if not f.get('beforeDigest')} ==
          {k: 'sha256:' + v for k, v in targets.items()}, '实际安装文件与批准计划不一致。')
    return targets


def deploy(run, args):
    state = run.state
    check(not state['launched'] and state['game_version'] and state['ready'], '先用 --source 创建新游戏副本。')
    mint = Mint(run, args.mintcat)
    if state['deployed']:
        mint.check_active()
        print('已核实本次部署，未重复提交。')
        return
    mint.setup()
    config = list(mint.request())
    if 'plan' not in state:
        check(not mint.receipts()['items'], '该副本已有部署，拒绝覆盖。')
        state['config'] = config
        state['plan'] = mint.job('install plan', config[0])
        run.save()
    check(state['config'] == config, '配置已变化，停止应用旧计划。')
    plan = state['plan']
    targets = plan_files(run)
    if not state.get('apply_pending'):
        for name, sha in targets.items():
            check(not safe(run.game / name).exists(), '目标已存在：' + name)
            print(name, sha)
        action = mint.call('actions get', {'actionId': plan['actionId']})
        print('计划', plan['planId'], plan['planHash'], '审批', plan['actionId'], action['state'],
              '风险', plan['requiredApprovals'], '副本', run.game)
        check(action['kind'] == 'install-approval' and action['operationId'] == plan['planId'] and
              action['planHash'] == plan['planHash'] and action['actionId'] == plan['actionId'] and
              action['state'] == 'approved' and args.approval_ref == plan['actionId'],
              '需要人工核准 MintCat 原计划，完成后加 --approval-ref 对应的 actionId 续做。')
        state['apply_pending'] = True
        run.save()
    check(args.approval_ref == plan['actionId'], '续查需要本次相同的 --approval-ref。')
    state['applied'] = mint.job('install apply', {'planId': plan['planId'], 'planHash': plan['planHash'],
                                                 'approvalRef': args.approval_ref})
    state['active'] = mint.receipts()
    run.save()
    installed = {}
    for name, sha in audit(run).items():
        record = fingerprint(run.game / name)
        check(record['sha256'] == sha, '落盘 SHA-256 与安装回执不符：' + name)
        installed['Game/' + name] = record
    state['owned'].update(installed)
    state.update(apply_pending=False, deployed=True, deployed_files=targets, receipt=state['applied']['receipt'])
    run.save()
