# sre-alert-rule-version-compatibility-validator
验证告警规则版本迁移和 episode 边界

## 设计保证

- **不同语义的规则不会静默合并**：episode 以 `(语义指纹, 分组标签)` 为键。
  指纹只覆盖规则语义（表达式、级别、标签、注解、for 时长），不包含名称和版本，
  因此同名不同语义的规则永远不会并入同一 episode，纯改名也不会分裂 episode。
- **真实事故不因迁移失联**：规则升级必须显式声明 `MigrationPlan` 映射
  （支持按分组标签选择器拆分路由）。迁移保留 episode 的稳定 id、上下文和
  lineage；没有映射的 episode 原样保留并计入 `unmapped`，绝不丢弃。
- **历史回填不回摆**：通知状态机按 `(event_time, seq)` 水位线应用事件，
  早于水位线的历史事件记为 stale 并忽略，回填期间状态单调不回退；
  事件 id 去重（有界 LRU），即使去重缓存溢出，水位线仍保证正确性。
- **恢复延迟与内存有界**：回填引擎纯流式处理，每 episode 只保留定长状态，
  通知 outbox 按批 flush 到 sink，不累积事件历史。60 万事件 / 5 万 episode
  的回填+恢复约 2 秒（预算 30 秒），重复回填内存增长有界。

## 使用

```bash
python -m alert_migrator.validator PLAN.json
```

`PLAN.json` 包含 `old_rules`、`new_rules`、`migrations`（source/target 指纹 +
可选 selector）和 `episodes`。校验器报告 `SILENT_MERGE_RISK`、`ORPHANED_RULE`、
`UNKNOWN_TARGET`、`AMBIGUOUS_SPLIT`、`LOST_EPISODES` 等违规，存在违规时退出码为 1。

## 测试

```bash
python -m pytest
```
