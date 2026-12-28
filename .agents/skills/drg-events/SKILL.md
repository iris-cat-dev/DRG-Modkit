---
name: drg-events
description: DRG 查游戏事件、击杀救援采矿倒地与死亡委托、任务结束、结算就绪、入离队、回调参数及触发证据时使用。
---

# 从玩家动作找到可绑定的信号

先在 SDK 或轻量工程运行 `./modkit.cmd events`，再用 `events 击杀`、`events revive`、`events FSDGameState.OnEnemyKilledEvent` 等查[游戏事件索引](../../../docs/reference/游戏事件索引.md)。不需要 UE 或零售安装。只要原版统计读数，转 [drg-stats](../drg-stats/SKILL.md)；查漏计则保留逐事件明细。

1. 把现象拆成候选、完成、结果读数三个时点。比如开始救援只留下目标候选，完成事件无参数，不能从松键或倒地者消失推定成功。列出中断、重复、换目标和无效引用的反例。
2. `./modkit.cmd sdk 符号` 核对声明类、父类、属性、委托类型和参数名，再查 `Source/FSD/Public` 对应声明。确认从哪个世界、哪一端、哪一个实例能拿到对象。GameState 与 PlayerState 的同名击杀委托参数不同；函数名以 On 开头也未必能绑定。权限与同步转 [drg-net](../drg-net/SKILL.md)。
3. 触发顺序有争议时用 [drg-analyze](../drg-analyze/SKILL.md) 查同版零售蓝图的订阅、调用与分支，记录包指纹和入口。原生部分没有字节码就保持未知。只读且支持的目标可用 [watch/trace](../../../docs/guides/蓝图生成.md#运行时观测)，结构体参数、多个玩家或跨对象因果需定向采集，不能把空槽当零次。
4. 自建图按 [drg-blueprint](../drg-blueprint/SKILL.md) 处理对象晚到；先订阅后补扫，按实例去重。`Flow::Listen` 用已保存且有效的目标字段；改变字段前和退场时 `UnlistenAll`，停自己的计时器，再清引用。`OnMatchEnded` 不覆盖全部退场路径。
5. 分别报告 SDK 声明、本机零售字节码、SDK 人工触发、零售单机、双端证据。用 [drg-test](../drg-test/SKILL.md) 先定 acceptance 计划，再取 Lab 场次。记录本局目标、事件序号、前后读数和反例；实际接收端、原生广播或重进未测须直说。补公共索引只更新上面的参考页，保留证据边界，不拷贝私有日志或导出物。
