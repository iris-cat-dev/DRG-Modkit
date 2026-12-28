"""Event reference searches use the public SDK, even in an empty author project."""
from commands.event_index import entries
from tests import require


def regression(sdk, run):
    run('events')
    topics = {
        '击杀': 'AFSDPlayerState::OnEnemyKilledEvent',
        '救援': 'APlayerCharacter::OnRevivedOtherCharacter',
        '死亡': 'UHealthComponent::OnDeathDetailed',
        '采矿': 'UResourcesComponent::OnResourceIncreased',
        '倒地': 'APlayerCharacter::OnCharacterStateChanged',
        '任务结束': 'AFSDGameState::OnMatchEnded',
        '结算': 'UPlayerStatsComponent::OnEndMissionResultReady',
        '多人': 'AFSDGameState::OnPlayerJoined',
        'MiNiNg': 'OnResourceIncreased',
        'playerstatscomponent.totalkills': 'TotalMineralsMined',
    }
    for query, expected in topics.items():
        require(any(expected in card for card in entries(query)), '游戏事件未匹配：' + query)
    matches = list(entries('救援 PlayerCharacter'))
    require(any('OnBeginUsingEvent' in c and 'OnRevivedOtherCharacter' in c for c in matches)
            and all('OnEndMissionResultReady' not in c for c in matches), '多词应取交集，不要混入结算就绪')
    require(any('AFSDPlayerState::OnEnemyKilledEvent' in c and 'AFSDGameState::OnEnemyKilledEvent' in c
                for c in entries('FSDGameState.OnEnemyKilledEvent')), '同名事件应能比较归属')
    run('events', 'NoSuchEvent_QA', reject=True)
    run('project-new', 'QAEventLookup', '--empty')
    light = sdk.parent / 'DRG-Projects/QAEventLookup'
    run('--project', str(light), 'events', 'OnDeathDetailed')
    run('--project', str(light), 'events', '不存在的事件_QA', reject=True)
