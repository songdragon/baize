# TUI 上下文审阅与压缩工作台

跟踪 [issue #19](https://github.com/songdragon/baize/issues/19)。在原 Baize session 内，Ctrl-K 搜索 **workbench** 打开工作台。四个页面完成来源审阅、保留选择、摘要编辑、预算模拟、确认应用和版本撤回，无需复制来源或计划 ID。原 `/compact`、CLI context 与 HTTP 操作继续可用。

## 键盘流程

| 页面 | 操作 |
|---|---|
| 全部页面 | Tab / Shift-Tab 切换 Sources、Summary、Budget、Versions；Ctrl-R 重新读取范围；Esc 关闭并保留草稿 |
| Sources | ↑↓ 选择回合；Enter 读取完整原文（敏感行脱敏）；←→ 切换该回合的用户/agent 消息；Space 保留或取消保留整个回合 |
| Summary | 直接编辑 Unicode 多行正文；Enter / Alt-Enter / Ctrl-J 换行；Ctrl-A 选择整段，输入或粘贴替换；上下左右、Home/End、删除按字素编辑 |
| Budget | Ctrl-P 选择目标 provider；Enter 只读模拟；当前模拟未阻塞时再次 Enter 审阅应用确认 |
| Versions | ↑↓ 选择版本；Enter 刷新记录；Ctrl-D 审阅所选活动版本的撤回确认 |
| 来源、预算、版本正文 | PgUp / PgDn 或滚轮滚动 |
| 确认页面 | ↑↓ 选择声明，Space 勾选，Enter 提交；Esc 返回。应用需确认“所覆盖请求已解决”和“已审阅来源、摘要充分”；撤回需确认原文恢复及原生记忆边界 |
| 退出 | Ctrl-Q / Ctrl-C 打开退出确认；重复快捷键不会绕过确认，Esc 返回工作台 |

至少 64 × 20 才能编辑、审阅或确认；缩小后展示尺寸提示并阻止隐藏的键盘/粘贴编辑与应用。Summary 的 Ctrl-A 只选择摘要，不操作主输入框或权限。

来源由 daemon 根据真实回合边界分组。最近四轮、失败/未知回合继续保护原文；明确保留任一消息会保留整个所属回合。回合执行成功只是候选条件，是否语义上完成仍由用户确认。候选为本地摘录，可能遗漏细节，不是模型语义摘要。

## 草稿与操作保护

摘要、保留选择和目标 provider 按 workspace/session 独立保存，主 composer 草稿、光标和附件继续保留。关闭或客户端崩溃后，打开原 session 和工作台可恢复审阅草稿；恢复时重新读取计划，不恢复确认勾选或已认可的预算。应用后正文进入持久化版本记录，保留选择继续作为下一次审阅的显式选择展示。

本地草稿文件在首次保存工作台草稿时升级为 v3。v1/v2 仍可读取；老版本客户端不能解释 v3，应显示恢复错误并保留文件。写入沿用原子替换、私有权限和并发冲突保护。保存失败会在工作台显示错误，不声称草稿已落盘。

计划、摘要、保留选择、目标或当前请求变化会使相应预算失效。迟到结果绑定 workspace/session、工作台实例和请求序号，不能覆盖另一会话或新的编辑。明确的过期/拒绝反馈保留草稿；连接中断导致写入结果未知时，先到 Versions 读取真实记录，再 Ctrl-R 获取新计划、重新模拟和确认，不自动重试写入。

工作台中的应用/撤回不提交模型请求。已经确认提交的本地操作会继续执行，关闭窗口后可重开查看版本；关闭 TUI 不结束 daemon 或 provider 执行。撤回恢复未来原文上下文需求，保留成功回执和入口变化保护，不能删除 agent 已见过的内容。

## 预算 API

daemon 宣告 `context_workbench >= 1`，新工作台在旧 daemon 上提交前拒绝，提示重启。已有 `context_compaction >= 1` 的本地命令兼容性检查继续有效。

`POST /sessions/:id/compaction` 新增只读操作：

```json
{"action":"preview","plan_id":"<reviewed-plan>","keep_event_ids":[],"summary":"<edited-summary>","provider_id":"codex","prompt":"<current-draft>"}
```

它使用同一份 workspace、事件、要求与配置快照分别构建 before/after，仅在内存中模拟摘要和 retained pending。返回 `preview_only=true`、`read_only=true`、`simulated=true`，不写事件/session、不推进成功回执。过期范围、无可用计划、不支持的目标、敏感/过长摘要拒绝；存储故障为 500。实际应用仍由原有精确计划和事务保护决定。

估算表示 Baize 文本输入，不含原生 session 已占用空间或图片 token，也不是模型精确窗口。工作台会阻止基于已知超预算模拟应用；CLI/HTTP 仍允许用户明确保存较大摘要，但实际执行的预算保护始终生效。

## 验证

开发前，最新 main `6bdf3e0` 完成 3 次真实 Codex → Antigravity → Codex、21 项检查和三轮独立原生文件读取验证；见[合并版真实接续记录](acceptance/compaction-main-20261129.json)。128 轮历史为合成归档。

工作台单测使用 fake executor、临时 SQLite、TestBackend 和本地草稿缓存。真实 POSIX PTY 验收使用生产 Ratatui/Crossterm `run_with_config` 入口，仅注入隔离 loopback 端口；真实 HTTP/storage 后端使用拒绝 provider 执行的 executor。它验证真实键盘、尺寸变化、崩溃重启、原文、预算、应用、撤回与终端恢复，零模型请求。默认 CLI 配置加载路径保持原样，PTY 不覆盖用户配置。

```sh
cargo build --release -p baize-cli -p baize-tui -p baize-daemon \
  --bin baize --example context_workbench --example context_workbench_daemon
python3 scripts/context_workbench_acceptance.py \
  --tui target/release/examples/context_workbench \
  --daemon target/release/examples/context_workbench_daemon \
  --output target/audit/context-workbench/<new-directory>
```

输出目录保留 result.json、原始 ANSI 和解码屏幕；验收 daemon 和 PTY 均在结束时关闭，已有用户 daemon 和旧审计 worktree 不被修改。

2026-11-29 最终构建验证：555 项 workspace、565 项 all-targets、11 项 Python 通过；fmt、clippy `-D warnings`、release CLI/两个验收入口构建通过。新增 24 项 workspace、1 项 example 和 2 项 Python 回归。release PTY 的 15 项检查全部通过，包含完整原文、保留选择、摘要编辑、SIGKILL 恢复、过期计划、预算目标失效、缩小尺寸保护、双重确认、单次应用、撤回及终端恢复；provider prompt 为 0。记录见[工作台验收摘要](acceptance/context-workbench-20261129.json)，原始证据位于 `target/audit/context-workbench/pty-20261129-04/`。
