# 共享项目配置审阅复核

2026-11-29 通过 computer use 操作 Antigravity、ZCode，读取了两份完整最终报告。审阅固定范围为 `f586c3b..015f4b4`，两个应用只做静态审阅，没有修改源文件、配置或执行测试。以下覆盖报告中的全部正式意见及未确认候选，内容为归纳而非逐字转录。

- Antigravity：Gemini 3.8 Flash Medium，聊天 **Baize PR 16 Code Review**，会话 `181e7a57-9515-488c-8783-bbb7dc08cbd6`。
- ZCode：GLM-5.4 最高，聊天 **基于提交 015f4b4 输出 Review Comments**。保留“变更前确认”，读取代码所需的命令仅逐次批准。

## 正式意见与独立复核

| 意见 | 复核与处置 | 回归证据 |
| --- | --- | --- |
| A1 / Antigravity P1：路径检查与实际打开、替换之间存在目录切换竞争，`.codex` / `.baize` 可被换成外部 symlink | 采纳。修复前三项确定性测试分别复现 apply 覆盖外部配置、restore 覆盖外部配置及 restore 删除外部配置。改用 cap-std 的目录相对操作：持有项目/目标/控制目录句柄，临时文件创建、rename、unlink、锁文件打开都通过句柄；目标读取也限制在项目内，内容与权限从同一文件句柄取得。保留原有 symlink 拒绝及写后复查。仅增加 nofollow 或路径复查不足以保护父目录替换。影响限于进程权限可访问的文件，不认定为提权。 | 三项目录替换测试修复前失败、修复后通过；另覆盖控制目录替换不创建外部锁文件、原子写入失败清理临时文件、原文件字节和权限恢复；目录被换成普通目录时也拒绝把隐藏写入报告为成功。不承诺阻止其他程序直接编辑文件或移动已打开的目录。 |
| A2 / Antigravity P2：native `cwd=/project` 与共享默认值 `/project/.` 被字符串比较误判为不同连接 | 采纳。按 Path 语义比较显式 cwd，避免同一根目录阻断带 native 认证扩展的定义；不把实际不同子目录当作等价连接。 | 修复前得到 blocked；修复后缺省和 `.` 均 in_sync、原文件字节不变；不同子目录仍 blocked。 |
| Z1 / ZCode P2：共享配置省略 env/headers 时生成空 map，`--replace` 丢失 native 凭据 | 采纳。省略字段保持省略；相同连接保留 native env/http_headers。连接变化且原生凭据未在源中明确指定时阻止替换，不把旧凭据转交到新进程或端点。明确提供空 map 仍是需要审阅的替换。未知原生认证扩展及传输变化保护保留。 | 修复前 native TOKEN 被清空。stdio env、HTTP Authorization 均验证省略时字节不变、预览不泄漏值，连接变化被阻止；仅修改策略保留凭据，明确空 map 仍需新计划。 |
| Z2 / ZCode P2：async HTTP handler 直接执行同步文件 I/O，plan/history 持有全局 store 锁 | 采纳最小安全修复。所有配置操作放到 `spawn_blocking`；短暂读取项目/备份路径后，plan/history 文件 I/O 不持有 store 锁，写后计划也移到锁外。apply/restore 保留运行状态检查和写入期间的 store 锁，与 `TurnGuard::begin` 原子互斥。单独释放写入锁会允许 Agent 在配置替换时启动，因此没有照此修改。 | 确定性测试在只读 I/O 入口尝试取得 store 锁，修复前失败、修复后 plan/history 均通过；HTTP 回归继续验证第 125 个会话存在 uncertain turn 时禁止写入，零 executor 调用。**边界：慢文件系统上的写操作仍会阻塞其他 store 访问；消除此限制需要独立的工作区写入租约设计。** |
| Z3 / ZCode P2：apply/restore 全部错误映射为 409，外层 anyhow 文本隐藏底层 I/O 原因 | 采纳。增加可匹配的备份错误：ID 格式错误 400、备份不存在 404、损坏备份或 I/O 故障 500；过期计划、阻止替换、活动回合和后续编辑继续 409。使用完整错误链；配置解析错误继续给脱敏说明，不附原始内容。 | HTTP ServiceExt 覆盖 400/404/409/500；备份路径被普通文件占用返回 500 和 OS 原因且目标不变；损坏备份返回 500，非法 MCP JSON 返回 400，均不回显测试凭据。 |

## 未确认候选的复核

