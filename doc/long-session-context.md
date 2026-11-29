# 可靠的长会话上下文管理

跟踪 [issue #17](https://github.com/songdragon/baize/issues/17)。Baize 在原 session 中保留完整事件，通过用户审阅的历史摘要减少跨 Agent 输入；provider 原生会话压缩、Desktop 和私有 transcript 导入不在本次范围。

## 预算与使用流程

F5 的 Context 面板显示 Baize 输入 token 估算、输入预算、保留输出预算及来源。这是字符估算，不等于原生会话的精确 token 用量或模型窗口。达到输入预算的 80% 提示审阅；必要内容超预算仍阻止 provider 调用，保留草稿。

Ctrl-K 搜索 **workbench** 打开[交互审阅工作台](context-workbench.md)，通过 Sources / Summary / Budget / Versions 完成操作；读取本地候选不发送模型请求，也不消耗当前编辑草稿。候选只包含较早、执行成功结束的回合；最近四轮、失败/未知回合、明确保留的请求和当前用户要求继续使用原文。执行成功不代表请求语义上已经完成，因此应用必须由用户确认所覆盖请求已解决。

候选是确定性的角色标注摘录，不是模型生成的语义摘要，可能遗漏细节。先检查来源；需要时编辑，再明确应用。不会自动猜测哪些要求失效，也不会在预算不足时静默丢弃用户请求。没有足够可压缩内容时维持阻塞，不能把任意长会话都压进固定预算。

TUI 本地命令：

```text
/compact plan
/compact source evt_<source-id>

# 未完成请求：保留整个所属回合；可以列出多个 source ID
/compact plan evt_<unfinished-source-id>

# 使用已审阅的候选；必须重复计划中的保留 ID
/compact apply <plan-id> evt_<unfinished-source-id>

# 在 composer 中用 Alt-Enter 插入换行，编辑正文后再 Enter 应用
/compact apply-edited <plan-id> evt_<unfinished-source-id>
这里是已经检查过来源的摘要正文。

/compact history
/compact revoke evt_<active-compaction-id>
```

CLI 为同一套 daemon API，适合从编辑器保存摘要文件：

```sh
baize context task_<id> plan --keep evt_<unfinished-source-id>
baize context task_<id> source evt_<source-id>
baize context task_<id> apply <plan-id> \
  --keep evt_<unfinished-source-id> --summary-file /path/to/reviewed-summary.txt \
  --confirm-resolved --confirm-summary
baize context task_<id> history
baize context task_<id> revoke evt_<active-compaction-id>
```

不提供 summary-file 时使用已审阅候选。摘要限制为 1..24000 字节；敏感赋值必须先移除，来源预览和原文查询继续脱敏。TUI 输入 `/compact` 也只走本地处理；旧 daemon 缺少 `context_compaction >= 1` 时客户端在提交前拒绝，不会把管理命令误发给 agent。

## 持久化、交付与撤回

- 每次应用产生唯一版本 ID、来源事件 ID 列表和审阅正文，持久化到 session continuity；旧版本保留，不删除原始事件。
- 计划摘要绑定 session、要求、原生引用、完整事件快照和保留集合；过期、并发变更、运行中或结果未知时拒绝应用。session 更新与审计事件在同一 SQLite 事务内提交，持久化失败一起回滚。
- 每轮仍重新读取 workspace；摘要是历史背景，当前要求、近期原文和当前文件事实优先。旧测试结果不能当作当前验证。
- context 与成功原生回执分别记录 `compaction_id` / `compacted_event_ids`。这些代表摘要覆盖，不能声称对应原文已交付；预览、应用摘要和失败不推进成功回执。
- 新版本将以前压缩的请求改为保留时，会把原文重新加入 pending，即使它早于该 provider 的原有回执位置。
- 撤回只停用摘要并要求下次重建完整上下文，不撤销文件修改、不重放请求，也不能删除原生 agent 已见过的内容。持久化撤销事件使此前回执的历史覆盖失效，保留原有成功回执和执行入口身份；新成功回执确认后才恢复增量。入口变化仍要求显式 `/reset-provider`，撤回不能解除该保护。原文再次超预算时重新阻止执行。
- 摘要不依赖源 Agent 在线。系统不隐式调用模型生成候选；用户可以从已有对话自行整理正文，或另外明确请求可用 Agent 协助，再审阅应用。

## API 与验证

`GET /sessions/:id/compaction` 为只读计划；`POST` 的 action 为 plan、source、apply、history 或 revoke。plan/apply 的 `keep_event_ids` 必须一致；apply 需要精确 plan_id，并要求 `confirm_resolved=true`、`confirm_summary=true`。source 以 event_id 查询重组后的原文。缺失 session 为 404；保护冲突为 409；持久化故障为 500。所有同步工作在阻塞线程执行，提交采用乐观快照检查。

自动化用 fake executor、临时 SQLite 和 TestBackend，覆盖预算、来源保留、过期计划、运行/未知保护、失败回执、重启、撤回、存储事务回滚及客户端兼容，不调用模型。真实验收独立显式启用：

```sh
cargo build --release -p baize-cli -p baize-daemon --bin baize --example continuity_daemon
python3 scripts/compaction_acceptance.py --allow-real-providers \
  --daemon target/release/examples/continuity_daemon \
  --output target/audit/compaction/<new-directory>
```

脚本只在隔离 worktree/data/端口执行。先关闭验收 daemon，在其专用 SQLite 中播种 128 轮合成归档，再重启；这些不是模型完成的 128 轮工作。它验证超预算、审阅压缩、未完成原文及近期修正保留，再执行 3 次真实 Codex → Antigravity → Codex，期间修改 fixture 文件并重启验收 daemon。只按原生最终回答判定要求和口令，核对原 native ID 与摘要回执；最后撤回摘要检查预算保护。用户现有 daemon 和全局配置不被修改。

2026-11-29 基于运行提交 `a31917b28fbb06a1b736eccdef91f6d686bee1cc` 完成真实验收：Codex 0.171.0 / Antigravity 1.5.20，共 3 次原生请求，21 项检查全部通过，另独立核对三轮原生文件读取事件。Baize 输入估算从 476,839 降到 5,366，低于 8,000 输入预算；246 条较旧原文由已审阅摘要覆盖，明确保留的未完成请求和最近四轮原文继续进入上下文。

三轮最终回答均正确返回共享规则前缀、归档研究口令、有效要求、近期纠正和未完成请求标记，未恢复已撤销要求。第三轮在验收 daemon 重启后恢复第一轮 Codex native ID，并实际读取外部更新后的 SENTINEL.txt；两个 provider 的成功回执均分别记录摘要覆盖。原文查询和撤回后的预算保护通过，全局 provider 配置文件摘要前后一致。

最终自动化为 526 项 workspace、535 项 all-targets、7 项 Python 测试通过，fmt、clippy `-D warnings` 和 release 构建通过；新增 15 项 workspace 回归、1 项验收 daemon 参数测试和 3 项 Python fixture 测试。补测先复现了“将旧摘要中的请求改为保留时被旧回执跳过”，修复后验证原文重新进入 pending。另覆盖并发应用只提交一个版本、原生引用替换、存储回滚等。运行后的两项 Rust 改动仅是额外 HTTP 回归，未修改已验收的运行代码。完整摘要见[验收记录](acceptance/compaction-20261129.json)，原始证据保留在 `target/audit/compaction/real-20261129-01/`，命令日志为 `/tmp/baize-long-{tests,all-targets,fmt,clippy,python,release,real}.log`。

2026-11-29 对 PR #18 的后续 review 通过原生 computer use 完整读取 Antigravity 与 ZCode 的最终报告，并展开 ZCode 行内评论。复核修复撤回摘要绕过执行入口保护的问题；另修复 TUI 版本 ID 引号、空/阻塞计划误展示 apply 命令，以及验收脚本漏检暂存、提交或删除文件的假阳性。新增 5 项 Rust、2 项 Python 回归；逐条意见及复核理由见[review 记录](acceptance/compaction-review-20261129.json)。本轮自动化不调用真实 provider，未重跑上述三轮原生接续，原生记录仍仅对应原运行提交。第三轮标记检查验证 Baize/native 组合上下文下的回答，不能独立证明内容只来自原生私有记忆。