| 候选 | 结论 |
| --- | --- |
| ZCode：inline/dotted TOML 绕过同名检测或产生错误输出 | 未复现绕过或破坏。确认合法 inline table 原先被直接拒绝，是兼容问题；将其转为 toml_edit Table 后沿用冲突检查。回归覆盖两种表示：未授权仍 blocked、替换保留其他 server 和 model、输出可重新解析、恢复原字节。 |
| ZCode：CLI 相对路径或子目录作用域不明确 | 确认新命令发送原始 `.`，由 daemon cwd 解析，会选错项目。改在客户端按调用目录 canonicalize 后发送绝对路径，非法路径在联网前失败。测试覆盖相对、当前、绝对及不存在/普通文件路径。daemon 仍按原有规则选择 Git 根。 |
| ZCode：不同类型的 enabled/disabled 工具列表扩大权限 | 未确认。两类列表均保留；Codex 原生先应用 enabled_tools，再应用 disabled_tools，见[官方 MCP 配置](https://developers.openai.com/codex/mcp/)。补充源 allowlist 与 native denylist 同时存在的回归，验证禁用条目保留；没有以猜测重写策略。 |
| ZCode：工作区别名绕过 active turn，或检查与 provider 启动之间存在空隙 | 注册逻辑先 canonicalize 并选择 Git 根，按 project root 复用 workspace；既有复用测试通过。`TurnGuard::begin` 与配置写入使用同一个 store 锁，因此保留原子边界。未据此新增 workspace/执行架构。 |
| Antigravity：FAT/exFAT 的 Unix 权限模拟导致恢复拒绝 | 缺少该文件系统的实际证据，保留候选。当前实测平台为 macOS arm64 的本机文件系统；不放松权限变更保护来推测兼容。 |
| Antigravity：超大历史下 active-turn 查询性能 | 未提供规模、耗时或可复现退化；不因静态猜测改查询。既有越过会话分页的安全回归继续通过。 |

## 验证与证据范围

审阅前当前基线为 497 项 workspace 测试。新增 14 项回归；目录替换三项、cwd、凭据清空和只读全局锁共六项在对应修复前观察到失败。其余回归验证错误分类、合法 TOML、凭据/策略保留、客户端路径和写入清理。自动化没有调用模型。

- `cargo test --workspace`：511 通过，0 失败。
- `cargo test --workspace --all-targets`：519 通过，0 失败。
- `cargo fmt --all -- --check`：通过。
- `cargo clippy --workspace --all-targets -- -D warnings`：通过，0 警告。
- `python3 -m unittest discover -s scripts -p 'test_*acceptance.py' -v`：4 通过。
- `cargo build --release -p baize-cli -p baize-daemon --bin baize --example continuity_daemon`：通过。
- 发布版隔离验收 13 项通过：真实 HTTP 计划/应用/备份查询/恢复、过期计划和后续编辑保护、错误码、凭据保护，以及 CLI help 和非法路径本地拒绝。独立 Git fixture、data、端口，零 provider prompt；不表示原生 Agent 往返或完整 CLI 网络路径的验收。

首轮发布版 fixture 放在 Baize 仓库内但未初始化独立 Git 根，因此按产品现有规则选择了 Baize 根，停在只读计划断言；没有应用配置。补独立 Git 根后通过，原始失败记录保留在 `target/audit/shared-config/review-20261129/`，通过记录在 `target/audit/shared-config/review-20261129-03/`。并行运行 workspace/all-targets 时，已有 `handle_paste_attaches_image_paths` 测试出现临时文件 NotFound；该测试按毫秒命名，存在跨进程竞争。停止并行后完整串行 all-targets 重跑通过，未改动无关 TUI 实现，失败日志保留为 `/tmp/baize-shared-review-all-targets-concurrent-failed.log`。命令日志为 `/tmp/baize-shared-review-{workspace,all-targets,fmt,clippy,python,release}.log`。

审阅修复阶段未重跑真实 Codex → Antigravity → Codex，也未重复 TUI PTY；该阶段的自动化与发布版摘要见[审阅阶段记录](acceptance/shared-project-config-review-20261129.json)。随后按用户要求，基于修复提交 `002f96c` 完成新的 3 轮/19 项原生验收，独立检查三个最终回复前缀、两入口读取同份 skill 的事件、3 枚实际 MCP nonce 和返回 Codex 的原 native ID，全部通过；511 项 workspace、519 项 all-targets、4 项 Python、fmt、clippy 和 release 也重新通过。新结果见[原生验收记录](acceptance/shared-project-config-20261129.json)，不再仅引用 2026-11-26 的原生结果。10 项 TUI PTY 仍是历史证据，生产 daemon 未重启。
