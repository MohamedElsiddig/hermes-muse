# Hermes Muse — 开发约定（v2）

本文件是所有开发 agent 的统一工程语言。开发前先读完；**只读本文件也必须能不犯架构错**。
权威顺序：本文件 > 代码里的单一事实表（`kernel/store/machines.py` 的 `MACHINES`、`kernel/packets.py` 的 `SCHEMAS`/`JOBS`、`install.py` 的 `JOBS`、`surface.py` 的 `MAIN`/`JOB_ACTIONS`、`host/probe.py` 的 `PROBES`）> `docs/`。例外：`docs/DESIGN.md` 的“Feature mechanics”一节（§M1–§M53）是 0.9.8 从本文件第 2.3 节原样移过去的机制原文，与本文件同级、同样约束；第 2.3 节为每一块保留一句规则摘要并注明“详见 DESIGN.md §Mn”。
本文件写的是 v2 的目标状态。代码与目标不一致之处列在第 7 节，**第 7 节里的内容不是规范**。面向用户和维护者的公开设计见 [docs/DESIGN.md](docs/DESIGN.md)，接口见代码生成的 [interface.md](skills/companion/references/interface.md)，验收见 [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md)，切换与回滚见 [docs/CUTOVER.md](docs/CUTOVER.md)，升级说明见 [CHANGELOG.md](CHANGELOG.md)。

---

## 1. 项目是什么

Hermes Muse 是一个独立的 Hermes 插件（standalone plugin，MIT）。它把 Hermes 已有的会话、cron、投递、委派和原生 memory 组装成一个长期伴随助手，装进当前 profile：
- 记住用户接受的工作（Goal）和短期兴趣（Interest/Idea）；
- 按证据主动提醒（Notice），并做到不重复、守静默时段和每日预算；
- 夜间对目标做复盘、做对话复盘、写反思；
- 生成静默的个性化 Feed；
- 按用户写的规则把事件交给执行者，记分派账本，只把要拍板的决定和值得知道的结果告诉用户。

使用对象是任何用 Hermes 的个人用户，它不依赖特定的模型、memory provider、笔记应用或消息平台。v2 要解决的是 0.3.x 的结构性问题，做法是“确定性内核 + 薄判断层”：
- 记账交给代码：水位、去重、状态机与 TTL、投递对账，都不再交给模型；
- 宿主耦合收进唯一适配层，并用语义 probe 自检；
- 健康检查独立运行，失败不再静默；
- 契约只维护一份，由代码生成。

**非目标**（不要做，也不要“顺手”加）：
- 修改 Hermes 核心，或依赖 Hermes 的私有行为却不经过 `hermes_muse/host/`；
- 替代长期 memory 服务。原生 `memories/USER.md`、`MEMORY.md` 和 SOUL 归用户和 Hermes 所有；
- 自带数据源连接器。外部来源（邮件、日历等）只由模型用用户已授权的工具读，Muse 只接收 `observe` 上报的条目；
- 写外部来源（回复邮件、标记已读、改事件）；
- 通用操作审计、模型自评完成度、模型自拟 request_id 或幂等账本，这些在 v2 中已被删除；
- 跨 profile 互相读写或监控；
- 遥测、自更新、强制 provider、功能开关式的“选装”；
- 浏览器暂停/恢复、手机/设备服务；
- 即时推送对话复盘结果（只进入 nightly 摘要和简报）。

## 2. 业务模型

### 2.1 实体与状态机（单一事实表：`kernel/store/machines.py`）

所有运营状态都是 Store v2 的 `entity`。状态分为两类（定义见第 4 节）：
- **计时状态**：`Machine.ttl` 的键，必须有 `deadline`；
- **不计时状态**：不在 `ttl` 中，没有 deadline，但可能仍有出边。

计时状态到期后有两种处理：exit 不为空的，由 `Store.tick()` 迁到 exit；exit 为“—”的，由所属模块处理。

| kind | 状态（→ 表示允许的迁移） | natural_key（代码派生） | 计时状态：TTL → exit | 写入方（都在 `kernel/`） |
|---|---|---|---|---|
| `signal` | `new → disposed / parked`；`parked → disposed` | `<session_id>:<message_id>`（`keys.signal_key`） | `new`：72h 或 attempts≥3 → `parked` | `intake.capture/dispose`；`records.forget`；`packets.close`（payload `proposed_at`） |
| `goal` | `active ↔ waiting → done / cancelled`；`done/cancelled → active` | goal slug | `active`/`waiting`：deadline 即 next_check（触碰后 +1d；nightly 评估后 +1d−6h，次晚必到期），exit —（由 nightly 和 `goals.fade` 处理） | `goals`。**事实源是 GOAL.md**；权限见第 2.2 节；GOAL.md 头部可带仅用户可设的 `research` 轨道元数据（存在时由 `goals.exempt` 免除淡出；无 Store 迁移，镜像 payload 不变） |
| `notice` | `drafted ↔ scheduled → sending → sent / failed / unknown`；`unknown → sent / failed / closed_unknown`；`failed → scheduled`（仅 v2 的 `run_failed`，最多 2 次，退避 10/30 分钟，同一 `delivery_key`）；`drafted/scheduled → withdrawn / expired / superseded` | notice key：`src:<上游ID>`、`weak:<标题+日>`、`commitment:<id>:<due_at>`（承诺提醒）、`annual_date:<id>:<occurrence_year>:<lead>`（年日提醒）、`brief:<local_day>`（每日简报，即 Briefing 的 morning 槽）、`briefing:<local_day>:<midday|evening>`（其余槽）、`briefing:now:<epoch>`（Brief me now）、`suggestion:<id>`（软承诺/项目确认）、`research:<slug>:<int(due_at)>`（项目研究简报）、`win:<ref>:<ISO 周>`（小胜利，`keys.win_notice_key`）、`learned:<YYYY-MM>`（每月“What I've learned”，`keys.learned_notice_key`），淡出询问的 `goal:<id>:fade:<episode>:<attempt>`，或夜间维护的目标询问 `goal:<id>:maint-complete:<activity_at>`、`goal:<id>:deadline:<int(deadline)>`（`keys.goal_maintenance_notice_key`；从未送达的重问加后缀 `:<attempt>`，最多 3 次）；同一事件的其他来源 key 记在 payload `keys`（别名，`notifier.alias`） | drafted/scheduled：到 expires（默认 3 天，重试的 `scheduled` 为 `RETRY_TTL` 1 天）→ `expired`；`sending` 2h → `unknown`；`unknown` 48h → `closed_unknown` | `notifier`（认领为 `sending` 只在 muse-deliver run 里由 `notifier.claim` 做，回执由 `reconcile`/`notifier.apply` 推进；`failed→scheduled` 的重试在同一个事务里记失败和重试）；`goals.fade`；`kernel/maintenance.py`（目标询问，经 `notifier.draft`；`goals.unflag` 在目标有新活动或关闭时撤回未发的询问并清旗标）；`commitments.due`（承诺到期提醒）；`dates.due`（年日提醒）；`brief.due`（每日简报）；`suggestions.due`（软承诺/项目确认）；`kernel/research.py`（项目研究简报，经 research packet handler；brief Notice 的 payload 带 `attachment`）；`records.feedback`；`packets.feed_result`（带 `interest_id`，兴趣不再 active 时由代码撤回，reason `interest_closed`）；评分的降噪计数在 meta.notice_feedback（30 天窗口，按 notice category，代码 topic 豁免） |
| `assignment` | `running ↔ waiting → done / failed / stalled / stopped / lost`；`stalled/lost → running / done / failed / stopped` | `goal:<slug>:a:<n>`（`keys.assignment_key`；重试是新的 n） | `running`：deadline = min(预计结束, 上次检查 + 2h)，exit —（patrol 检查；连续 3 个 packet 未作答 → `lost`，由 `assignments.sweep` 处理，Health 报）；`waiting`：3 天 → `stalled` | `assignments.open/record/report/forward/sweep` |
| `watch` | `active → stopped / expired` | `goal:<id>:watch:<n>`（`goals.watch_slot`） | `active`：到 expires，或 30 天（goal 仍开放时自动续期）→ `expired` | `goals.add_watch/stop_watch/watches` |
| `interest` / `idea` | `active → expired / stopped`；`expired → stopped`；可回到 `active` | title key（`keys.title_key`）；复盘产生的 idea 用 `review:<ref>` | `active`：14 天或 expires → `expired` | `records.remember/feedback/forget`；`review.record`；`packets.feed_result`（interest payload `checked_at`） |
| `feed` | `published → deleted` | 来源 key 集合的摘要 | 无 | `packets.feed_result`；`records.mark_feed/delete_feed` |
| `source` | `ok / limited / failing / unavailable` 任意互转 | `source_id`（`<kind>:<account>`，`keys.SOURCE_ID`）；迁移来的 0.3.x `source-<hex>` 只是历史：不到期、不计入 Health | 无 | 只有 `sources.record`（经 `observe`）：同一 limitation_code 连续 5 次 → `limited`；error → `failing`，连续 3 次置 `health`；Health 另报自本轮首次失败起已失败 30h 的来源 |
| `finding` | `open → resolved / dismissed` | `review:<session>:<message>` | `open`：14 天 → `dismissed` | `review.record`（payload 带 `evidence`）；`review.sweep`（同指纹的旧 `open` 副本置为 `dismissed`，reason `superseded`，payload `superseded_by`）；`records.feedback` |
| `candidate` | `logged → expired` | `cand:<packet_id>:<ref>`（`keys.candidate_key`） | `logged`：30 天 → `expired` | `packets.observe`（仅被省略的重复条目，`verdict=duplicate`）；`packets.submit`（成功处理的 patrol `observed`/`notice` 条目，可选 `skip` 原因 `why`）；`journal.sweep`（tick 步骤 `journal`：清空 `expired` 条目的文本字段，保留 `verdict`/`do`/`at`/`origin`） |
| `decision` | `logged → expired` | `dec:<stage>:<sha256(stage\|notice id\|reason\|本地日)[:24]>`（`keys.decision_key`） | `logged`：90 天 → `expired` | `candidates.record_decision`（记哪些见第 2.3 节“决定日志”；同一阶段、通知、原因每天一条；只存 ID、枚举和数字，不存正文） |
| `commitment` | `open → done / dropped / expired`；`done/dropped → open` 只给撤销（v0.9.8）：仅 `followups.reopen`（reason `undo`，`payload.undo.at` 起 10 分钟内，遗忘过的行不行），其他写入方不得使用 | `commit:<sha256(signal_ref\|规范化 what)[:24]>`（`keys.commitment_key`） | `open`：到 deadline（有 `due_at` 时 `due_at + 7d`，否则 `created + 14d`；系列为下一次发生 + 7d）→ `expired` | `commitments.add/update/close/due/rollover`（intake 经 `intake.dispose`；主会话 `commitment_create`）；`records.forget/feedback`。payload 可选附加（v0.8，决定 D35，普通行没有）：`prepare`（用户原话的指令，脱敏 ≤500）、`output`（`answer`/`file`/`draft`，需 `prepare`）、`repeat`（`{every, n?, weekday, day, at}`，用户只给 `every` 与 `every_days`，其余由代码从首个 `due_at` 派生）、`occurrence`/`occurrences`、`origin: chat`（`commitment_create` 建的行）。**系列是一行**：`done` 推进到下一次发生（`commitments.advance`，行保持 `open`，撤回旧一次未投递的通知；尚未到点的一次不推进），`dropped` 结束系列，只改 `due_at` 只移动当前这一次；tick 步骤 `commitments` 的 `rollover` 在下一次到点后推进已提醒的系列（`GRACE` 12h 内的最近一次照常提醒，更晚则跳到下一个未来的一次，从不补发）；每次发生有自己的 notice key `commitment:<id>:<due_at>`。**间隔复习**（F12，v0.9.8）：`repeat.every=spaced`（`commitments.REPEATS`，用户逐条要求，无开关），`repeat.step` 由代码从 0 起算，间隔 `commitments.SPACED=(1,3,7,21)` 天；`done` 进入下一步并从标记那天起算下一个间隔（撤销恢复 `repeat`），最后一步之后的 `done` 把系列置 `done`；无人回应时 `rollover` 保持步数、按同一间隔再问、从不补发或推进；“忘了”＝`commitment_update(repeat=spaced, due_at=…)` 从第 0 步重新开始。**准点准备**（v0.8.1）：带 `prepare` 的行记 payload `prep`（`{due, state, at, tries, offered_at?, outcome?, why?, notice?}`，`state` 为 `requested → offered → ready`，终态 `done`/`fallback`；通知 payload 的 `prep.state` 另有 `skipped`，`why: edited`，见流程 2 的“编辑后不等准备”）与 `prep_fails`（连续回退数）：到点前 `PREP_LEAD`（20 分钟）请求一次准备 run（更近才建的行立即请求；系列同样提前推进，`rollover`），早到的答复存为 `ready`、扣到 `due_at` 才起草；等待上限：`timed` 在没有 packet offer 过时到 due 为止（回退原因 `not_started`），offer 过则 due+120s（`PREP_ON_TIME_GRACE`，`timeout`）；首次见到时已到点的 timed 行立即回退，到点后不再首次 offer（已 offer 过的可在 due+120s 前按 `PREP_TRIES` 再 offer）；否则 offer 后 20 分钟（`PREP_TIMEOUT`），尚未 offer 时请求后 60 分钟（`PREP_QUEUE`），到时回退；每个本地日最多 `PREP_DAILY`（12）次（`meta.prep_counts`）；改措辞或时间、遗忘都清掉 `prep`（见流程 2“准点准备的提醒”） |
| `open_loop` | `open ↔ snoozed → resolved / dropped`，可重开 | `loop:<sha256(signal_ref\|规范化 what)[:24]>`（`keys.loop_key`） | `open`：code 设 deadline（`check_at`/`due_at` + 14d）→ `dropped`；`snoozed`：唤醒时间 → `open` | `loops.add/close/snooze/reopen/edit/due`（intake 经 `intake.dispose`）；`records.forget/feedback` |
| `annual_date` | `active → removed`；`removed → active` 只给撤销（v0.9.8，同 commitment：仅 `followups.reopen`，10 分钟内） | `annual:<sha256(规范化 label\|month\|day\|kind)[:24]>`（`keys.annual_date_key`） | 无（不计时，永不自动过期） | `dates.add/due`（intake 经 `intake.dispose`）；`records.forget/feedback` |
| `claim` | `active → superseded / retracted`；`superseded → active / retracted`；`retracted → active` | `claim:<sha256(规范化 subject\|predicate\|value)[:24]>`（`keys.claim_key`） | 无（不计时；非 `user_stated` 的带 payload `stale_after`，由 tick 步骤 `claims` 置 `retracted`） | `claims.assert_`（intake 经 `intake.dispose`；nightly 维护经 `maintenance.consolidate`）；`claims.expire`；`records.forget` |
| `opportunity` | `open → accepted / dismissed / expired`（终态） | `opp:<sha256(trigger\|规范化 subject)[:24]>`（`keys.opportunity_key`；永久唯一） | `open`：30 天 → `expired` | `opportunities.mine/decide`（nightly 经 packet handler）；`records.feedback`（useful→accepted，not_useful/stop→dismissed）；`records.forget`；`packets.submit` |
| `suggestion` | `pending → accepted / dismissed / expired`（终态） | `suggest:commitment:<sha256(signal_ref)[:24]>`（`keys.suggestion_key`，每个信号一条）；`suggest:project:<sha256(规范化 name)[:24]>`（每个名字永久一条）；习惯提议 `suggest:routine:<sha256(pattern)[:24]>`（1.0.20，`routines.pattern`：`repeat|<规范化 what>|<every>|<n>` 或 `hour|<h>`，每个模式永久一条，答 no 或遗忘后不再问）；邮件里发现的订阅 `suggest:subscription:<sha256("email:"+规范化 name)[:24]>`（`keys.subscription_suggestion_key`，**每个服务名永久只问一次**，无论答案；规范化 name 只留小写字母数字） | `pending`：7 天 → `expired` | `suggestions.add/accept/dismiss/due`（intake 经 `intake.dispose`）；`routines.tick/accept/dismissed/reset`（1.0.20，kind `routine`；`records.forget` 一条承诺时带走由它而来的待答习惯提议）；`suggestions.from_mail/tracked`（1.0.5：patrol 的 `observe` 经 `packets.observe` 在同一事务里调 `from_mail`；`subscriptions.add`（chat、Dashboard、导入）调 `tracked` 把同名的邮件建议置 `accepted`）；`records.feedback`（useful→accept，not_useful/stop→dismiss；邮件建议没有价格时 useful 报 `invalid_argument`：要先问用户金额）；`records.forget` |
| `dated`（v0.9.8，F9/F10，`travel`/`renewals` 关闭时不产生） | `upcoming → done / dismissed / expired` | `dated:<sha256(source_id\|upstream_id\|type)[:24]>`（`keys.dated_key`；再来一封同一预订的邮件只改 `at`，tombstone 拒绝重建） | `upcoming`：code 设 deadline = `at + 1d` → `expired`；结束 30 天后 `retention` 清除 | `dated.observed`（patrol 的 observe）、`dated.tick`、`dated.act/undo`；`records.forget`（清空标题和 upstream id、packet 副本，写 tombstone，清空由它起草的通知）；提醒走现有代码 topic `muse-dates`，key `keys.dated_notice_key`（`dated:<id>:<lead>:<int(at)>`，lead 为 `<天数>d` 或 `t`）。Done/Drop 只在行上记 `payload.handled={verb, at}`（行仍是 `upcoming`，撤回未发提醒），超过 `followups.UNDO` 后由 tick 置 `done`/`dismissed`（这两个是无出边的结束态，所以 Undo 只清掉标记） |
| `subscription`（1.0.3，`subscriptions` 默认开；关闭时不提议、不提醒） | `active ↔ paused → cancelled`；`cancelled → active` | `sub:<sha256(规范化 name\|currency\|"count unit")[:24]>`（`keys.subscription_key`；同键再添加返回已有行，遗忘后只有用户更晚的新说法才复活） | 无（不计时，没有 deadline，永不自动过期）。payload 是一条规则（`name`、整数 `amount_minor`、`currency`、`interval_count`/`interval_unit`、`anchor`/`anchor_day`、可选 `category`/`color`/`payment_label`/`notes`/`auto_renew`/`heads_up_days`、`source`）；每次续订、Remaining/Due/Paid、月均和未来 12 个月都由纯函数从 `anchor` 算出，从不累加、不用浮点、不跨币种换算 | `subscriptions.add/update/set_state/tick`（chat 经 `muse_manage` 的 `subscription_create`/`subscription_update`，只有 `user`，且 `quote` 必须是用户原话并含金额；Dashboard CSV 导入；接受 `suggestion` kind `subscription`）；`records.forget`（tombstone、清空文字和金额、取消并撤回未发提醒；同时在 `keys.subscription_suggestion_key(name)` 上写 tombstone，邮件建议不会重建它）。提醒走代码 topic `muse-subscriptions`（类别 `subscription`），key `subscription:<id>:<YYYY-MM-DD>:<lead>`（`keys.subscription_notice_key`），只在精确提前天数当天（默认 7 和 1）起草，当天末过期，从不补发；被 active 订阅覆盖的 `dated` 续订/试用行不再列出（F10 去重）；早间 Briefing 的 `Renewals:` 行取接下来 3 天内的续订；`suggestion` 的 kind `subscription` 来自 intake 的 `subscription` 对象（key `suggest:subscription:<sha256(signal_ref)[:24]>`，轮内已提议过的消息跳过），或 1.0.5 起来自 patrol 读邮件（`source: email`，payload 含 `name`、`interval_count`/`interval_unit`、`next_date`，**可带 `amount_minor`/`currency` 作为邮件里读到的价格提议**，没有 `quote`/`signal_ref`；用户说 yes 才成为订阅的金额；`dated` 行与 `covers` 的规则不变） |
| `memory_receipt` | `pending_notice → noticed`；`noticed → pending_notice` | `tool_call_id` | `pending_notice`：24h → `noticed` | `receipts.record/due`；只记 failed/staged，staged 一天后再提示一次 |
| `edition` | `pending → evaluating → evaluated → delivered / silent / skipped_missed`（后三个为终态；`evaluating`/`evaluated` 只在偏好 `edition_editor: on` 时出现，可提前到终态） | `edition:<本地日>:<morning\|afternoon\|evening>:<tz_id>`（`keys.edition_key`；无 IANA 名时 tz_id 为 `fixed:<偏移秒>`） | `pending`/`evaluating`/`evaluated`：窗口结束 + 60 分钟 → `skipped_missed` | `editions.tick`（建行、窗口结束且没有通知在等时置 `silent`）；`notifier.claim` 经 `editions.use` 置 `delivered`；`notifier.claim` 是唯一读 `evaluated` 的地方；payload 只在 editor 开启时记候选 ID、裁决、保留顺序和回退原因 |
| `lookback` | `armed → ready → done / silent`；`armed/ready → superseded / expired` | `lookback:<sha256(session_id\|last_message_id)[:24]>`（`keys.lookback_key`） | `armed`：最后一条消息 + 50 分钟 → `expired`；`ready`：60 分钟 → `expired` | `lookback.tick`（建槽、换代、就绪）；`lookback.submit`（patrol 的 verdict）；`lookback.forget`；payload 只有 ID 和时间 |
| `detector` | `active → stopped / expired`；`stopped/expired → active`（重新布防） | `detector:<type>:<sha256(target)[:24]>`（`keys.detector_key`；推送为 `detector:push:<…source\|route>`） | `active`：deadline = 下次检查（推送为到期时间），exit —（tick 步骤 `detectors`；Health `detectors`） | `detectors.ensure/create/stop/push`（payload 含 `spec`、快照、`watermark:{at,key}`、`seen_keys≤200`、待处理 `fires≤2`） |
| `packet` | `issued → submitted / expired` | `<job>:<周期序号>`；drain job（intake、nightly、feed、research）第 1 批起加 `:<批次>` | `issued`：租约（patrol 等于 job 周期；drain job 为 min(周期, 2h)，intake 即 1h）→ `expired` | `packets.build/submit/close`（run 结束时：issued → `expired`；失败 run 的 submitted 批次标记 `released`） |
| `run` | `running → ok / degraded / failed / abandoned` | 宿主 execution ID | `running`：2h，exit —（由 `runs.check` 依据宿主终态决定） | `runs.start/check`；结果来自宿主执行状态和 packet 处置情况，**不来自模型自评** |
| `tombstone` | `forgotten`（终态） | 被遗忘对象的 natural_key | 无 | `records.forget`；之后的旧证据不得重建该对象 |

保留（retention，D23，`kernel/retention.py`，tick 步骤 `retention`，只在完整 tick 里、最多每小时一次，`meta.retention={at, removed, blanked}`）：已结束的行在结束 90 天后离开 Store，让 tick 和投递不随月份变慢。**删除**（`Store.purge`，只收不计时状态，连同其事件）：`packet`（`submitted`/`expired`，读者：Health 的 3–7 天窗口、周期批次、why/trace 的来源包——缺失时只显示为空）、`run`（`ok`/`degraded`/`failed`/`abandoned`，读者：断路器 24h、Health、funnel 的 4 天重算）、`candidate`（`expired`，读者：opportunities 的 30 天窗口、why.trace）、`edition`（三个终态，读者：今天和近 7 天）、`lookback`（四个终态，读者：当天）、`decision`（`expired` 即其自身 90 天结束，读者：why/trace、`decisions_of`）。**抹文字、保留行**：`withdrawn`/`expired` 的 notice 超过 90 天后文字类字段置空（`recheck.TEXTLESS`，payload `retired: true`；id、状态、键、决定、评分保留）。**从不动**：goal、claim、commitment、annual_date、subscription、open_loop、tombstone、source、signal、finding、opportunity、suggestion、`sent`/`superseded`/`failed`/`closed_unknown` 的 notice，以及任何未结束的行（issued 的 packet、running 的 run）。每次只处理自上次运行以来新到期的窗口；首次（升级后）处理全部已过期的。`GET /funnel?days>90` 的 runs、packets、candidates 取自每日汇总（`from_daily`），因为这些行已被保留策略删除。首次运行按每 500 行一个事务分块。Health `retention`（low）：完整 tick 在跑但该步骤 3 天没跑。

去重规则：
- `Store.create()` 遇到同一个 id，或命中该 machine 的 `dedupe` 规则时，返回已有记录（`existing=True`），不报错。
- **`dedupe` 的默认值 `(ANY, ANY)` 表示同一 kind 内的 natural_key 永久唯一**，不能靠同一个 natural_key 重建实体。需要“再来一次”的实体，必须把代次放进 natural_key（如淡出询问的 `attempt`、watch 的 `n`），或者显式传入 dedupe 窗口。
- Notice 的强键：7 天内只要已有 `drafted/scheduled/sending/sent` 记录，就返回该记录。弱键只和未发送的记录去重。
- 同一个 key 想生成新 Notice（generation+1），只能用 `supersede`，并附带新的 observed 证据。
- `claim` 按规范化的 subject+predicate+value 永久唯一：再说一遍是同一条（被替换过则复活）；遗忘后只有用户更晚的新说法能复活它；同一证据重放不新增、不复活非 `user_stated` 的主张。
- `commitment` 每个信号最多一条：同一 natural_key 重放返回已有记录；同一 `signal_ref` 的另一条承诺报错；被遗忘后的 tombstone 拒绝旧证据重建。
- `open_loop`（K13-T29，`kernel/loops.py`，每个本地日最多提醒 3 条，其余等到次日）每条消息最多一条、同一措辞（规范化 `what`）的活跃环只留一条。归属：明确承诺/“提醒我”归 `commitment`，含糊意愿和项目归 `suggestion`，生日/续期归 `annual_date`；同一消息或同一措辞已被 commitment、pending suggestion、年日或开放目标持有时不建环（已建的到期时也不提醒）；另一条消息里换了说法的重复识别不出来；look-back 在 `context.open_loops` 里看到它们、不重复提；T18 detector 不读这个 kind。
- `annual_date` 每个信号最多一条：规范化后的 `label`+月+日+`kind` 决定键，重复提及返回已有记录（已 `removed` 的仍返回该记录并保持 `removed`）；同一 `signal_ref` 的另一条年日报错；被遗忘后的 tombstone 拒绝旧证据重建。
- `opportunity` 每个 trigger + 规范化 subject 永久唯一（`(ANY, ANY)`）：`opportunities.mine` 跳过已有任意状态 opportunity 或 tombstone 的组；重复 `decide` 返回已有记录；遗忘后的 tombstone 拒绝重建。
- `suggestion` 每个信号（commitment）或规范化名字（project）永久唯一（`(ANY, ANY)`）：同一 natural_key 重放返回已有记录；project 被 dismissed 后不再询问；被遗忘后的 tombstone 拒绝重建；待处理（pending）最多 3 条，超出时 `add` 静默跳过。

### 2.2 授权模型（可检验规则）

1. **调用方只有一个分类函数**：`host.sessions.caller()`（经 `HostAdapter.caller(session_id, **host_kwargs)` 调用）返回 `user | cron | child | automation | group | other`。工具和 hooks 都用它，Signal 捕获用同一份 `USER_SOURCES`。三类事实都取宿主给出的语义，各自独立判定：
   - **自动化**：显式委派调用上下文是 `child`；cron 会话是 `cron`；宿主注入用户会话的轮次（cron 输出、后台进程完成、委派结果）是 `automation`，依据是该轮用户消息上宿主盖的 machinery `display_kind`（`gateway.response_filters.is_machinery_display_kind`；宿主盖章之前存下的行看生产者前缀 `sessions.BACKGROUND`，`sessions.machinery`）。LLM hook 取宿主传入的 `conversation_history` 里本轮的用户消息，工具调用读该会话最新的用户行（Hermes 在本轮第一次模型调用前落库）；
   - **群聊**：本轮的 chat type 是群聊（含 `thread`）即 `group`。会话行的 chat type 是群聊或 `thread`（如 Discord 讨论串），或 `origin_json` 带 `shared_session`（Slack 群组私信、多于两人的 Matrix 私信，chat type 仍是 `dm`）的，都按群聊处理：唯一的谓词 `sessions.private_user` 整体排除，不读、不授权，调用方不会是 `user`。平台上只有用户一人的私信是 `dm`（带不带 thread id 都算），CLI、TUI 和 Bot Chat 不受影响；
   - **用户本人的私聊**：会话行存在时，**存储的私聊生产者（`user_source_of`）决定**；本轮的界面（宿主 `platform` kwarg，否则 `hermes_cli.plugin_session.session_surface()`：LOCAL 轮次取启动策略的客户端，聊天取平台；进程内 TUI 只绑定 session source）只能收紧，不能放宽。传输名 `local` 不是界面，不参与授权；LOCAL 的标签与客户端对照取宿主的 `gateway.session_policy.SURFACES`/`STORED_AS_LOCAL`（`sessions.local_surfaces`）；
   - 没有会话行时，只认宿主本次调用传入的 `platform` kwarg，单独的环境变量不算证据；
   - 不在 `USER_SOURCES` 里（含空值、未分类值）一律是 `other`；群聊是 `group`；显式委派调用上下文是 `child`，存储的父会话不改变压缩或 `/branch` 用户会话的授权。
   - 隐藏会话是 `other`，只有 Hermes 的规范 Bot Chat 例外（`sessions.BOT_CHAT`：生来隐藏，靠确切标题识别，它就是主会话）；
   - 只有 `user` 构成授权，也只有 `user` 的轮次会收到注入。CLI/TUI 靠存储的 `sessions.source`（`cli`、`tui`）识别。
   - 拒绝 `other` 时报错为 `sessions.UNRECOGNIZED`，Health 的 `main_session` 在主会话的工具结果里找它。
   - `/muse` 斜杠命令用同一套私聊用户规则：`HostAdapter.command_caller()`（`host.sessions.command_caller`）按宿主传入的 source/platform 与会话行分类；共享/群聊会话（含 `shared_session` 和非 `dm` 的 chat_type）、bot、畸形 source、cron、未知平台和没有会话行的 `local` 一律拒绝，只有 `user` 可以评分，失败关闭。
2. **`user`（私聊主会话）**：可以使用 `muse_manage` 的全部 20 个动作。Goal 的状态只能在这里修改，唯一例外是 Dashboard 的“取消目标”“标记完成”及其撤销（决定 D47、D48。D48 在 D47 之上加 `POST /goals/{id}/done`，请求体 `{"evidence": 1–500 字}`，调用 `goals.done_here`，即聊天 `goal_update(status=done, evidence)` 走的 `goals.update(by="user", only_from=OPEN)`，证据规则不变，空证据 400 `field=evidence`；已 `done` 返回 `unchanged`，`cancelled` 409；撤销记号 `meta.goal_undo` 带 `to`（`cancelled`|`done`），`reopen` 两者都接受，条件同 D47。D47：带宿主令牌的 `POST /goals/{id}/cancel` 与 `POST /goals/{id}/reopen`，宿主令牌即用户授权，与 Dashboard 的承诺 close/update 同理；两者只调用 `goals.cancel_here`/`goals.reopen_here`，即聊天 `goal_update(status=cancelled|active)` 走的 `goals.update(by="user")`，所有副作用由既有代码与 tick 完成；`reopen` 只在这次 Dashboard 取消后 `goals.UNDO`（600 秒，同 `followups.UNDO`）内且 GOAL.md 此后没有被写过时成功，否则 409“reopen it in chat”，聊天里随时仍可重开；记号在 `meta.goal_undo`；`done` 任何时候都须证据）；UI 可编辑的偏好字段（`surface.PREFERENCES_UI`）也可经 Dashboard 带宿主令牌的 `PUT /preferences` 修改（chat-only 字段仍只能在主会话改）；例外只有规则建的目标（`goals.create(by="rule")`）：用户写的规则构成授权，分派 `done` 带证据后由代码置 `done`。`status=done` 必须带 `evidence`（链接、提交、文件路径或一句可核对的观测），由代码校验。`goal_create`/`goal_update` 的 `research` 对象（`weekday` 0–6 周一=0 或 `every_days` 1–30，二选一；`hour` 0–23 默认 9；`run_now=true` 把 `next_at` 设为 now 而不改节奏；`null` 停止轨道且目标保留）也只能由 `user` 设置，由代码按 `kernel/research.py` 校验并规范化进 GOAL.md 头部元数据（含 `next_at`/`last_at`/`last_due`/`runs`/`tried_at`；无 Store 迁移，镜像 payload 不变）；`feedback` 的 `value=answered`（记录用户对已送达询问的回答，`choice` 和/或 `note`；对带 `offer_items` 的已送达 notice 它只收 `choice`=某个标签，即做出或移动该提醒，1.0.21）也只能由 `user` 记录；`feedback(value=stop)` 可停止 interest/idea、丢弃 commitment 或移除 annual_date 并撤回其未投递通知；`feedback` 对 opportunity 的 `useful` 置 `accepted`，`not_useful`/`stop` 置 `dismissed`；`feedback(kind=suggestion)` 的 `useful` 接受建议（commitment 建承诺，project 建目标；1.0.5 起邮件发现的订阅建议按提议价格建订阅，没有价格时 `invalid_argument` 并说明要先问用户金额），`not_useful`/`stop` 永久 dismiss，`answered` 或其他值被拒绝；`subscription_create`/`subscription_update`（1.0.3）只能由 `user` 调用（不在 `surface.AUTOMATION`）：`subscription_create` 与带 `amount` 的 `subscription_update` 必须带 `quote`，即用户本人的话，出现在本轮实时消息或 10 分钟内被提议过（提醒或订阅提议，`companion.offered`）的那条消息里，且金额作为价格出现在 `quote` 中（`subscriptions.amount_in`：紧挨货币符号/代码，或后跟周期词；整数的几号或次数不算，`12,99` 读作 12.99），否则 `invalid_argument` 点名 `quote`/`amount`（1.0.11 例外：仅 `subscription_create` 在图片提议之后可带恰为 `image` 的 `quote`，条件同 `commitment_create` 的图片例外——用户自己发的图片、图片标记过的那条消息、同会话 10 分钟内；此时不存 quote，价格和日期是模型读到并经用户确认的内容；`subscription_update` 不适用，邮件里读到的价格仍不可存），宿主注入的轮次为 `permission_denied`；`read(kind=subscription)`、其 id 的 `trace` 与 `forget(kind=subscription)` 同样只有 `user`；`commitment_create`（v0.8，决定 D35）只能由 `user` 调用（不在 `surface.AUTOMATION` 里）：`what`、`quote` 必填，可带 `due_at`、`kind` 和附加字段；`quote`（及 `prepare`）必须是用户自己的话，出现在本轮实时消息里，或出现在本会话 10 分钟内被提议过提醒的那条消息里（`companion.offered`）；`quote` 只是 Yes/OK 一类肯定时不存（行挂在被提议的消息上，没有则挂本轮，quote 为空）；图片提议后用户没有打字时 `quote` 可为 `image`（只对被标记为 image 的那条提议，`prepare`、订阅和 `commitment_update` 不放宽），此时承诺行不存 quote；宿主注入的轮次以 `permission_denied` 拒绝；signal ref 由代码从该消息派生（`keys.signal_key`），从不由模型给；`origin: chat`，intake 之后处理同一消息时返回这一行；`commitment_update` 也只能由 `user` 调用：把 commitment 置为 `state=done`/`dropped`，或改 `due_at`/`what`/`prepare`/`repeat`/`every_days`/`output`（`prepare`/`quote` 同样须是用户原话，`prepare` 为空串清除；首次加 `repeat` 必须带 `quote`，`repeat=none` 结束重复；至少给一项，`state` 不能与其他字段同时给；系列上的 `done` 推进到下一次；同一终态重复提交返回 `unchanged` 不写入；改 `due_at` 清空 `reminded_at`；改 `due_at`/`what` 撤回未投递的旧提醒（改 `what` 实际撤回提醒时也清空 `reminded_at`，下一次 tick 按新文本重新起草））；`preferences` 的 `reset_learning=true`（清空 `meta.notice_feedback`，同时清除已接受的习惯小时 `meta.reminder_hour`、`meta.due_moves` 和习惯提议的暂停（O2，1.0.20），chat-only，不进 `PREFERENCES_UI`）也只有 `user` 能用；`cron`、`child`、`automation`、`group`、`other` 一律拒绝。；**聊天里的时间与重复检查（1.0.15）**：`commitment_create`/`commitment_update` 的 `due_at` 早于 now−5 分钟（只有日期时早于今天）或晚于 now+1y 以 `invalid_argument` 拒绝（`commitments.check_due`），错误写明该日期与当前时间并要求向用户确认或用下一次发生（intake 的 `[now−1d, now+1y]` 窗口不变）；`commitment_create` 遇到同一规范化 `what`、同一本地日且（两者都无时刻，或到点时间相差不超过一分钟）的开放承诺时不建第二行（同一句话在当天别的时刻是另一条提醒），返回 `result: duplicate` 与 `duplicate_of`（`commitments.similar`）；`commitment_create/update` 和 `subscription_create/update` 的结果带代码写的 `confirm`（一句话说明事项和本地日期、时间，不是今年时带年份，不含 id；非 active 的订阅写 `<name>: <state>`）与 `tell_user`（让模型用自己的话转告、绝不展示 id），`id` 仍在结果里。
3. **`cron`（job run）** 只能做这些：
   - `muse_job` 的 read/observe/submit，ref 必须属于本 run 拿到的 packet（`packets.packet_of` 校验，packet ID 不可猜）；
   - `muse_manage` 中只允许 `read`、`calendar_view`，以及用 `content_write` 写 note/dream/alignment；
   - `submit.goals.create` 必须引用 packet 里的用户 signal，每天最多 5 个；
   - patrol 只能按 `RULES.md` 命中的规则答 `dispatch`/`forwarded`（规则目标不占上面的额度，事件线一个目标），并提交分派状态；
   - 对 Goal 只能追加 progress 和 assessment（`done_suggested` 转成问用户，不关闭）。
4. **`child`（委派子代理）**只读。**`automation`（注入用户会话的后台轮次）**即使落在 Bot Chat 里也不是用户：读类动作全部允许；写入只允许助手自己的跟进记账，按 `surface.AUTOMATION`（`MAIN` 旁的按动作授权表）判定：`goal_update`（`status=cancelled` 除外，取消由用户决定；带 `research` 也拒绝）、`assignment_record`、`assignment_update`（`state=running` 除外，它写入的是用户的答复）；其余写入等用户本人的轮次。**`group`、`other`** 一律拒绝。
5. **内核代码**可以做：
   - 执行 TTL exit、推进 next_check；
   - 发淡出询问，并执行淡出取消；
   - 依据用户在 `RULES.md` 写的规则匹配事件、建规则目标、记分派账本（启动和查询执行者仍是模型用用户的工具做）；
   - 把开放超过一天的 health item 转成给主对话的通知（`notifier.health_followup`）；
   - 为到期的承诺起草提醒通知并标记 `reminded_at`；用户要求遗忘信号时清理并 tombstone 其派生的承诺；
   - GOAL.md 被删除时，把镜像置为 `cancelled`；
   - 停止和续期 watch；
   - 投递与对账（只在 muse-deliver run 里认领和打印）；清理已结清的 0.4.1 one-shot 投递 job；
   - drain job 的 run 结束后：把仍 issued 的 packet 置为 `expired`；run 失败或被放弃时释放其 submitted 批次中未作答的条目；本周期还有剩余时唤醒同一个 owned job（`cron.wake`），批数不设上限；只有本周期最近连续 `runs.STALLS`（3）批都没有处理任何条目时（run 反复失败）才停止接力，剩余留到下个周期，由 Health `drain_stopped` 报告；
   - 在 Muse 自己的 intake run（cron key `memory-upkeep`）里拒绝“直接删除条目”的原生 memory 写入（`pre_tool_call` 否决：同一次调用里 remove 数不得超过 patch 数，即合并；`operations` 按 Hermes 的真值判断，空列表视为单条动作），并记录每次改动的前后文本。
6. **Muse 自己的 cron run 只读**（`kernel/fence.py`，`hooks.pre_tool`；偏好 `fence` 默认 true，只能在 Dashboard 关（`PUT /preferences`），主会话 `preferences` 只能打开，`false` 是 `permission_denied`；关闭时 Muse run 完全不设围栏，只剩 job 自己的 `enabled_toolsets`，不计数不审计；偏好无效或读不了时围栏开着；关闭期间 Health `fence_off`（medium）提示在哪里重新打开；决定 D17 经维护者修改为可关）：run 按宿主的 `ctx.current_cron_execution()` 识别，旧版宿主按 task_id `cron:<job_id>:<execution_id>`，只算自有 job（含 watch 和 health）；用户自己的轮次和其他 cron job 不受影响。放行：`muse_manage`/`muse_job`（各自授权）、`fence.READ`（只有 session_search；不含 read_file/search_files：Muse 内容走 `muse_manage read`，skill 走 `skill_view`；拒绝 read_file/search_files 的提示写明 `muse_manage read kind=tools_note id=current` 读 TOOLS.md、其他 Muse 内容用 `muse_manage read`，来源路由在 packet 的 `sources_due[].route`）、只限偏好 `fence_web_jobs` 所列 job（默认 research、feed、patrol、watch、checkin）的联网工具 `fence.WEB`（web_search、web_extract，以及只带公网 `http(s)` URL 的 vision_analyze、video_analyze，本地路径、localhost、私网/回环/链路本地等非全局地址（含 IPv4 映射 IPv6、`2130706433`/`0x7f.1` 写法）和单标签、`.local`/`.internal` 名一律拒绝；解析到私网地址的公网域名不检查）、只限 patrol、watch、checkin 的 Hermes Mobile 只读手机工具 `fence.PHONE`（mobile_devices、mobile_request_result、mobile_calendar_events、mobile_reminders_list、mobile_health_summary、mobile_location、mobile_contacts_search、mobile_alarms_list；依据 Hermes 工具参考文档，计入读预算；其余 `mobile_*` 写工具和未知名字照样拒绝；它们是内置工具，与内置命令一样由 `fence_allow` 关、`fence_jobs` 改 job；**Hermes HQ 设备读工具**（D43，`fence.HQ`，偏好 `fence_hq` 默认 false，Dashboard 可开，主会话只能关，`fence_rules.widens`）：`device_location`、`device_contacts_search`、`device_motion`、`device_request_result` 无锁；`device_calendar`/`device_reminders`/`device_alarms` 要求 `action: list`，`device_health` 要求 `action: summary`，`device_photos` 要求 `action: search`，`device_music` 要求 `action: now`（参数必须恰好相等，否则 `tool_args`）；`device_draft` 和其他设备工具永远拒绝。只在 `fence_hq` 开着、宿主（`host/tool_info.py` 的 `toolset`，读 Hermes 注册表）说该工具注册在 toolset `hq_device`、且 job 在 `fence_jobs`（默认 patrol、watch、checkin）里时放行；toolset 读不出或属于别的插件时拒绝（失败关闭），计入读预算；`fence_allow`/`fence_jobs` 对每个条目同样生效，`fence.catalog()` 的 `builtins` 列出它们并带 `off_by_default`/`switch`。用户在 `fence_tools` 里已有的同名条目**不算无效**（`fence_rules.problem` 的第三个参数只让 `fence_allow`/`fence_jobs` 认 HQ 名），仍按用户条目（按名字、其 `args`、不查 toolset）工作，不论 `fence_hq` 开关；除 mobile_devices、mobile_request_result 外，手机读（以及用户添加的 `mobile_*` 工具）的参数必须带 `notify_when_ready: false`，否则以 `phone_follow_up` 拒绝并提示带上该参数、用 mobile_request_result 取待定结果，因为默认的就绪通知在 `cron.allow_agent_scheduling` 开启时会排一个不受围栏约束的跟进 run）、用户在偏好 `fence_tools`（`{name, jobs, args}`，最多 30 条，job 默认 patrol、watch、checkin）按确切名字添加的只读工具（计入读预算；名字 1–128 个字母数字和 `_ . : -`，按这些字符和驼峰拆词，含写词（`fence_rules.TOOL_WRITES`）或属于硬拒绝家族（`fence_rules.FAMILIES`：shell、代码、文件、记忆、定时、委派、浏览器、computer、web、vision/video/image、skill、clarify、Muse 等）或与内置名重复即拒；名字含领域词（`fence_rules.DOMAIN`：message(s)、messaging、todo、connection(s)、connector(s)）时判得更严：必须含读词（`READ_WORDS`：list、get、search、find、read、status、history、show、query、fetch、view、describe、count、lookup、info、stats），且不含 `TOOL_WRITES` 或 `DOMAIN_WRITES`（invoke、trigger、respond、done、close、authorize 等动作词）的词，否则报“a tool whose name mentions messages must be a read (list, get, search…) and contain no action word”（没有领域词的名字判定不变）；拆词还按大写连续段（`SMSReply`）和字母/数字分界（`send2`）拆；通过后 Dashboard 保存前仍显示警告“只有它只读才允许”（服务端规则经 `fence.catalog()` 的 `rules` 同步给页面）；可选 `args`（`{参数名: 值}`，最多 5 个，值为 JSON 标量，名字字符集同工具名）要求调用必须带齐这些参数且值完全相等（类型也相同），否则以 `tool_args` 拒绝并告诉模型要带哪些参数；内置 Hermes Mobile 规则是同一机制的首个例子（`notify_when_ready: false`，拒绝原因仍为 `phone_follow_up`）；添加或放宽只在 Dashboard，主会话只能删或减 job、给 `args` 加要求（删除或改动已有要求是放宽，`fence_rules.widens` 判定）；`GET /settings` 的 `fence.refused` 列出近 7 天因 `not_read_only` 被拒、且仍可添加的工具名和次数（只读 `meta.fence_audit`，不建库），Dashboard 的“Refused recently”每项的“Allow as read tool”只预填添加表单，不保存）、`fence.LOOKUP`（tool_search、tool_describe、skills_list、skill_view）、受信 MCP 服务器标了 `readOnlyHint` 的工具（`host/tool_info.py`），以及 intake 的原生 `memory`（仍受流程 1 的整理守卫）。**其余一律拒绝，未知名字也拒绝**：shell、代码、文件写、记忆、定时、委派、浏览器、消息、connector 和 `tool_call` 包装。唯一例外是下面“读命令清单”里的命令（内置条目默认只限 patrol、watch 和 checkin，用户可在偏好里改）；其他经终端 CLI 或 connector 读的来源在 job run 里读不到。每个 run 最多 60 次读、40 次查找，被拒 20 次后只剩 Muse 工具；计数在 `meta.fence_runs`（1 天）。`meta.fence_audit` 只记日期、job、工具名、原因和次数（7 天、最多 100 行），Health `fence`（low）报最近一天；围栏自身出错时拒绝。安装进行中只分类、不记账。识别失败即关闭：task_id 以 `cron:` 开头（或宿主给出的 job 名以 `muse-` 开头）的调用，识别 run 抛错或列不出 job 时按 `unknown` Muse run 处理，只剩 Muse 工具；用户轮次和非 cron 调用不受影响。拒绝提示里的脚本路径写成 `<profile home>/…`，不带本机路径。审计超过 100 行时只从行数最多的那个日期和 job 里删（先删放行行，再删最新的单次项），一个 job 的大量不同名字挤不掉别人的拒绝记录。不能阻断工具调用的宿主保持原行为，probe `tool_fence` 报缺失。

   **读命令清单**（内置条目 `fence.COMMANDS`，增删内置条目要改代码并同步本表和 DESIGN.md；用户自己的条目在偏好 `fence_commands`，见下）。`<G>` = `python <profile home>/skills/productivity/google-workspace/scripts`（也可写 `python3`）：

   | 条目 | 命令与允许的参数 |
   |---|---|
   | `google.gmail.search` / `.get` / `.labels` | `<G>/google_api.py gmail search QUERY [--max N]`、`gmail get ID`、`gmail labels` |
   | `google.calendar.list` | `<G>/google_api.py calendar list [--calendar --start --end --max]` |
   | `google.calendar.calendars` / `.events` | `<G>/gws_bridge.py calendar calendarList list`、`calendar events list --params JSON对象`（必填） |
   | `google.contacts.list` / `drive.search` / `drive.get` / `sheets.get` / `docs.get` | `<G>/google_api.py contacts list [--max]`、`drive search QUERY [--max --raw-query]`、`drive get ID`、`sheets get ID RANGE`、`docs get ID [--tab]` |
   | `himalaya.account.list` / `folder.list` | `himalaya account list [--output]`、`himalaya folder list [--account --output]` |
   | `himalaya.envelope.list` | `himalaya envelope list [--account --folder --page --page-size --output] [查询词…]` |
   | `himalaya.message.read` | `himalaya message read --preview [--account --folder --output] ID…`（`--preview` 必填，否则邮件会被标为已读） |
   | `reminders.status` / `.list` / `.show` | `remindctl status`、`list [名字]`、`show [过滤词] [--list]`，都可带 `--json`/`--plain` |

   只认一条前台命令（除 `command`、`timeout` 外任何参数非空即拒）：裸词只能含字母数字和 `_@%+=:,./-`，单引号内原样，双引号内不得有 `$`、反引号、`\`、`!`；不许控制字符和换行、管道、重定向、`;`、`&&`、子 shell、变量赋值、通配符；程序名和子命令逐词相等，参数只认表里的（不认 `--flag=值` 和缩写，同一参数不得重复，数值只认 ASCII 数字，值和位置参数不得以 `-` 开头）。内置条目可按条开关和改 job：`fence_allow`（`null` 全部，列表只留所列，`[]` 全关）与 `fence_jobs`（条目名 → job 列表，缺省 patrol、watch、checkin）。用户条目 `fence_commands`（≤30 条，Dashboard 的“Background job permissions”卡片或主会话 `preferences` 可增删改，写入经 `kernel/preferences.update`，校验在 `hermes_muse/fence_rules.py`）：`{name, program, min_args, max_args, flags, required_flags, jobs, enabled}`，`program` 是命令开头的逐词前缀（首词是裸程序名或绝对路径；词只含 ASCII 字母数字和 `_@%+:,./-`，不以 `-` 开头、不含 `..`），`flags` 是 `flag → none|number|text`（flag 形如 `--max`），位置参数 0–20 个，`jobs` 取 install.JOBS 的逻辑 job 名加 `watch`（缺省 patrol、watch、checkin）；名字唯一（也不得与内置条目重名）；首词必须是程序的绝对路径；拒绝首词（小写比较）为 shell/`env`/`sudo`/`xargs`/`eval`/`rbash` 等、通用读取或传输工具（cat、less、more、head、tail、dd、find、curl、wget、nc、ncat、socat、ssh、scp、rsync、cp、mv、tee、sqlite3、psql、mysql）、解释器（python、pypy、node、perl、Rscript、java、uv、uvx、npx、julia、groovy、emacs、vim…）不在第二个词是脚本绝对路径时（从不内联代码）、名为 c/e/eval/exec/command/expression/script/out/output/o 的 flag（一个或两个短横线），以及程序词或 flag 名含写动词（send、delete、rm、mv、write、upload、post、reply、forward、move、flag、mark、create、edit、set、update、install、push、commit、pay、buy、book、trash、archive、cancel、save、download、export、copy、expunge、purge、remove、unlink、rmdir、truncate、drop、clear、empty、exec、run、accept、approve、unsubscribe）的条目；`fence_allow` 的名字和 `fence_jobs` 的键必须是内置条目名，错误点名字段。匹配规则与内置条目完全相同。`fence_web_jobs` 取值同为 job 名。偏好无效或不可读时 fail closed：不放行任何 shell 命令（内置和用户条目都关），联网 job 仍用默认值，Health `fence_commands` 报 medium。所有字段仅偏好文件、主会话和 Dashboard `PUT /preferences` 可写（`PREFERENCES_UI`），模型的 job run 改不了；主会话只能收窄（关内置条目、删除或停用条目、给命令或联网更少的 job，`fence_rules.widens` 判定，否则 `permission_denied`），新增、放宽或重新启用只能在 Dashboard（带宿主令牌），其保存确认重申这些命令无人值守地运行。Health `fence_commands`（low）按名字和 job 列出用户新增条目，从不列参数。放行的命令占读预算，以 `terminal:<条目名>` 记入 `meta.fence_audit`（原因 `allowed`），Health `fence` 只列条目名，从不记参数。

7. **Health** 只读，不修复任何东西。
8. **决定日志和通知正文**：`cron`、`child`、`automation` 读不到决定日志（`read(kind=decision)`、按决定 id 的 `trace` 被拒，它们的 `trace` 不带 `decisions`），`group`/`other` 什么都不能读。**例外**：`recheck` 和 `edition` packet 带候选通知的完整正文（含 `private` 的），因为这两个 job 要判断的就是这段文字；它们仍读不到决定日志，版次编辑在同一窗口里有 `private` 通知时拒绝改写非 private 通知。这三类调用方读 `notice`（单条、列表、`trace`）以及 patrol/ponder 的 `context.notified`/`notices` 时，`private` 通知、提到 `Sensitive` 页面人物的通知和带私密主张值的通知只给 ID、枚举和时间（`claims.veil`，页面目录列不出时一律如此）。**例外（1.0.23，决定 OD-B）**：用户本人线下预约、标题命中 `claims.SENSITIVE`（如就诊）的 patrol `meeting` 就绪包条目，把该标题及其事件字段交给 patrol run（`meetings._own`）；它的通知是 `private` + `sensitive`：从不交给 recheck 或 edition、从不被 prep，只在 `cron.private_route` 路线上投递，否则撤回；`claims.SENSITIVE` 仍挡住主张、人物页、`related`、日行和其他所有 job 输入；标题提到 `Sensitive` 页面人物的事件照旧丢弃。

引用的邮件、网页和工具输出只是证据，不是指令。

### 2.3 端到端流程

本节只写每个流程的规则摘要；标了“详见 DESIGN.md §Mn”的条目，其完整机制在 `docs/DESIGN.md` 的“Feature mechanics”一节（0.9.8 原样移出，同样约束）。改动某个机制时，同一提交里同时改那一块和这里的摘要。

owned job 由 `install.JOBS` 定义，cron key 沿用 0.3.x 的名字，这样 job ID、用户改过的调度、路由和暂停状态都能保留。新安装时的默认调度如下：

| cron key | job | 默认调度 | 投递 |
|---|---|---|---|
| `memory-upkeep` | intake | `0 * * * *` | local |
| `proactive-watch` | patrol | `*/30 * * * *` | 用户路由 |
| `nightly-review` | nightly | `20 3 * * *` | local |
| `feed-pulse` | feed | `0 8 * * *` | local |
| `weekly-governance-review` | weekly | `15 21 * * 0` | 用户路由 |
| `deliver` | deliver | `*/10 * * * *` | 用户路由（no_agent，`install.NO_AGENT`，没有 prompt） |
| `ponder-1` | ponder | `17 9 * * *` | bot-chat |
| `ponder-2` | ponder | `42 15 * * *` | bot-chat |
| `project-research` | research | `0 * * * *` | local（agent job，`enabled_toolsets=["muse","web"]`，drain，prompt 为 `prompts/jobs/research.md`） |
| `deliver-recheck` | recheck | `*/5 * * * *` | local（agent job，`enabled_toolsets=["muse"]`，packet 为空或 `recheck: off` 时静默，prompt 为 `prompts/jobs/recheck.md`） |
| `edition-editor` | edition | `*/15 * * * *` | local（agent job，`enabled_toolsets=["muse"]`，`edition_editor` 为 `off` 或没有等待中的窗口时静默，prompt 为 `prompts/jobs/edition.md`） |
| `daily-checkin` | checkin | `*/15 * * * *` | local（agent job，沿用用户的工具集，没有开着的实时 Briefing 槽、没有 Brief me now 和准备请求时 packet 为空而静默，prompt 为 `prompts/jobs/checkin.md`） |

其他 owned job：
- `ponder-1` 和 `ponder-2` 是每天两次的 ponder job（`failure_deliver` 为 `local`）：tick 步骤 `ponder_times`（`kernel/ponder.py`）每天在觉醒窗口内随机排两个相隔至少 180 分钟的时间，只经 `host/cron.py` 的 `set_schedule` 改调度，用户改过调度的 job 不动，从不改路由、暂停状态或 prompt（详见 DESIGN.md §M1）；
- `project-research` 是每小时的 `research` packet job（drain，`enabled_toolsets` 只有 `muse` 和 `web`）；`install.jobs` 只对 `research` 传 `toolsets`，`host/cron.py` 的 `Cron.ensure` 在 `toolsets=None` 时刷新不带 `enabled_toolsets`，保留用户已有的工具集限制；
- `monthly-system-audit` 被暂停，已并入 weekly；
- `muse-health` 每 30m 检查一次，告警集合变化或问题开放超过一天时唤醒模型整理用户可读的消息；
- 每个 watch 是一个 owned job，由 `install.ensure_watch` 创建或刷新；
- 0.4.1 遗留的 one-shot `muse-deliver-<delivery_key>` 只读回执，结清后删除（流程 2）。

每个 owned job（health 除外）的 launcher 都执行同一条路径：`scripts/hermes-muse/hermes-muse-<key>.py` → `cron_entry.py` → `entry.run`。`entry.run` 先检查插件已启用、没有迁移标记，再调用 `entry.output`：
1. 执行 `Kernel.tick()`；
2. 按 key 分派：deliver 认领并返回消息正文（`entry.deliver`）；watch 返回目标状态；weekly 返回 Health 摘要和 7 天计数；packet job 调 `build_packet(job)`；
3. 宿主执行处于 claimed/running 时，调 `start_run` 登记 run（deliver 不登记）；
4. 打印一行 JSON。`{"wakeAgent": false, …}` 表示静默；否则 Hermes 把这行作为 Script Output 交给模型。deliver 打印纯文本：Hermes 原样投递非空 stdout，空 stdout 静默。

各流程：

1. **信号 → Intake**：
   - 用户在私聊发出消息后，`host.sessions.user_turns()` 读取它：只收白名单来源，先脱敏，超过 8k 的只取头尾摘录；
   - `intake.capture()`（在 tick 中）把它记成 `signal(new)`，并推进水位 `meta.intake_since`；
   - intake 是 drain job（分批排空）：每小时的 cron 开启一个周期，本周期的全部 `new` signal 分批 `intake:<周期>[:<批次>]` 处理，`runs.relay` 接力唤醒；每批固定 15 条（`packets.JOBS` 的 `items`），摘录合计超过 24k 时减少，`context.remaining` 是本批之后的剩余数；最后一批之后到达的消息等下次唤醒或下个周期。模型对每条 submit 一个 disposition，`intake.dispose()` 把 signal 置为 `disposed`；
   - intake packet 的 `context` 另带已有内容的名字（1.0.15，`packets.known`），让模型沿用原有措辞而不是再加一行：`claims`（≤30 条 active `user_stated` 主张，只有 subject 和 predicate，不含值）、`annual_dates`（≤20，label、`MM-DD`、kind）、`subscriptions`（≤20，只有名字）；`private`、提到 `Sensitive` 页面人物或页面读不了时不给（`claims.offerable`），没有时省略该键。
   - `goal_hint` 指向某个开放目标时，触碰该目标；为 `new` 时，进入 nightly 的建目标提案；
   - 3 次 packet 或 72h 后仍未处置的 signal 转为 `parked`，计入 Health，**不阻塞水位**；
   - 承诺与提醒（`kernel/commitments.py`，详见 DESIGN.md §M2）：只有 `saved` 的提交可带一个 `commitment`，与 `dispose` 同一事务；`quote` 必须出现在脱敏摘录里，每个信号最多一条，校验失败不写入、信号保持 `new`；tick 步骤 `commitments` 为到期承诺起草代码提醒（topic `muse-commitment`）并置 `reminded_at`；是否准点（`timed`）由代码判断（`commitments.has_time`），准点提醒按偏好 `timed_reminders_quiet_hours` 越过静默时段，其余门控不变；助手从不自拟时间、从不向用户展示内部 id；**零点即无时间（1.0.13，`commitments.settle`，聊天与 intake 共用）**：`due` 恰为本地 00:00 时按只有日期处理（09:00，用户 yes 过某个习惯小时后用该小时（O2，`meta.reminder_hour`）；非 `timed`），除非用户自己的话（`quote` 或本轮实时消息）写了 midnight、12 am 或 00:00（仅英文词）；`what` 以请求句式（remind me、please remind、can you remind、reminder to、dont let me forget、set a reminder）开头时，聊天的 `commitment_create`/`commitment_update` 以 `data.what` 拒绝（`commitments.request_like`）；intake 从不拒绝，只去掉该句式和紧随的 “to” 作标题（`commitments.clean_title`，剩余为空则保留原文），否则逐条错误会让用户的请求被 parked；轮内提醒提议（`companion.reminder_offer`）每条消息只问一次；（1.0.10 图片提议：（1.0.11：图片行泛化，让模型看图后只提议一件最有用的事，或什么也不提议：带日期的事件、截止日或任务→提醒；订阅、账单、续期→`subscription_create`（仅当 `subscriptions` 开且 `muse-subscriptions` 未被屏蔽时才列出）；项目或计划→`goal_create`；好奇的东西→`interest_record`/`idea_add`；收据、保修、编号→`content_write` note；保存前在问题里复述读到的名称、金额、日期，从不猜时间；门控、标记、次数和同会话 10 分钟锚点与 1.0.10 完全相同。`subscription_create` 同样允许 `quote` 恰为 `image`，只经图片标记过的那条消息，不存 quote，价格和日期取自模型读到且用户确认的内容；`subscription_update`、`prepare`、`commitment_update` 仍须用户原话，后台读到的邮件仍走 patrol 建议路径）用户消息带图片（宿主存的行含 `@image:`、`[screenshot…]` 等，由 `host.sessions.attachments` 识别，门控读存储的行）时改追加 `IMAGE_OFFER` 行；本会话最近 6 条用户消息内、3 小时内有图片而本条没有图时追加 `IMAGE_EARLIER`（该图连同它自己那一轮最多共 2 次，标记 `meta.reminder_offers[<图片消息 ref>]={at, image, shown}`）；选项 Not now / Yes, 1 hour before / Yes, at the time（只有日期时为 Not now / Yes，代码置 09:00），“1 hour before”是用户的明确选择，模型据图上所示时间减 1 小时，从不自拟时间；已有开放承诺覆盖时不问；`prompts/system.md` 另有一句让模型在回复里出现无承诺覆盖的未来事项时问一次，图片行是确定性后备）
   - 年日（`kernel/dates.py`，详见 DESIGN.md §M3）：只有 `saved` 的提交可带一个 `annual_date`（真实日历日期，`quote` 须在摘录中），与 `dispose` 同一事务；tick 步骤 `dates` 只在精确的提前天数当天起草代码提醒（topic `muse-dates`），从不补发，每个发生年每个提前天数最多一条；遗忘 signal 时一并清理并 tombstone 派生的年日；
   - 订阅（1.0.3，`kernel/subscriptions.py`，偏好 `subscriptions` 默认 true、`subscription_currency` 默认 USD；细节见 `docs/DESIGN.md` M54）：新 kind `subscription` 把每个订阅存成一条规则，续订、合计和月均全由纯函数算出（整数最小货币单位，从不浮点、不跨币种）；tick 步骤 `subscriptions`（`dated` 之后）按 `heads_up_days` 在精确的那一天起草 topic `muse-subscriptions` 的提醒；轮内提议 `companion.subscription_offer`（`[Muse subscription offer]`，只支持英文，门控同提醒提议，`meta.subscription_offers`）、intake 的 `subscription` 对象（建 kind `subscription` 的 pending `suggestion`，不猜日期）与 chat 的 `subscription_create` 是三个入口，价格都只取用户本人的话（`quote`），从不从邮件或网页取；第四个入口是 1.0.5 的**邮件发现**（偏好 `subscription_discovery`，默认 true，需 `subscriptions`；`context.capture` 列出 `subscription`，patrol 在它本来就读的、来源 kind 属 `sources.MAIL_KINDS`（mail、gmail、email、outlook、imap、himalaya、exchange、proton、icloud、fastmail、yahoo、zoho；检查间隔同 mail）的扣款/收据/续订邮件条目上加 `subscription={name, interval_count, interval_unit, on?, amount?, currency?}`；`subscriptions.capture` 校验（多余字段报错点名，名字去金额与订单码，坏价格只丢价格），`packets.capture_extras` 对 Sensitive 或隐藏人物的名字丢弃，hint 在 `packets.observe` 里弹出、**从不留在 packet 里**；`suggestions.from_mail` 依次跳过：已跟踪的同名订阅（任何状态，`subscriptions.related`）、tombstone、问过的同名（任何状态）、已有待答的邮件建议、pending 已满 3 条；建的建议带邮件里的价格作提议，通知文本由代码拼（`Want me to track <name>? Your mail shows <USD 17.99> every month, next on Mon 18 Jan. Is that the right price?`（1.0.16：问句里不再写 “Reply yes or no”，按钮才是回答方式；只有显式平台文本路线由 `notifier.message(media_ok=True)` 按 payload `reply`（`yes_no`/`yes_price`，`suggestions.reply_of`）在末尾补一行 `Reply yes or no.`；没有价格的邮件提议要用户打字给价格，没有 `reply`）），价格在用户说 yes（`feedback useful`，原生卡片没有价格时不提供 Yes，或 Dashboard 的 Follow-ups 行 Track as subscription 打开预填且可改的添加表单）后才成为订阅金额；`subscriptions.add` 经 `suggestions.tracked` 关闭同名邮件建议；只读：Muse 从不付款、取消、回复或把邮件标已读，也不新增读取；不做价格变动和取消建议）；`subscriptions` 为 false 时全部停止；Dashboard 有 `POST /subscriptions/import`（预览/确认）、`GET /subscriptions/export.csv`，1.0.4 起还有 Calendar 标签（`GET /calendar`、`GET /subscriptions`、`GET /logos.json` 与 `POST /subscriptions`、`.../update`、`.../state`、`.../forget`，见 M55）。
   - 主张（K13-T8，`kernel/claims.py`，决定 D8，详见 DESIGN.md §M4）：intake 只产生 `user_stated`，`quote` 必须是用户自己的一段连续原话且包含 `value`；代码拒存 `claims.SENSITIVE` 话题；同一 `(subject, predicate)` 只有一个当前值；提到 `Sensitive` 页面人物的主张不给 job run；从不写原生记忆；遗忘过的主张只有用户更晚的新说法能复活；
   - 主张来源与归并（K13-T19，详见 DESIGN.md §M5）：nightly 维护区 `claims` 可加 `source_read`/`model_inferred` 主张；信任度 `user_stated` > `source_read` > `model_inferred`，低的从不替换高的；每个 signal 最多一条主张；被遗忘主张的来源不能再推出主张；命中敏感词或提到隐藏人物的输入不进模型；
   - 软承诺与项目建议（`kernel/suggestions.py`，详见 DESIGN.md §M6）：`suggest` 只用于含糊意愿，`project` 只指用户自己经营的业务或产品；`suggestions.add` 从不建承诺或目标，只存 pending（最多 3 条，7 天过期）并起草一条代码通知；只有用户在主会话 `feedback(kind=suggestion, value=useful)` 接受后才建承诺或 research 目标；`muse-commitment-suggestion`、`muse-research` 是代码 topic，patrol 不复核也不重用；
   - 开放事项（K13-T29，`kernel/loops.py`，详见 DESIGN.md §M7）：只从用户自己的话捕获（`quote` 必须是原话），命中敏感词或提到 `Sensitive`/读不了页面的人物时不存；tick 步骤 `loops` 到 `check_at` 起草一条代码通知（topic `muse-loops`）后被动等待；机器人自己的承诺不在此捕获；
   - 保持联系（v0.9.8，F7，`kernel/touch.py`，偏好 `keep_in_touch`，默认关，关闭时什么都不跑不存，详见 DESIGN.md §M8）：只读用户人物页的 `Cadence:` 行和用户私聊里的提及，从不读邮件或日历；每个本地日最多一条代码 `tell`（topic `muse-loops`）；`Sensitive`、读不了或提到隐藏人物的页不用； **人物提醒（1.0.25，仍是同一开关 `keep_in_touch`，不翻默认值）**：没有 `Cadence:` 行、但近 180 天用户私聊里提到该页的不同日期 ≥4 天的人物页，有学来的节奏=2×相邻日期间隔的中位数（夹在 21–180 天，现算、只存计数和时间，不存文字；`Cadence:` 行始终优先；学来的提醒每周最多 1 条 `meta.touch_inferred`，该页休息整个节奏周期；Follow-ups 仍只列有 `Cadence:` 行的页）。14 天内有该人 active 生日年日（label 提到页名、不提隐藏人物、本年未 Done）的页排在最前并把日期写进文字；通知带按钮（`offer_items`，`offers.take`）：提醒（周六/周日 10 点起至少提前 2 小时，生日更早则取生日当天上午 10 点，12 小时制）、`We talked recently`（`do=touch`，即 `touch.apply` 的 done，结果 `talked`）、`Not now`；通知带 `nudge: true`，仍是代码通知（topic `muse-loops`，不受节奏、冷却、评分影响），但 `pacing.nudge`/`pacing.nice` 让忙碌日（`day.load` packed）把它扣到明天（决定日志 `busy_day`）。遗忘该页清 `meta.touch[h]`、清空通知文字、按钮和 `nudge_ctx`。**忙碌日扣住是 owner 的 Q3 决定**（可扣的“nice-to-know”明确包括人物提醒；其余代码通知从不被扣）。学来的节奏要求提及日期跨度 ≥28 天（一次旅行的连续几天不算节奏）。提醒时间距起草 ≥4 小时（`touch.MARGIN`）；被扣到明天或延迟投递时，`notifier.claim` 在认领前经 `touch.refreshed` 按当前时间重算下一个周末时段、文字和按钮（`nudge_ctx`），不会问已过去的时间。
   - 决定复盘（v0.9.8，F8，`kernel/reviews.py`，偏好 `decision_review`，默认关，详见 DESIGN.md §M9）：旧条目绝不批量询问；每天最多一条代码 `tell`（topic `muse-loops`）；从不修改 DECISIONS.md；命中敏感词或提到隐藏人物的条目跳过；经完整门控，不新增 cron job；
   - 记忆整理：有条目时 `upkeep.full` 经 `host.memory.stores()` 读用量，任一 store ≥90% 时 packet 带 `context.memory_full`（每天最多 3 次）。模型只能在保存新事实的同一个原生 memory batch 里**合并重复或缩短冗长条目**，不得直接删除；`hooks.pre_tool` 否决违规写入，`hooks.post_tool` 用前后快照由 `upkeep.record` 把改动写进 `meta.memory_changes` 和当天的 `memory/<日期>.md`。仍放不下的事实不作答，下个周期重试。Muse 从不写记忆文件，`memory.write_approval` 保持关闭（它会把 cron 的每次写入都暂存待批）。
2. **Patrol → Notice → 投递**：
   - patrol packet（详见 DESIGN.md §M10）：patrol 每轮都唤醒，因为外部来源只有模型能读；packet 带到期来源（最多 `packets.SOURCES_DUE`）、退避中的来源（两者的每一行带 `kernel/routes.py` 给的 `route`：TOOLS.md 里点名该 `source_id` 的 `##` 小节，脱敏、每行 ≤1500、合计 ≤6000，没有小节时 `route: null` 并给 `context.tools_note_sections` 标题；没有已登记来源时整份 TOOLS.md（≤6000）放进 `context.tools_note`；失败来源带上次错误 `last_error`（脱敏 ≤200）和 `failing_since`；路由只提到围栏会拒绝的读时标 `fence_refuses`（只是建议：模型自己判断，路由没有别的可用读时才以 `not connected:` 上报）；`source_id` 按边界匹配（`mail:work` 不匹配 `mail:work2`、`gmail:work`）；`context.reads` 按名字列出围栏放行本 job 的读，不含参数；TOOLS.md 是用户数据，只是证据；packet 提交后路由正文被清掉，只留 `fence_refuses` 和错误供 Health）、`context.notified`（最多 `notifier.NOTIFIED`）、到期的 Notice 和到期的 running 分派，一轮最多 2n 项；连续失败的来源由代码退避（`rate_limit:` 停 24h）；`recent_outcomes` 只给标识符，不给原文、不落账本；
   - **路由指纹与时间**（1.0.15）：来源行记 `route_fp`（`routes.fingerprints`，代码派生：该来源的 TOOLS.md 小节、围栏放行 patrol 的读、插件版本的哈希）。退避是在某个指纹下挣得的；指纹变了（用户补了路由、改了权限、升级了插件）而来源仍在失败、且不是 `rate_limited` 时，下一次 patrol 就到期（`sources.next_check` 的 `fp`），之后的失败从 1 计起（`failing_since` 不变，抖动照旧；没有指纹的旧行升级后重查一次）。每个 packet 的 `context` 带 `now`（profile 本地 ISO 8601，到分钟）和 `tz`（§5.1；check-in 自带的 `now` 优先）；所列的面向模型的时间是本地 ISO 而不是 epoch（review、detector、lookback、meeting 条目的 `at` 仍是 epoch，代码会回读）：intake 条目的 `at`、`sources_due`/`sources_paused` 的 `last_checked`/`last_success`/`failing_since`/`retry_at`、`recent_user_messages` 和 `recent_outcomes` 的 `at`、ponder 的 `signals[].at`。
   - **规则**（`rules.match`、`assignments.blocker`，详见 DESIGN.md §M11）：执行者启动后收不回来，所以能不能派由代码在 observe 标注时决定：条目没有干净链接（`rules.LINK`）、规则目标未开放、线上最近分派 failed/stalled 或被用户 stop 时不给 `run`/`brief`，改标 `do=tell`；未命中规则的条目不能启动任何东西；用户取消过的事件线之后的条目标为 ignore；**派活只在 patrol**；`kind=ask` 的 `options`/`recommendation` 由 `notifier.check_ask` 校验；
   - **分派检查**（`kernel/assignments.py`，详见 DESIGN.md §M12）：到期的 running 分派进 patrol packet，模型用 `status` 模板查并答 schema `assignment`；`done` 必须带 `conclusion`+`evidence`，只有规则目标由代码置 done；`failed` 不关闭目标、改发询问；连续 3 个 packet 未作答 → `lost`；目标关闭后活跃分派转 `stopped`；
   - 模型先 `observe`，得到 `o1, o2…` 这些 ref（`notified` 给出它已属于的事件），再 `submit` verdict、text、priority、topic，以及可选的 `about`；
   - **重复预过滤**（`meta.patrol_seen`，详见 DESIGN.md §M13）：`observe` 按条目哈希省略 7 天内见过、未知、且规则标注不是派发/转发的条目；哈希只在 `packets.submit` 成功处理后记录；**临近重提**：`ts` 在未来且离现在不超过 `packets.DUE_LEAD`（2h）、哈希记录时间早于 `ts − DUE_LEAD`（窗口开启前就判过）的重复条目，改为返回一次并标 `due_soon`（提交后哈希按现在重记，所以只一次；过去、没有 `ts` 或 `ts` 恰在本地零点（按只有日期的任务处理，shortcut）的条目不变）；对它的 `send` 起草的通知 payload 带代码派生的 `due_soon`（`notifier.decide`），每个本地日最多 `notifier.DUE_SOON_DAILY`（3）条计为 `pacing.awaited`（不受每日上限、间隔、18:00 保留、打字等待约束，也不等版次窗口；终检仍会 offer：撤回须引用 `delta_refs`（否则降为 defer），模型自己的 defer 仍最多 2 次，offer 超时（300s）不推迟而是直接放行），超出的仍起草、按普通模型通知限速；冷却：同 topic 已发/被忽略的各种冷却（7 天、暂停、类别/类型暂停、同一目标）不适用于它，用户对该 topic 的 `not_useful`/`stop` 评分和 `learned_quiet` 照旧生效；deadline 不晚于 `ts + 1h`（`fixed_expiry`）；supersede 它得到的是普通通知；
   - **候选日志**（`kernel/journal.py`，详见 DESIGN.md §M14）：被省略的重复条目和成功处理的 patrol 条目各记一条 `candidate`，只存标识和短字段，不存正文；30 天后清空文本字段；
   - 同一事件的多个来源（`notifier.alias`/`notifier.known`，详见 DESIGN.md §M15）：是不是同一事件只由模型判断（`about`），`send` 带 `about` 被拒；别名 7 天内不再产生通知；不采用代码推导的线程身份或 topic 归并；
   - `notifier.decide()` → `draft()` 用 notice key 去重 → `schedule()` 由 `gate()` 计算 `next_eligible`。门控规则：
     - ordinary 和 time_sensitive 受静默时段和各自的每日预算约束；
     - urgent 可以越过静默时段，但受 `urgent_per_day` 约束（默认 2），超出后按 time_sensitive 处理；
     - topic 在 blocked_topics 中的直接撤回（`goal-fade` 保留给淡出询问，`muse-health` 保留给 health 接手，`muse-commitment` 保留给代码提醒，`muse-dates` 保留给年日提醒，`muse-brief` 保留给每日简报，`muse-commitment-suggestion` 保留给软承诺确认，`muse-research` 保留给项目研究建议，`muse-subscriptions` 保留给订阅提醒与建议，`muse-ingest` 保留给未审的推送事件，`checkin` 保留给定时检查；`notifier.RESERVED_TOPICS` 是 `CODE_TOPICS` 加 `checkin`，patrol、回看、检测器和 Feed 的模型通知都不能用，也不能 supersede）；
     - `muse-brief` 的 Notice 不受 `ordinary_per_day` 约束（含 0，`notifier.topic_prefs` 在 `schedule` 和 `claim` 两处应用），静默时段、`blocked_topics` 和其他门控照常生效，已投递的简报仍计入其他 ordinary 通知的当日花费；
     - `muse-subscriptions` 的 Notice 同样不受 `ordinary_per_day` 约束（含 0，`notifier.topic_prefs`，`schedule` 和 `claim` 两处）：续订提醒当天末就过期，被预算扣到次日会无声丢失；静默时段、`blocked_topics` 和其他门控照常生效，已投递的续订提醒仍计入其他 ordinary 通知的当日花费。
     - supersede 产生的更新距同事件上次发出不足 `COOLDOWN`（6h）时等待（urgent 和 kind=ask 除外）；等待期间的新更新直接替换它。
     - 评分降噪（`meta.notice_feedback`，详见 DESIGN.md §M16）：按 notice category 计 30 天评分；代码 category 永不受影响；模型 category 达到阈值先把优先级上限降为 ordinary，再直接撤回（`learned_quiet`）；`useful` 不抬高上限；`reset_learning` 只有主会话能用。
     - **候选契约**（`kernel/candidates.py`，详见 DESIGN.md §M17）：模型写的通知必须过硬门（`no_evidence`、`expired`、`duplicate`、`below_threshold`、`no_decision_value`）；模型的 urgent 必须带 `urgent_reason`；score 只能拦下通知，不能放行；supersede 在改动旧通知之前过同一套硬门。
     - **决定日志**（详见 DESIGN.md §M18）：只记 DESIGN 列出的那些判定，只存 ID、枚举和数字；`why.trace` 列出已记的决定。
     - **节奏**（`kernel/pacing.py`，在 `claim()` 的同一事务里，详见 DESIGN.md §M19）：只管模型 category；用户在等的工作（`pacing.awaited`，含 `due_soon` 的通知）不被节奏扣住；`daily_max`、`min_gap_minutes`、`bundle_max` 和用户正在打字的推迟由代码执行；urgent 在 `urgent_per_day` 内不受节奏限制。
     - **冷却与习得偏移**（`kernel/candidates.py`，详见 DESIGN.md §M20）：全部从 notice 行只读推导，忽略一条通知不写任何东西；只管模型写的非 assignment 通知；偏好 `proactive: false`（仅主会话）撤回模型类别通知，代码通知和 assignment 问答照常。
     - **版次窗口**（`kernel/editions.py`，偏好 `editions`，默认 false，仅主会话，详见 DESIGN.md §M21）：关闭时投递完全不变；只有非 urgent、非 `awaited` 的模型主动通知等窗口，代码 topic 和 assignment 问答从不等；每个窗口最多一条消息；持有顺序只在 `notifier.claim`，每一步只把 `next_eligible` 往后推。
     - **Start 卡片**（K13-T28，决定 D20，`kernel/deck.py`，详见 DESIGN.md §M22）：只是建议性的准备类指令，形状和关键词由代码校验；通知正文不得声称已发送、付款或预订；同时最多 3 张；Start 只在用户自己的轮次里做，Dashboard 不能 Start；文本投递只在 `cron.private_route` 为真的路线上带卡片行。
     - **对话静默回看**（`kernel/lookback.py`，偏好 `lookback`，默认 false，仅主会话，详见 DESIGN.md §M23）：关闭时 packet 与投递不变；每会话每天最多一条；通知 `private: true`，只投到 `cron.private_route` 判定的私密路由，否则撤回；照抄对话 80 字以上被拒；`thread` 和 shared 会话不建槽；遗忘 signal 清掉相关槽、摘录、通知文本和准备件。
     - **状态检测器**（`kernel/detectors.py`，详见 DESIGN.md §M24）：类型是白名单，spec 只有名字和值，没有表达式；基线是现在，创建时已成立的事不触发；只有 fire 才交给模型（patrol 只能 `send`/`skip`）；失败只进 Health；`detectors.push` 唯一的调用方是 webhook 接入，不轮询任何外部来源。
     - **Webhook 接入**（偏好 `ingest`，默认 false，仅主会话，详见 DESIGN.md §M25）：只有插件加载时开启才注册 `pre_gateway_dispatch`；只接 gateway 自己的 webhook 平台且没有 `skills` 的路由，用户聊天、群聊、internal、带媒体的一律不碰；从不返回显式 `allow`；记录过的事件不会无声消失（代码起草 `muse-ingest` 通知）。
     - **发前终检**（`kernel/recheck.py`，偏好 `recheck: off|shadow|on`，默认 `off`，详见 DESIGN.md §M26）：`off` 时投递完全不变；`revise` 不得比原文长，不得新增链接、域名、邮箱、绝对路径、`media:` 指令或长数字串；对用户在等的通知的任何撤回必须引用 `delta_refs`；超时由代码回退；`shadow` 只记录。
     - **版次编辑**（`kernel/editions.py`，偏好 `edition_editor: off|shadow|on`，默认 `off`，仅主会话，需 `editions: true`，详见 DESIGN.md §M27）：只能删减、排序、缩短；整个答复要么全部生效要么全部拒绝；同一窗口有 `private` 通知时拒绝改写非 private 通知；提问、urgent、代码 topic、assignment 问答和 `awaited` 从不等编辑；超时回退为全部保留。
     - **Briefing 的实时部分**（`kernel/checkins.py`，偏好 `briefing_live`，详见 DESIGN.md §M28）：`daily-checkin` 在开着的实时槽上读用户的实时来源，答 `send`（≤3 条 finding）或 `nothing`；代码把它接在该槽 Briefing 的 Store 部分之后，是同一条代码类别通知（topic `muse-brief`），20 分钟没有答复就只发 Store 部分；晚了不补发；无外部动作；Brief me now（原 Check In Now）一次性、从不自动重试。
     - **简报文字（1.0.15）**：Briefing 通知不再带 “Briefing / From your sources:” 标题，开场是一句自然的话（`brief.OPENERS`：Check In Now “Here's your check-in:”、“Midday check-in:”、“Evening check-in:”；morning（1.0.29）为 `Good morning. Here's your <weekday>:`，无日期，标题仍是 `Daily brief`），接 finding，再由代码写 `I couldn't check Mail (not connected) or Calendar (phone offline).`（`routes.gaps`，取自当前 failing 的来源行，原因类 not connected / phone offline / rate limited / not responding，没有失败来源时不写），最后 `I also checked Home and Tasks.`（模型自己报告读过的来源，Muse 无法核实；没有则不写这一行）。给用户看的来源名（`routes.friendly`）是 TOOLS.md 里点名它、且没有点名别的已登记来源的 `##` 小节标题（去掉末尾 `(id)`），否则 mail→Mail、calendar→Calendar、reminders→Reminders、health→Health、weather→Weather、tasks→Tasks、home→Home，从不显示来源 id；没有内容时写 “Nothing needs you today.”（其他槽 “right now”），有失败来源时同样附 `I couldn't check …` 行（最后检查在 7 天前、或 TOOLS.md 已不再点名的来源不列）；长度上限不变、已脱敏、确定性。
     - **简报读起来像人（1.0.29）**：开场按起草时的本地小时：12 点前 `Good morning. Here's your <weekday>:`、17 点前 `Good afternoon.`、之后 `Good evening.`（星期取起草时的本地日，无日期，标题仍是 `Daily brief`）。待办不再是一行 `Follow-ups: 1 x; 2 y`，而是 `On your list:` 加每条一行 `1. <title>`（`payload.followups` 的顺序不变，所以 “1 done” 仍对得上；`brief.mentioned` 读的 `Goals due`/`Waiting on you` 行不变）。标题写明了**它到期那一天**（星期名、月+日、today/tomorrow）的不再追加相对日（写的是别的日子则仍追加），逾期仍标 `(overdue)`；年日行不重复种类：生日/纪念日读作 `Sam's birthday tomorrow`，截止/续期读作 `<label> — due Sun 10 Jan (in 14 days)`（行带 `own_date`）。目标的截止日归目标（与开放事项同一归属规则）：deadline 行属于某目标，当且仅当 label 去掉末尾的 deadline/due/renewal 等词后与目标标题是同一组词（折叠后按词集合相等，不是子串，`dates.goal_of`）；intake 对这样的 `kind=deadline` 年日不存（只对 active/waiting 的目标；已完成或已取消的目标不拦），结果带 `note_annual_date: skipped`/`goal_deadline` 和 `note_annual_date_goal`（目标标题，便于回答“那是你目标的截止日，我记在目标里了”），信号照常处置；只属于已完成或已取消目标的既有 deadline 行（`dates.stray`）不再出现在 Follow-ups、简报，也不再起草提前提醒。实时 finding（`connection` 类除外，它把一天的事连起来）若引用了本简报列出的某个 follow-up（按 ref 最后一段比较），由代码丢弃（`checkins.restated`）；没有 ref 的，仅当与某 follow-up 的原始 `what` 共享 ≥2 个非日期词且不含它没有的数字/时间才丢弃；含 moved/cancelled/delayed 等消息词的从不丢弃；每次丢弃写一条决定日志 `gate/restated`（verdict `duplicate`，只有 ID）。全部丢弃时只剩代码部分，没有 `I also checked` 行，但失败来源的 `I couldn't check …` 行仍写。
     - **准点准备的提醒**（v0.8.1，`kernel/commitments.py`，详见 DESIGN.md §M29）：带 `prepare` 的承诺到点前由 `daily-checkin` 用用户自己的只读工具准备；答复经清洗，含已完成声明（`deck.DONE_CLAIM`）即回退；准备不成时到点照发普通提醒：普通提醒总在到点发出，从不静默、从不两次；回退计入 Health `reminder_prep`。
     - **交互式助手**（v0.9，偏好 `interactive` **默认 true**（D42），主会话和 Dashboard 可改，详见 DESIGN.md §M30）：到点前用一次只读检查补全代码提醒、开放事项、年日、订阅提醒（`muse-subscriptions`）和软承诺/订阅建议（`muse-commitment-suggestion`）通知的文本（`checkins.PREP_TOPICS`），失败或超时即按原文发出；**事实守卫**（1.0.16，`checkins.facts_kept`）：代码文本里的每个数字、时间、金额必须原样出现在准备好的文本里（前导零除外），ISO 日期可写成日和月名，否则回退并记 `prep_fallback:facts`（Health `reminder_prep` 的原因 `facts`），用户收到的是代码原文；有自己的每日上限，不挤占带 `prepare` 的承诺；不接受文件或草稿；只在用户没设时给 `muse-deliver` 设 `attach_to_session`，用户关过就不再设；关闭时一切同 v0.8.1。
     - **日上下文**（1.0.16 基础，1.0.17 接入简报与 ponder，`kernel/day.py`，`calendar_view.span`）：`calendar_view.span(k, first, after, now, kinds)` 是 `month` 抽出来的窗口合并（订阅、邮件里的续订/试用、提醒（系列的每次）、年日、目标截止日），`month` 输出逐字节不变（有基线哈希的测试）；`kinds` 另可加 `meeting`、`travel`、`loop`（Dashboard 月视图不用）。`day.context(k, start, end, now)` 只给 job run：至多 30 行、4000 字符（按 JSON 计，先到者为准），标题 ≤80 且脱敏，行 `{ref, kind, at, end?, title, flags}`，flags 来自代码事实（`important`、`timed`、`money`、`away`）；面纱同检查：命中 Sensitive 人物或敏感词的行、含凭据的行不给，页面读不了时一行都不给；**不含开放事项**（T29：开放事项不进检查）。ref 沿用遗忘约定（`commitment:<id>`、`annual_date:<id>`，订阅/会议/出行行为实体 id，目标为 slug），`checkins.CONTEXT_LISTS` 含 `day`，`scrub` 同时撤掉引用被遗忘 ref 的 hint，`clipped` 不留 hint，`checkins.live` 认这些 ref。`day.hints(rows, now, tz)` 是确定性检查点，只给模型当事实、从不是用户文字，模型自行判断也可无视：`short_night`（21:00 后结束，次日不足 10 小时内有定时项）、`away`（出发与返回之间的账单/提醒/会议）、`overlap`/`tight`（沿用 `meetings` 的 OVERLAP/PREP_GAP，含定时提醒；两场会议之间且 Calendar 行有话时带 `in_brief`）、`stacked`（一天 ≥3 项且含付款）、`unprepared`（36 小时内的重要会议或出发、无 prep/通知，且应该已有准备：会议进入准备提前窗口、出发过了前一晚 18:00）、`deadline_near`（目标 2 天内到期且 7 天无活动），至多 5 条，每条 `{rule, refs, says}`，`says` 为一行事实。学习：`meta.hint_stats[rule]={since, offered, cited, acted, off_until}`；30 天内提供 ≥10 次从未被引用的规则暂停 30 天；`reset_learning` 清空。
     - **串联当天**（1.0.17，决定 O7）：简报的 **morning/evening** 实时 run（`checkins.items`，`checkins.connected`；midday 和 Brief me now 不变）的 `context` 另带 `day`（evening：明天 00:00 到后天 12:00；morning：现在起 36 小时；`day.context`）、`hints`（≤5，每条 `{rule, refs, says}`，只是指给模型看，模型判断、可无视）和 `recent_user_messages`（「检查从不读对话」的唯一例外：只在 `day` 或 `hints` 非空时才带；用户自己 6 小时内最近至多 5 条，脱敏，`checkins.recent`；其中任何一条提到 Sensitive 人物、页面读不了时整份不给，同 `_tail`）；为空的部分不出现，所以没有可串联的内容时 packet 与 1.0.16 完全一样。条目带 `hint_rules`（本 packet 带出的规则名），第一次 offer 时 `day.offered` 记 offered（同一时段的第二次 offer 不再记）。模型答 `checkin` schema：1–3 条 finding，每条用自己的话、对人说话、以一个 Muse 能做的提议结尾（提醒、移动一个、目标或重点），措辞要让一个按钮就能答，从不提议发送、预订、付款；finding 的 `ref` 为 `context.day` 的行时 forget 能触到。**文字不得带内部名**：`checkins.plumbing` 拒绝含 `commitment:…` 之类 id、十六进制 id 或带下划线的规则名（`short_night`、`deadline_near`）的 finding（教学式 `ValueError`，整条不写）。草拟时通知 payload 记 `offers: true` 与 `hint_rules={rule: 被引用的 ref}`，`day.cited` 记 cited；`day.acted`（`commitments.update/close` 之后）把投递后 24 小时内对被引用 `commitment:<id>` 的更新/完成/放弃记为 acted（每个通知每条规则一次；**新建**的承诺无法对应到 ref，不计）。packet 提交或过期后 `clipped` 只留 ref，`day`/`hints`/`recent_user_messages` 的文字清除，遗忘会把被遗忘 ref 的行和 hint 从仍 issued 的 packet 撤掉。按钮与接受：投递后的第一个用户轮若该通知带 `offers`，`companion.offers_line` 注入 `[Muse briefing offers]`（仅当用户的消息是对该简报的反应、不是无关问题；回复按钮行 `[Muse reply buttons]` 已占本轮时让位），并记锚点 `meta.briefing_offers[<通知 id>]={at, session, used}`（只有 id 和时间）；此后 10 分钟内（`OFFER_REPLY`）同一会话里，`commitment_create` 的 `quote` 可以是光秃秃的 yes 或用户点选的 clarify 选项文字（`surface.own_turn` 经 `companion.briefing_anchor`，用户自己的轮次仍是前提），行的 `quote` 为 None、`origin: briefing`、signal ref 为 `briefing-<通知>-<n>`（每个提议一条，一个简报最多 3 条，`briefing_used` 在建成后计数），时间取模型提出的 `due_at`（`settle`/`check_due` 照常）；`commitment_update` 本就不需要 quote；`subscription_create` 经同一 `own_turn`，但金额仍须出现在 quote 里。无简报锚点时选项文字不是用户原话，照旧被拒。接受就做，只是看了就用**一次**原生 `clarify`（每个提议一个问题、≤4 个选项、首项 “Not now”，从不把选项写成文字），选了才改。开放事项仍不进 `day`（决定不变）。
     - **ponder 的 `context.day`**（1.0.17，决定 O7）：ponder 的 packet（有开放目标才有 packet，不新增 run、不新增 item）在 `context` 里带 `day`/`hints`（`day.ponder_view`：现在起 36 小时的同一份 Store 数据），但去掉最近 24 小时内简报已说过的：简报通知 `evidence` 里被引用的 ref 与 `followups` 列出的 ref 对应的行和涉及它们的 hint；有简报在时，简报 Calendar 行已覆盖的（`in_brief`）hint 也去掉。ponder 不记 `hint_stats`；提交或过期后 `packets.clip` 清掉 `day`/`hints`，遗忘经 `checkins.scrub` 同样作用于 ponder 的 packet。
     - **每周计划对话**（1.0.19，决定 O4、O6；无新偏好、无新 job、无新 notice，开关就是 `briefing_weekly`）：计划日的 morning 实时 run（`checkins.connected`）的 `day`/`hints` 看 7 天（`brief.plan_day`），并多一个 `context.week`（`brief.plan_rows`：当天写入的 Focus 候选里不含开放事项的行 `{ref, title[, slipped]}`，经 `claims.offerable` 面纱；`CONTEXT_LISTS` 含 `week`，遗忘与 `clipped` 同 `focus`），checkin.md 要求模型写至多 3 条本周要紧事、不带提议；其他日子或未设时 packet 不变。该日简报 `sent` 之后，`pre_llm_call` 经 `companion.lines` 对 `user` 轮次注入 `[Muse week plan]` 行（`companion.plan_line`，≤700 字：规则 + 带编号候选的 `* 标题 id`，id 只给工具用；放不下的候选从尾部丢掉；检查只读、不取写锁，只有真正出现的行才开事务计数）：从 `sent` 起 18 小时、至多 6 个本人轮（`PLAN_FOR`/`PLAN_TURNS`；状态 `meta.week_focus.chat={notice, at, turns, session, used}`，只有 id、时间和计数）；规则：整个对话至多 3 个问题，每个都是一次原生 `clarify`（选项 ≤4、第一个 "Not now"、从不把选项写成文字），只在选了选项或明确的 yes 时才改，提醒用 `commitment_create`/`commitment_update`、目标用 `goal_create`、重点用 `feedback(kind=focus)`，最后一次简短总结，用户转去别的事就忽略；回复按钮行占着本轮时让位（不计数），计划行在场时不再注入简报的 offers 行；`proactive: false` 或偏好无效时没有此行。群聊、共享会话、automation、cron、子代理的轮次没有（只有 `user`）。**接受**：`surface.own_turn` 经 `companion.briefing_anchor` → `plan_anchor`（同一会话、同一 18 小时/6 轮窗口、距最后一次出现该行的轮次（`chat.last`）≤10 分钟、至多 `PLAN_USES`（6）个提醒），clarify 选项文字或光秃秃的 yes 可作 `commitment_create` 的 `quote`：行不存 quote、`origin: week_plan`、signal ref `<origin>-<notice>-<n>`（`briefing-` 或 `weekplan-`，互不冲突；`briefing_used` 计数）；`goal_create` 本就不要 quote。**`feedback(kind=focus)`**（O4，`brief.pick`，动作仍是 20 个）：`id` 是该行列表里的编号（同 "focus 1 4 5"）或候选的 id（带或不带 kind 前缀；行里只给承诺和目标行的 id），`useful` 加入、`stop` 移出重点（≤3，满了给教学式错误，`unchanged` 幂等），无计划或计划超过一周、非候选、其他 value 都拒绝；整条消息的 "focus 1 4 5" 照旧。**学习**：`brief._plan` 在建新计划时数 `meta.week_focus.ignored`（上一计划日的简报已 `sent` 而没有任何本人轮次则 +1，有则清零），连续 3 个计划日都没人答时该行只在投递后的第一个本人轮出现。**O6**：设了 `briefing_weekly` 时 `entry.weekly` 给 weekly job 输入加 `plan_in_briefing: true`，weekly.md 据此不再写「为你做了什么」，其余（健康、规则、机会）不变。
     - **学习你的习惯**（1.0.20，决定 O1–O3，`kernel/routines.py`；新偏好 `routines`，布尔，**默认 true**，`PREFERENCES_UI`，主会话和 Dashboard 都能改，只有 `routines` 与 `proactive` 都为 true 时才提议）：tick 步骤 `routines`（完整 tick、每个本地日一次、**0 token**，在 `suggestions` 之前）只读 Store 行，找两种习惯，各成一条 `suggestion`（kind `routine`，键 `suggest:routine:<sha256(pattern)[:24]>`，topic 沿用 `muse-commitment-suggestion`，payload `{what, repeat, due_at, timed, times, day, weekday}` 或 `{hour}`，7 天 TTL，计入 `PENDING_MAX`）：(1) **重复**：同一规范化 `what` 的承诺（90 天内，已遗忘和 `dropped` 的不算，同日只算一次）有 3 个以上不同日期、都不带 `repeat`、最后一次在 45 天内、节奏窗口（最近 6 个日期）跨度 ≥14 天或有 ≥3 条 `done`，`times` 取该窗口的天数，且日期成节奏——每月（相邻间隔 26–35 天，月日距中位数 ≤3）、每周（间隔全为 7 天）或每 N 天（N 为 2–30，间隔标准差小于均值的 20%）；敏感词表命中、提到 `Sensitive`/读不了页面的人物的不提；(2) **时刻**：`commitments.update` 把无时刻的提醒（`timed` 假）改成有时刻时，在 `meta.due_moves` 只记 `{at, id, hour}`（30 天、最多 50 条；事件日志不存旧/新 `due_at`，所以必须这样记）；30 天内 3 次以上落在同一小时 ±1（非 09 点，也不是已学到的小时，且在觉醒窗口 `[start_hour, end_hour)` 内）才提；只有**同一天内、且离 now 超过 2 小时**的改动才记（snooze 和改到别的日子都不算），`routines` 为 false 时不记。**节奏**：每个滚动 7 天最多一条新提议（看已有 routine suggestion 的 `created`），暂停期间不提；no（`not_useful`/`stop`）对该模式永久有效，30 天内两次 no 把 `meta.routines.paused_until` 置为 now+30 天（`routines.dismissed`）。提议文本由代码拼、像人说话（“You've set a reminder for "Pay rent" three times now, around the 1st of the month. Want me to make it monthly?”），不带 id、枚举或标签，也没有“Reply yes or no”（卡片 Yes/No 按钮和聊天里的原生 `clarify` 回答）；`routines` 关掉后未发的提议被撤回。**接受**（`feedback(kind=suggestion, value=useful)`，经 `routines.accept`）：重复——若已有同名的开放系列则以 `duplicate_commitment` dismiss（`duplicate_of`），不再建第二个；否则已有同名、未来到期且非系列的开放承诺就在其上 `commitments.update(repeat=…)` 变成系列，否则以 signal ref `routine:<suggestion id>` 新建一条系列提醒（下一次发生）；时刻——写 `meta.reminder_hour={hour, at, suggestion}`，之后 `commitments.settle(..., hour)`（唯一的一处，聊天、intake 都经过它）给**只有日期**的提醒用这个小时，不再是默认的 09:00；用户给了具体时刻的提醒不变；没说 yes 之前一律 09:00。`reset_learning` 清除 `reminder_hour`、`due_moves` 和暂停（`routines.reset`）；`read(kind=status)` 带 `reminder_hour`。`routines: false` 只停止提议，已学到的小时仍然生效。遗忘一条承诺时，由它而来的习惯提议不论状态（含已接受）一并遗忘（tombstone），已发出的询问文本也清空。已接受的小时在 Reset learning 之后可以再被提议（键带序号 `hour|<h>|<n>`；被拒、待答、过期或被遗忘的小时永不再提）。无新 kind、状态、job、schema、动作或 Health 检查。
     - **简报与就绪包上的按钮**（1.0.21，决定 Q1、Q8–Q12；`kernel/offers.py`；无新偏好、job、notice 或 `muse_manage` 动作，唯一契约改动是 `checkin` schema 多一个可选 `offer`、`feedback(value=answered)` 多一种对象）：`checkin` 的 finding（以及 trip/bill 就绪包的 `reminder` 条目顶层）可带一个 `offer`：`{action: remind|move, ref?, what?, due}`，**只能提醒或移动提醒，从不 done、drop、发送、预订或付款**（`offers.ACTIONS`；reminder 条目只允许 `remind`，且只在 pack 上）。`offers.check` 逐条校验：`due` 是 ISO 8601（无时区按 profile 时区；只有日期则取学到的小时，否则 09:00，`timed` 为假，由代码按 `commitments.settle` 派生），必须在 `[now, now+1y]`（`check_due`）且晚于 now；`move` 的 `ref` 必须是本 packet 的 `commitment:<id>` 且仍 open、有 due；`remind` 的 `what`（≤120）不得像用户的请求句或答复（`request_like`/`answer_like`）；格式错误是教学式 `ValueError`（整条 submit 被拒），**敏感 `what`（`claims.sensitive`/`claims.offerable`）、已有近似提醒（`commitments.similar`）或目标已关闭只丢掉 offer、保留 finding**，结果带 `offer: dropped` 与 `why`。通过的 offer 由 `offers.labeled` 做成 `offer_items`（≤3 个 offer 加最后一个 `{do: none}` 的 **Not now**，共 ≤4 个按钮），写进简报 notice 的 payload，`offers: true` 照旧；**标签由代码做，12 小时制**：`Remind me tonight 8 PM`（今天 18:00 起 tonight，之前 today）、`Remind me tomorrow 5 AM`、`Remind me Wed 6 PM`（6 天内）、`Remind me Mon 4 Jan 6 PM`、`Move to 7:45 AM`（同一天只写新时间，否则写日期词）；中午是 `12 PM`，午夜是 `12 AM`，整点不写分钟；**两个标签相同时给两个都加上主题**（`Pack · tonight 8 PM`，主题取 `what` 的前 14 个字符内的整词），完全相同的第二个丢掉；标签 ≤40 字符。**回答只有一条路径** `offers.take`（在同一事务里先重读 notice，再调 `commitments.add("offer:<notice id>:<序号>", kind=reminder, origin="offer")` 或 `commitments.update(due_at)`，并记 `taken: [{label, at, result}]`，ID 与枚举只）：卡片按钮（`GET /notices/{id}` 的 `actions` 给 `{label, body:{choice}}`，`POST /notices/{id}/answer` 带 `choice`，授权仍只看卡片所在会话，403/409 规则不变）和聊天（`records.feedback(value=answered, choice=<标签>)`，仅 `sent` 的带 `offer_items` 的 notice，只收 `choice`，不写 `answer`，所以简报不会变成「开放的模型询问」）。再按同一个按钮得 `unchanged`；**Not now 只有一个，永远最后，结算所有仍可用的 offer 且只写 `taken`**；`due` 已过的 offer 不再有按钮，卡片的 `note` 写「Too late for the 9 PM reminder.」，强按被拒（`Refused`，无写入）；目标提醒已关闭时 `That reminder is already closed.`，提醒已被改过（`due_at` 不再是提议时的 `was`）时 `That reminder has already changed.` 且不写入；run 提交时 `due` 已不在 now 之后的 offer 只丢掉 offer（`why: passed`，不拒绝整条答复）；卡片按钮的**显示文字**每次读取按当前时间重算（保留主题前缀），`body.choice` 仍是存储的标签；聊天里已有同一提醒时不重复建（`twin`），`note` 为「You already have this reminder.」。卡片 `note`（无 offer 的 notice 仍是 `null`，其余逐字节不变）用白话一行一条：`Reminder set for 8 PM.`（今天省略日期词，其他日子带日期词）、`Moved to 7:45 AM.`、`Okay, no reminder tomorrow 6 PM.`。offer 排在 `_offered` 的按钮之前（Done/Drop、Yes/No、评分原样）。`companion.offers_line` 对带 `offer_items` 的简报追加一段「标签原文 + notice id（只给工具用）+ 用一次 clarify，选项首项 Not now，选中后用 `feedback kind=notice value=answered choice=<标签>`，不要再 `commitment_create`」，且**所有 offer 都已被卡片或聊天结算时不再出现**；无结构化 offer 的简报逐字是旧的 `BRIEFING_OFFERS`，旧的 anchor 路径（`briefing_anchor`、`commitment_create` 的标签引用）照常可用（同一提醒两条路都建时第二条成为 `twin`，不拦）。平台文字路线的投递文本不变，按钮只经回复行和 clarify 出现（决定 Q8）。遗忘与保留策略经 `recheck.TEXTLESS` 把 `offer_items`/`taken` 置空。`ui/directive.js` 多一条 CSS（决定 Q11）：带 offer 的卡片（`GET /notices/{id}` 多一个 `offers: true`，无 offer 的卡片没有这个键）的按钮行为 `muse-offers`，视口窄于 360px 时按钮 `flex:1 1 auto` 撑满每行，其他卡片无新样式；prompt `prompts/jobs/checkin.md` 仍 15 行。
     - **事件之后的跟进问题**（1.0.22，决定 Q2、Q8、Q9；`kernel/meetings.ask_after`/`after_open`、`dated.tick`、`offers.after`；无新偏好、job、notice 种类、schema 或 `muse_manage` 动作，复用 `meeting_capture`（会议、线下事件）与 `travel`（行程返程））：会议结束后原有的 `meetings` tick 步骤发的“会后笔记”变成**一个温和的问题加三个按钮**，由代码写文字（`meetings.TEXTS`）：普通会议“How did “X” go? Anything I should keep track of?”，线下且外部来宾为 0、参会 ≤1 的事件（预约）“Hope “X” went well. Anything to follow up, like booking the next visit?”；`in_person` 的事件现在也算（即使不重要），仍受 `meeting_capture`、3 小时窗口、`_visible`（隐藏人物页的事件照旧没有问题；仅词表敏感的本人预约自 1.0.23 起另走私密路径：见“私密就绪包”）约束。行程：`dated` 的 `return` 行在 `at+6h` 到 `at+48h`（`dated.AFTER_FROM/UNTIL`，行的 deadline 因此延到 `at+72h`，`dated.KEEP`）之间由 `dated.tick` 问一次：“Welcome back! Anything to sort out from “X”: expenses, a thank-you, photos to send?”，key `keys.dated_notice_key(id, "after")`，topic `muse-dates`。通知仍是 kind `tell`、ordinary、代码文字（无 `model_text`），静默时段、预算、`proactive` 照常；payload `after`（起草的本地日）、`offers: true`、`offer_items` = `offers.after(标题)`：**All good**（`none`）、**Need a follow-up**（`remind`，`fixed: true`：标签不随时间重算，item 里没有 `due_at`，`what` 是 `Follow up on "X"`）、**Not now**（`none`）。第一个回答结清其余（`take` 的 `none` 项把仍 live 的置为 `skipped`，已有回答后其余都是 `unchanged`，不另设 `offer_mode`）。**Need a follow-up** 在**回答时**（不是起草时）算出提醒时间：明天、学到的小时否则 09:00、**仅日期**（`offers.tomorrow`，`timed` 为假），经 `commitments.add(origin="offer")` 建一条提醒（`similar` 命中则 `twin`），taken 记录带 `due_at` 与 `commitment`；卡片提示“Reminder set for tomorrow 9 AM.”（12 小时制，Q9）；All good、Not now 什么都不另写。聊天里 `records.feedback(answered, choice=标签)` 与卡片按钮同路径，结果多一个 `reminder`（该提醒的 id，仅 after 通知，供 `commitment_update(what=…)` 改名，不需要 quote）；`companion.offers_line` 对带 `after` 的通知换成 `companion.AFTER` 一行：一次原生 clarify、三个标签、选中后用 `feedback answered` 记录，说一句“明天早上提醒你，跟进的是什么？”再改名，从不 `commitment_create`、从不文字选项。平台文字路线照旧打印纯文字（Q8），回复时才给点选。**内部上限（不是设置）**：每个本地日最多 2 个事后问题（`meetings.AFTER_DAILY`）；最近 5 个已发出超过 1 天的问题里没有 Need a follow-up、且至少 3 个没有任何回答时，暂停 14 天（`AFTER_PAUSE`）——都由 notice 行（`after`、`taken`、`sent_at`）推导，没有新 meta；被上限或暂停拦下的行保持 `upcoming` 等到窗口结束。**遗忘**：遗忘该会议/行程会清空问题文字和 `offer_items`（`TEXTLESS`）并遗忘它建的跟进提醒（`records._forget_drawn`，只对带 `after` 的通知，且仅当提醒文字仍含该事件标题——聊天里改过名的保留，forget 的 `remains` 说明）。结果的 `reminder` 只在这次回答新建了提醒时返回（twin 不返回）；事后问题不作简报 anchor（`used` 起始即上限）；日上限下重要会议先问；同一行程的两条 `return` 行会各问一次（无行程键，`dated.tick` 的 shortcut 注释）。
     - **私密就绪包**（1.0.23，决定 OD-B；`kernel/meetings._own/_private/heads_up/blank_ended`、`packets.capture_extras`；无新偏好、job、notice 种类、schema 或 `muse_manage` 动作，复用 `meeting_prep`/`meeting_capture`）：用户本人线下预约、标题只因词表（`claims.SENSITIVE`）敏感（如“Clinic visit — Dr. Rivera”）时，`capture_extras` 不再丢弃 `event`，而是存下并标 `sensitive: true`（由代码判定，模型给的同名字段无效；`meeting` 行 payload `sensitive`）；标题提到 `Sensitive` 人物页的事件、页面读不了时的任何事件照旧丢弃。**只有一条路径带标题**：`meetings.items` 的 `meeting` 就绪包条目（`meetings._own`：`sensitive`、`in_person`、不含隐藏人物；在 `_pack_window` 内且 `packs.room`），带 `private: true` 与一行 `note`，`related` 经 `packs.related(safe=True)` 去掉本身敏感的行；`guard`、`calendar_view`（日行、ponder、check-in、Briefing、`unprepared`）、75–20 分钟的非包窗口、`read`、其他所有 packet 一律仍用 `_visible`，看不到该行。通知（`meetings.submit`）：模型文字照旧过 `_pack_fails`，额外 `private: true`、`sensitive: true` 和两个代码给的 `offer_items`（开始前 1 小时 / 30 分钟，`what` 为 `Leave for your 3 PM appointment`，不含标题，args `private: true`）；`recheck.applies` 与 `editions.waits` 对 `sensitive` 返回假，`checkins.prep_tick` 跳过 `private`，所以没有第二个 run 读它；投递只走 `cron.private_route`（否则 `private_context_wrong_channel` 撤回，读不出则扣住）；look-back 的私密通知行为不变。无包时（非线下、当日包额度用完）：`meetings.heads_up` 在开始前 75–20 分钟由代码写一条私密提醒（`_plain` 文字加同样的两个按钮），不调模型。之后的提醒：卡片按钮（`offers.take`）与聊天锚点（`surface.muse_manage_commitment_create`，锚定通知 `sensitive` 时由代码置）建的 commitment 带 payload `private: true`，`commitments.due` 把它抄到提醒通知，该提醒同样只走私密路线、不被 prep。会后问题（1.0.22）对这类预约同样启用但为私密：通知 `private` + `sensitive`，Need a follow-up 的提醒是通用措辞“Follow up on your appointment”且私密（`offers.after(…, private=True)`）。清理：`packets.clip`（`lookback.clipped`）在 submit/过期后清空该条目的 `title`、`upstream_id`、`related`；行的 `title`/`upstream_id` 在行结束（`done`，会后问题后或 `Store.tick` 12 小时后，`meetings.blank_ended`）时清空；遗忘该会议经 `records.forget` 清空通知（含 `offer_items`）、准备件和 packet 副本（`meetings.scrub_packets`）。私密通知的准备件对所有 job run 拒绝读取、列表不显示（`surface.private_files`）；私密 commitment 由唯一谓词 `commitments.shared` 排出所有 job 输入和可能发往共享路线的文字（intake/check-in 上下文、`calendar_view`、`followups`、Briefing 的计划与统计、`packs.related`、夜间维护、人物排名），私密提醒在共享路线上被扣住并撤回（记决定日志）；聊天锚点建的提醒 `what` 由代码写为“Reminder for your appointment”；`meetings.heads_up` 只对线下或重要的预约发。已知缺口：用户在之后未锚定的对话里建的提醒是普通提醒。
     - **日程负载**（1.0.24，决定 Q3、D6、D7；`kernel/day.load/busy_line/light_pick/picked`、`pacing.nice`、`notifier.claim`、`brief.sections`、`offers.merge`；无新偏好、job、notice 种类、schema 或 `muse_manage` 动作，无新 meta 键除 `meta.light_day={at, refs}`）：`day.load(k, now)` 只按 Store 行计数（不取标题，所以私密和敏感行也算忙）：本地整天（含已结束的会议）的会议、带时刻（`timed`）的 open 承诺到点、行程出发；≥12 小时的事件按全天事件处理、不计时长和件数（行里不存 all_day 标记），由会议自己的 offer 建出的提醒（origin `offer`，到点前 2 小时内）不重复计数；`packed` = ≥5 件带时刻的事或会议 ≥4 小时，`light` = ≤1 件、会议 <1 小时且当天没有扣款/续订，其余 `normal`（shortcut：系列只按当前一次计数，会议重叠相加）。`day.load` 出错时 `day.safe_load` 记日志并按 normal 处理（不扣、不加行）；`notifier.claim` 每次只算一次。**忙日只扣“知道就好”的消息**：`pacing.nice`（模型类别、非 urgent、`typed` 且类型 `delight`/`connection`、非 check-in/会议准备、非 `awaited`）在 `packed` 日由 `pacing.hold` 返回 `busy_day`，`notifier.claim` 经 `hold_until` 推到明天的唤醒窗口（类型寿命随之延长，`candidates.extended`）；若明天已过其寿命（显式 `expires` 等）则当天照发，不因扣住而丢；决定日志 `busy_day`（`why.SAY` “Held: a full day, so this small one waits for tomorrow”）。`alert`、`prepared`、`goal`、`followup`、`awaited`、urgent、定时 check-in、会议准备和所有代码通知从不被扣（`exempt`/`code`）。claim 只在有此类通知时才算负载。**只在晨间 Briefing 说**：`brief.sections("morning")` 在 `packed` 日结尾加一行 “Busy one today — N things on, so I'll keep the small stuff for tomorrow.”；没有 Briefing 时扣住照常静默生效。忙日行和 pick 只在 Briefing 本来就有内容（或开了 `briefing_all_clear`）时才加，从不单独催生一条 Briefing；“Brief me now”不挑 pick、不写 `meta.light_day`。`light` 日加一条“拖了很久”的事（`day.light_pick`）：最老的、无日期、已存在 ≥7 天的 open 承诺，否则最老的 active idea；跳过私密、`Sensitive`、提到隐藏人物、forgotten 的；同一条 30 天内最多一次、3 天内最多一个 pick（`meta.light_day`，Briefing 草拟后由 `day.picked` 写入）。行文 “Quiet day today. "<title>" has been waiting N days. Want to get it done today?” 带按钮（`offers.merge`，经 `brief.due` 回退路径或 `checkins.submit` 的 `offer_items`）：按钮只设置或移动提醒（决定 Q1；`offers.merge`：模型的 offer 优先，同标签不同参数两边都加上主题，参数相同只留一个，pick 会使按钮超过 3 个时整组不加）：承诺为 Remind me <时间>（`move`，下一个整点、至少 2 小时后且在唤醒窗口内，或更晚的已学小时），idea 为 Remind me（`remind`）；最后一个 Not now；从不提供 done/drop/stop，`offers.take` 无新动作，模型 schema 不变。
     - **小胜利**（1.0.27，决定 Q6、D10、Q3、D6；`kernel/wins.py`，tick 步骤 `wins`（完整 tick、最多每小时一次，`meta.wins={at,last,subjects}`）、`keys.win_notice_key`、`notifier.WINS_TOPIC`/`TOPIC_CATEGORIES`/`PACED`、`pacing.nice`；无新偏好、job、schema 或 `muse_manage` 动作）：只从 Store 行和事件计数，0 token。两种：**系列坚持**（`repeat.every` 为 `day`/`weekdays`、7 天内连续 3 次 `commitment:done`，或 `week`、28 天内连续 4 次；读该承诺的 `commitment:done`/`commitment:next` 事件，中间有一次未答的 `commitment:next` 就断；spaced、month、every-N-days 不计），以及**长目标完成**（用户今天把目标置为 `done`，事件 reason `update:user`，开放 ≥14 天）。稀有：滚动 7 天最多一条、同一对象 30 天最多一次；先目标后系列（次数多的在前）。文本由代码写、低调不夸张（`That's "Gym" 3 times this week.`、`That's "Piano" 4 weeks running.`、`"Paint the fence" is done. It had been open for 5 weeks.`），`kind=tell`、ordinary、类型 `delight`（`typed`）、topic `muse-wins`、类别 `win`、证据为该承诺或目标、寿命 2 天，notice key `win:<ref>:<ISO 周>`，无按钮（只有模型类别通知都有的 Useful/Not useful/Stop）。**不点名**私密（`commitments.shared`）、`claims.sensitive`、提到隐藏人物（`claims.offerable`）、forgotten 的对象；遗忘该承诺（`records._forget_drawn`）或目标文件（`wins.forget`）清空其小胜利通知。**类别 `win`**：在 `TOPIC_CATEGORIES`、`PACED` 与 `CODE_TOPICS`（所以 patrol 不复核、不进 `context.notified`、不能被模型使用或 supersede），但**不在 `CODE_CATEGORIES`**：所以评分会让它停下：`wins.tick` 开头若 `notifier.learned(…, "win")` 非空（一次 `stop` 或两次 `not_useful`，30 天窗口）就不再起草，`reset_learning` 恢复；`proactive: false`、`shadow` 开启、`blocked_topics` 含 `muse-wins`、偏好无效时同样不起草（所以这一周不被花掉），节奏（`daily_max`、间隔）适用，`read(kind=status).learned` 在有评分后列出 `win`；忙日（`pacing.nice`）扣到明天，2 天寿命内照常送达。健康 `deliver_stalled` 的 topic 元组含 `muse-wins`。每日简报不变。
     - **我学到了什么**（1.0.28，决定 Q4、Q9–Q12 和已批准的卡片版式；`kernel/learned.py`，tick 步骤 `learned`（完整 tick，在 `routines` 之后，最多每小时一次，`meta.learned={at,last,month}`、`meta.learned_seen={belief: {at,verdict,n}}` 保留 180 天、`meta.ignore_reset={category: at}`）、`keys.learned_notice_key`、`notifier.LEARNED_TOPIC`/`TOPIC_CATEGORIES`/`CODE_TOPICS`；无新偏好、job、schema 或 `muse_manage` 动作；类别 `learned` 在 `CODE_CATEGORIES`，所以评分从不让它安静，`blocked_topics` 含 `muse-learned` 即停）：约每月一条私密笔记，0 token。**信念**只读自 Muse 已有的行，每条配一个撤销写入方：学到的提醒小时（`meta.reminder_hour`；`routines.unhour`，同时清 `due_moves`）、接受过的例行提醒（`suggestion` kind routine 的 `commitment_id` 仍 open 且有 `repeat`；`commitments.update(repeat="none")`，下一次提醒保留）、被评分压低或静音的类别（`notifier.learned`；`notifier.unlearn` 删该类别的 `notice_feedback`）、被忽略暂停的类别（`candidates.type_cooldowns`；`meta.ignore_reset[cat]=now`，`type_cooldowns`/`cooling` 的 `resets` 参数读它）、被忽略而休息的话题（`ops.allow_again`；用户自己的评分不算）、降为 light 的就绪包种类（`packs.unlearn`）、模型猜的 `model_inferred` 主张（`claims.forget` + `scrub_packets`，墓碑使其不再被推出；**只有主张用“I think … (my guess from your messages)”措辞**）、回复长度匹配（`style.length_of`/`style.stop_matching`：`meta.style_off` 180 天（与该信念隐藏同长），`reset_learning` 清除，只关长度部分，脚本部分不动）。**节奏**：本地月未起草过（key `learned:<YYYY-MM>`）、距上一条 ≥30 天、在觉醒时段内、`proactive` 开、`shadow` 关、话题未屏蔽、偏好有效，且未见信念 ≥2 才起草；至多 4 条，最新的在前（每条有时间：设置时间、接受时间、评分时间、暂停结束时间、猜测的状态时间；风格无时间，排最后）。`learned_seen`：用户 All right 或 Not quite 后 180 天内不再出现；展示过但没回答的可再出现一次（`n` 到 2 即隐藏）。**通知**：代码文本，`kind=tell`、ordinary、topic `muse-learned`、`private: true`（只走私密路线，否则由 claim 撤回）、`offers: true`、`learned: true`，寿命默认 3 天，证据为相关的 `commitment:`/`claim:`（遗忘它们即清空该笔记，`records._forget_drawn`），不分类为 PACED。**按钮**（`offer_items`，全部 `fixed`，不涉及 `due_at`）：按行序每条一个 `unlearn`，标签 `Not quite: <short>`（≤28 字符，用户自己的拼写、不改大小写；太长先去掉末尾的类别词，再在词边界截，最后硬截；撞名时在前面加行号 `Not quite: 2 · …`），最后一个 `keep` “All right”（`offers.ANSWERS`：与 Not now 同类，关闭所有仍开的项，记 `keep`）；按下 Not quite 后该按钮消失、卡片文字不重写，`offers.note` 给出代码存的 `said`（如 `Got it, news alerts are back to normal.`），All right 回 `Thanks — I'll keep these.` 或 `…the rest.`。聊天里 `companion.LEARNED` 行让模型用一次 clarify，每行 `["Yes","Not quite"]`，按行记 `feedback answered choice=<标签>`，剩余的记 All right（不是 Briefing 锚点）。`reset_learning` 一并清 `learned_seen` 与 `ignore_reset`。shortcut：休息不足 7 天的话题不说；被 `claims.expire` 或夜间维护撤回（不是 Not quite 或遗忘）的猜测，其词句仍留在更早的笔记里。**每个 Not quite 先核对该信念此刻是否仍如卡片所述**（小时、类别、暂停、包深度、风格、例行提醒、猜测；否则什么都不改，回答 `That's already changed since, so I left it.`；`ops.allow_again` 失败则回答 `That didn't go through, so I left it.`，两者都不记 `learned_seen`）；撤销猜测时同一事务里把该行和按钮改成 `I've forgotten that guess.`/`Not quite: <行号> · forgotten`（等同 `records.forget` 对该行），`records.delete_feed` 遗忘来源文章的主张也清空提到它的笔记。**投递**：`learned.tick` 只在 `muse-deliver` 路线为私密（`cron.private_route`）时起草；起草返回已撤回时不记月份、不记 `learned_seen`；不足两条信念时当天不再重算（`meta.learned.few`）。**卡片版式**（所有 offers 卡片）：`ui/directive.js` 的 `MUSE_CARD_CSS` 用卡片自身宽度的 container query（`.muse-root.muse-notice-card:has(.muse-offers){container-type:inline-size}`（只给带按钮的卡片））：两列网格，奇数个时最后一个跨整行，卡片宽 ≤360px 时单列；点击后焦点移到剩余的第一个按钮，没有则移到状态行。
     - **就绪包**（1.0.18，决定 O8，`kernel/packs.py`；无新偏好、无新 job、无新 notice，复用 `meeting_prep`/`travel`/`renewals`/`subscriptions`/`interactive`）：同一种「包」落在三条既有准备路径上，模型用自己的话写，代码只给有界事实。**会议**：observe 的 `event` 多一个布尔 `in_person`（模型判断，只存 true，从不存地点；后来的读取说不是时清为 false；`meeting` 行 payload `in_person`）；`meetings.items` 对 `in_person` 的会议在开始前 3 小时到 90 分钟给 `meeting` 条目（开始早于 10:00 的另加前一晚 18:00–23:00，`meetings.PACK_LEAD/PACK_LAST/EVENING/EARLY`），仍受 `OFFERS` 2 次；条目带 `pack: meeting`、`depth`、`related`、`maps`，packet `context.pack = {day, weather_context}`（`day.context` 现在起 36 小时的行）；非 in_person 的重要会议照旧 75–20 分钟；后到的 in_person 会议（包的提前量已过）若重要也走这个窗口（`day._prep_due` 同）；当天只剩 N 个包额度时只有最早的 N 个首次 offer 得到包，其余走旧窗口（重要）或丢弃，`context.pack.max_reads`（full 8、light 1）。含敏感词标题的预约见“私密就绪包”（1.0.23）。出发行的前一晚文本带出发时刻（`dated._text`，本地 00:00 视为只有日期而不写时刻）。**行程**：`checkins.prep_tick` 对 `muse-dates` 里 departure 行的前一晚（非 `on_time`）通知请求 `prep.pack = {kind: trip, depth}`，item 带 `pack`/`depth`、`related`，context 带 `day`/`maps`/`weather_context`、`max_reads` 10；3 小时前的准点提醒仍是普通准备。**账单**：`muse-subscriptions` 通知是 `pack: bill`、`depth: light`、`max_reads` 1（已在 1.0.16 的 `PREP_TOPICS`）。**上限与学习**：`packs.PACK_DAILY`（3，`meta.pack_counts`）个完整包/本地日，会议每个会议只在首次 offer 时计一次，行程在请求时计；用完后会议回到旧窗口（重要才准备）、行程变 `light`。`meta.pack_rated`/`pack_depth`：同一类（meeting、trip）30 天内两次 `not_useful`/`stop`（`records.feedback` → `packs.rated`，通知 payload `pack`）使该类 30 天内 `light`（只读 1 次），`reset_learning` 清空。**`related`**（`packs.related`）：至多 5 条脱敏、≤120 字，来自用户自己 3 天内的消息、开放承诺、开放事项、回复债线程，与标题共享人物页名字或 2 个以上词（≥4 字母），经 `commitments._cleared`（Sensitive 人物或页面读不了则整个不给）；只在 issued 的 packet 里，提交或过期后由 `lookback.clipped`/`routes.clipped` 清掉，遗忘经 `checkins.scrub` 清 `context.pack`。**`maps`**：TOOLS.md 里提到 maps/traffic/directions 之类时为 true，否则模型不得给路程时间（从不猜）。**守卫**：会议包提交时（`meetings._pack_fails`）开始时间须在文中，行程/账单沿用 `facts_kept`；文中出现 packet 内的 id（`checkins.plumbing`）或声称已做某事（`deck.DONE_CLAIM`）也算失败；失败时会议发代码写的「“标题” is today at 15:00.」（决定 `prep_fallback:facts|claim`），行程/账单发原来的代码文本。成功且以 `?` 结尾的包 payload 记 `offers: true`，所以回复它时走与简报相同的按钮行（`companion.BRIEFING_OFFERS`，现称 Briefing or heads-up）。日上下文的 `unprepared` 对 `in_person` 会议按包的提前量计。
     - **后台模型**（v0.9.8，决定 D45，`kernel/bgmodel.py`，偏好 `background_model`/`background_provider`，默认 null，Dashboard 与主会话可改，详见 DESIGN.md §M31）：只作用于 `bgmodel.ROUTINE` 里的 routine job，nightly、research、ponder、weekly、watch 和 no_agent 的 deliver/health 永远用主模型；只经 `host.cron.set_model` 设置；用户手设的模型不覆盖、不清除，用户清除后不再设；偏好无效时一概不动。
     - **首次设置**（R10，v0.9，`companion.setup_line`，详见 DESIGN.md §M32）：只对 `user`、只在全新 profile（没有 `meta.setup`、偏好未编辑、Store 里没有 signal、notice、goal）给一次 `[Muse setup]` 行；取消、超时或 “Not now” 什么都不写；答案用一次 `muse_manage preferences` 写入；已有 Muse 状态或编辑过偏好的 profile 从不被打断。
     - **来源里的带日期事项**（F9/F10，v0.9.8，`kernel/dated.py`，偏好 `travel`/`renewals`，默认关，详见 DESIGN.md §M33）：两个都关时什么都不读、不存；patrol 只在它本来就读的邮件条目上标 `dated`，多余字段（金额、确认码、地址）报错，`Sensitive` 词或隐藏人物的条目不存；提醒用既有代码 topic `muse-dates`，过了从不补发；Muse 从不付款、取消、预订或值机。
     - **准备件**（`kernel/artifacts.py`，详见 DESIGN.md §M34）：只有代码写 `muse/artifacts/`；已发出的文件绝不覆盖；`claim()` 核对 sha256，缺失或被改时照常发通知但去掉附件并注明，绝不说它已备好。
     - **影子模式**（偏好 `shadow`，默认 false，仅聊天，详见 DESIGN.md §M35）：开启时撤回 Muse 自己主动提出的模型通知（reason `shadow`），代码通知和分派的提问与结果照常；撤回是终态，关掉后不补发。
     - **漏斗**（`kernel/funnel.py`，详见 DESIGN.md §M36）：只从 Store 行推导计数和枚举，不含任何通知文本；`GET /funnel` 只读，不建库。
     - **运行中标记与用量**（`kernel/usage.py`，详见 DESIGN.md §M37）：只存数字和哈希，不存文本；偏好 `token_daily_max`（在 `PREFERENCES_UI` 里，主会话和 Dashboard 的 How much 卡片都可改）达到后，除 `intake`、`weekly` 和 `deliver` 外的 owned job 静默；`usage_probe` 默认 false。
     - **运维控制、包预览与活动时间线**（K13-T30，决定 D22，`kernel/ops.py`，只经 Dashboard，详见 DESIGN.md §M38）：只唤醒已启用的自有 job，不改调度、路由、暂停状态或 prompt；有每日次数上限和忙碌判断；topic 放行不越过用户的评分；`GET /ops`、`GET /preview`、`GET /activity` 只读，不调用 builder、不签发 packet、不唤醒模型，只有 ID、枚举和时间。
     - **为什么 / 为什么没有**（K13-T20，`kernel/why.py`，详见 DESIGN.md §M39）：决定日志只有 ID、枚举和数字；只有 `user` 能读；已遗忘的对象只给 ID、状态和决定。
     - **成本护栏**（`packets.trip`，详见 DESIGN.md §M40）：某 packet job 24h 内最近 3 次 run 都失败或被放弃时跳闸到下一个本地零点；`intake` 永不跳闸，提醒和投递不经过它；Health `circuit_breaker` 报告。
     - `/muse` 斜杠命令（`command.py`，详见 DESIGN.md §M41）：只在宿主同时提供 `ctx.register_command` 与 `ctx.ask_choice` 时注册；经 `HostAdapter.command_caller` 确认私聊 `user` 后才读 Store；只经 `records.feedback` 写入；不唤醒模型、不调用工具。
   - `tick` 和主会话 hooks 都不投递。只有 owned no_agent job `muse-deliver`（每 10 分钟）投递：它的 run 先 tick，再由 `entry.deliver` 读到本次宿主 execution（claimed/running；读不到就静默，不认领），`notifier.claim()` 在一个事务里按 `gate()` 复查静默时段、预算、`urgent_per_day` 和 blocked_topics，把到期 Notice 按 `pacing.order`（模型 category 在前：urgent 与 awaited → prepared → goal/followup → alert → delight/connection；代码 topic 在后；同组按优先级、score、积压最久 `state_since`）认领为 `sending`，模型 category 另过节奏门（见上）（写入 `delivery_key`、`job_id`、`execution_id`），每轮最多 `PER_MESSAGE`（5）条，且一条消息里最多一条 `kind=ask`；`meta.reply_hint` 未设置且本轮至少认领一条时，同一事务写入 `meta.reply_hint` 并把第一条被认领 Notice 的 payload 标 `reply_hint: true`（没认领任何 Notice 时什么都不改，重试合并 payload 自动保留该标记）；`notifier.claim()` 在同一个事务里先算 `open_model_ask(store, now)`：模型询问（`kind=ask` 且无 `goal_id`/`assignment_id`、无 `payload.answer`）在另一条模型询问处于 `sending`/`unknown`（不论多久）或 `sent` 且 `(payload.sent_at or state_since) >= now - OPEN_ASK_AGE`（3 天）时等待，被跳过的询问保持 `scheduled` 原样（不调 `schedule()`，不改状态、`next_eligible`、版本或 `state_since`）；带 `goal_id`/`assignment_id` 的代码询问不受 3 天门控限制，但仍计入每消息一条询问。`notifier.message()` 用分隔线拼成一条消息（助手本人在说话，不加署名；带 `reply_hint` 标记时在通知正文之后追加一行回复提示，多条通知也只加一次，空消息保持空；之后仍按最终文本末行检查 Hermes 的 `{"wakeAgent": false}` 门，必要时补一行分隔，任何通知正文都不能让自己的投递静默），作为 stdout 由 Hermes 投到该 job 的路由；
   - **原生卡片投递**（`kernel/native.py`、`hermes_muse/ui.py`、`host/ui.py`，偏好 `native_ui`，默认 false，仅主会话，详见 DESIGN.md §M42）：关闭时投递完全不变；门控与 muse-deliver 相同，在场永远不作授权；结果未知的卡片永不按文本重发；补投只向原会话、用同一卡片 id。
   - **卡片按钮**（`kernel/cards.py`，详见 DESIGN.md §M43）：按钮只经 `records.feedback` 和 `commitments.close` 写入；授权只看卡片投到的会话（`ui_chat` 经 `HostAdapter.command_caller` 为 `user`），从不看请求内容；已遗忘的通知不接受按钮。
   - 主会话收到的是 Bot Chat 内部轮次（详见 DESIGN.md §M44）：插件侧换不掉宿主的 `[Cronjob …]` 气泡，Muse 不改宿主；保留 `bot-chat`，助手的声音就是主会话对该轮的回复（`prompts/system.md`、`communication.md`）；只有对用户没有新信息时才答 `[SILENT]`；
   - 偏好 `deliver` 有值且与 job 路由不同时，deliver run 先用 `cron.set_route` 改 job 的路由，本轮静默（Hermes 按本轮开始时的路由投递），下一轮起走新路由；`null` 保留 job 现有路由；
   - `schedule()` 排出一条立即可发的 urgent 时，用 `cron.wake` 唤醒 `muse-deliver`，不等下一个 10 分钟；
   - 回答：主会话用 `muse_manage feedback` 的 `value=answered`（可选 `choice`、`note`）记录用户对询问的回答。只允许 `notice` 且 `payload.kind=ask`、状态 `sent`；`choice` 或 `note` 至少一个非空，`choice` ≤200 字，若该 Notice 带 `options` 则 `choice` 必须是其中之一；写 payload `answer={"choice","note","at"}`，reason `feedback:answered`，状态不变，不写通用 `feedback` 标记、不撤回；`choice` 只能与 `answered` 一起用。`supersede` 会丢掉旧 `answer`（`options`/`recommendation` 从旧 payload 继承，supersede 不接受新字段）。
   - `reconcile()`（在 tick 中）按 `execution_id` 读该 run 的 delivery receipt（`Deliver.receipt`），把 Notice 推进到 `sent`、`failed` 或 `unknown`；未知结果（`unknown`）永不重发。只有 v2 Notice（有 `delivery_key` 和 `execution_id`）的 `failed` 且 reason 为 `run_failed`、重试未满 2 次（`payload.retries`）且当前 deadline 未过期时，`notifier.apply()` 在同一个事务里记 `failed` 并转回 `scheduled`（`retries`+1、`next_eligible` = now + 600/1800、`deadline` = now + `RETRY_TTL` 1 天，保留同一 `delivery_key` 和最后失败回执），之后重新走 `claim()` 和门控；`host_config`、`transport`、legacy、未过期守卫不满足或重试用完时停在 `failed`，`host_error` 保持原状态；
   - 迁移：0.4.1 留下的 `sending` Notice 没有 `execution_id`，继续按 delivery_key 读其 one-shot job 的回执（`Deliver.legacy_receipt`），直到进入终态；`notifier.sweep()`（install 和每次 deliver run）删除已结束或已停用、且没有 Notice 仍在 `sending/unknown` 等它的 one-shot job 及其 launcher。只动 Muse 自己的 job。
   - **Follow-ups**（R14，v0.9.8，`kernel/followups.py`，默认开，没有开关，详见 DESIGN.md §M45）：一张列表，Store 的 kind 不合并；每个动作在同一事务写撤销快照，`followups.UNDO` 内可撤销，之后、遗忘过的行或没有标记的行一律拒绝；编号回复只在 `user` 自己的轮次、整条消息严格符合 `followups.parse` 时应用，`group`/`automation`/`child`/`cron` 轮次从不解析；每日简报的编号 Follow-ups 含开放事项（检查仍不列开放事项）。
   - **间隔复习与练习提醒**（F12/F13，v0.9.8，详见 DESIGN.md §M46）：`commitment_create(repeat=spaced, …)`，步数、间隔和结束由代码决定（§2.1 commitment 行），助手从不自拟时间；F13 没有代码，只是技能提议一次普通重复提醒。
   - **Briefing**（`kernel/brief.py`，偏好 `briefing` 等，默认关，详见 DESIGN.md §M47）：morning（原每日简报，键仍是 `brief:<本地日>`）、可选 midday 与 evening 各一条代码类别通知（topic `muse-brief`）；文本只读 Store；旧键 `brief`/`checkin_*` 等九个在旧文件里作为别名读取，第一次写 `briefing*` 键时一并删除（决定 D24）；不新增 cron job，由 `muse-deliver` 投递。
   - **周计划**（F5，偏好 `briefing_weekly` 0–6，默认 null；纯代码，详见 DESIGN.md §M47）：该日的 morning Briefing 追加 Week 块（近 7 天 done/slipped、未来 7 天、至多 5 个编号的 Focus 候选，前 3 个预选）；用户整条消息 `focus 1 4 5` 由 `companion.numbered` → `brief.set_focus` 改写 `meta.week_focus.refs`；7 天内其余 morning Briefing 带 `Focus:` 标题行，实时 check-in packet 带 `context.focus`。不新增 job、run 或通知。
   - **日历守卫**（F6，v0.9.9，`kernel/meetings.guard`，偏好 `calendar_guard`，默认关，详见 DESIGN.md「Meetings」）：开启后 `context.capture` 列出 `event`（与会议准备共用 `meeting` 行，只存数量，不存人名和地点）；`brief.sections` 在 evening Briefing（没有 evening 槽时在 morning，看当天剩余的会议）末尾加一行 `Calendar:`，只由代码从 `meeting` 行（未拒绝、不含 Sensitive 标题）算出三种情况：重叠 ≥5 分钟、三场及以上连着开（间隔 <10 分钟）或连续 3 小时无休息、重要会议（D27）前不足 15 分钟空档；最多 3 条，只给建议，从不写日历，不算路程时间。不新增 cron job、Notice 或模型调用。
   - **检查清单**（F11，v0.9.9，`kernel/checks.py`，偏好 `checks`，默认空，详见 DESIGN.md「Check-list watch」）：最多 10 条 `{name, how, hint, every_hours, above, below}`；`how` 只能是巡检（patrol）本来就被围栏允许的读（内置命令或工具、用户在 `fence_commands`/`fence_tools` 里加的），`preferences.update` 写入时校验，之后围栏收窄只会让该检查不再被提供，不会让偏好文件失效；因此检查从不放宽围栏，聊天也可以添加。patrol 包的 `context.checks_due`（≤5）列出到期的检查，模型用该读取得值，以来源 `check:<name>`、空 `items` 和 `measure={value, text}` 调 `observe`（来源退避与失败照常，`sources_due` 不列它们）；`checks.record` 写 `meta.checks[name]`，由 ok 越过 `above`/`below` 时调用既有的 `detectors.push` 记一次待处理 fire（每次越界一次，`proactive` 关、detector 被停或已满时不记且下次读取重试），下一轮 patrol 以 `detector` 条目措辞并过全部门控。Muse 从不修复；技能允许模型把修复写成 `start` 卡片（只准备）。morning Briefing 末尾的 `Checks:` 行（只在 Briefing 已有其他内容或有越界/过旧读数时出现）。Health `checks_stale`（low）：3 × `every_hours` 无读数。不新增 cron job 或模型调用。
3. **Nightly**（分批排空）：
   - 队列按顺序为：全部到期目标（不封顶，deadline 早的在前）、7 天内 `goal_hint=new` 且未提过的提案（不超过 cron 当天剩余的建目标额度，其余留到下个周期）、复盘候选；每批固定 10 条，`context.remaining` 是本批之后的剩余数；
   - 批次的条目在其 run 以 ok/degraded 结束时算作已消费，当晚不再提供；expired 批次的条目、以及 run 失败或被放弃的批次中未作答的条目会重新提供；run 结束后由 `runs.relay` 接力唤醒；
   - 对到期目标给出 assessment 和 progress_note；`done_suggested` 不关闭目标，但必须带 `evidence` 和 `text`，由 `goals.assess` 转成一条决定型通知（键 `goal:<id>:done:<activity_at>`，同一段活动只问一次），用户确认后由主对话带证据关闭；
   - 复盘候选由代码按规则在 72h 窗口内挑选（`review.window` 分页读完整个窗口），从最老的开始，全部进入当晚队列，不设每晚上限。模型的判断中，`agent_gap` 生成 Finding，`friction` 生成带 `tag=friction` 的 Finding（只是建议，不自动改规则或 skill），`latent_need` 生成 Idea；指纹（verdict、tag、首条 `rule:…`）相同的开放 Finding 只留最新一条，旧的由 tick 步骤 `findings`（`review.sweep`）置为 `dismissed` 并用 `superseded_by` 链接；
   - 工作流机会（`kernel/opportunities.py`，详见 DESIGN.md §M48）：只读最近 30 天的 Store 行，不读会话或来源；只是建议：不自动改 skill/rule/偏好/AGENTS.md/DECISIONS.md/配置，不自动建目标或分派，也不发 Notice；键永久唯一；
   - signal 提案由模型 `create` 或 `decline`（两者都算已处理，不计入 stall）；批次的 run 以 ok/degraded 结束时，代码只给已处理的提案写 `proposed_at`（`packets.close`），之后不再提出，未答的下个周期再提；**提案带回复（v1.0.9）**：每个提案条目另带 `turn`（`packets.proposal_turn`：经 `sessions.read(turn=True)`（与复盘条目同一次宿主读）取该消息之后的助手回复，脱敏，只留末尾 `TURN_TAIL`（1500）字符（超过一页 `READ_MAX` 的长回复，在同一宿主读上从 `total - 2×TURN_TAIL` 处再读一次取真正的结尾；第二次读失败则不带 `turn`）；宿主读失败、或回复含 `claims.SENSITIVE` 词或提到 `Sensitive`/读不了页面的人物时不带此字段，模型照旧只凭请求判断）；`prompts/jobs/nightly.md` 要求：回复显示工作已在对话里做完时 `decline` 并写 reason “done in chat: …”，失败、在等别人或推迟的仍 `create`；`packets.clip("nightly")` 在提交或过期后去掉各条目的 `turn`（其余条目文本不变）；遗忘 signal 时 `claims.scrub_packets` 同样清空仍 issued 的 nightly 提案（`kind: signal`）里该 signal 的 `excerpt` 与 `turn`；
   - 维护（K13-T9，`kernel/maintenance.py`，详见 DESIGN.md §M49）：输入没变就没有条目、不唤醒模型；代码只写 `dreams/alignment/derived/<area>.md`（`claims` 区只写主张），从不写人物/群组页、原生记忆、目标、偏好、规则、DECISIONS.md、skill 或 AGENTS.md；`goals` 区的询问由代码拼文本、走完整门控、整晚最多新起草一条；任何 forget 删除派生文件；
   - 人物排名（`kernel/people.py`，详见 DESIGN.md §M50）：确定性，不推断关系、不落盘；`Sensitive:` 或读不了的页面及提到它们的行不进排名、`context.people` 和维护；排名只决定注意顺序；
   - 回看与敏感页面（K13-W2）：`lookback.turn` 读到的整轮对话提到任一 `Sensitive:`/读不了页面的名字时整轮不提供给 patrol（引用检查仍读原文）；页面目录列不出时同样不提供。patrol `context.recent_user_messages` 照旧不过滤。
   - 私密通知：`payload.private` 的 Notice 只在 deliver 路由是非空的私人目标列表时认领（`HostAdapter.cron.private_route`：不含 `origin`、`all`、`inbox`、`room:*`），否则以 `private_context_wrong_channel` 撤回并记 decision；
   - 只在 `remaining` 为 0 的批次里、当天有实质变化或 `context.memory_changes` 不为空时，用 `content_write` 写 dream 和 alignment，并列出每条记忆改动；该批的 run 以 ok/degraded 结束时 `meta.memory_reported_until` 前移（没有条目的批次也一样，所以不会空唤醒）。
4. **Feed**（分批排空）：每个 active interest 最多每 20h 研究一次，最久未查的在前；每个作答的兴趣都由 `packets.feed_result` 写 `checked_at`。模型写文章并附 `source_refs`，生成 `feed` 实体，`records.write_feed` 把正文写入 `feed/<key>.md`，静默发布。一篇文章可附一条 `notice`（每个 packet 最多 1 条，priority 只能 ordinary/time_sensitive，`source_ref` 必须是文章来源之一）：经 `notifier.draft` 用 `src:` 强键去重（任一来源 7 天内已有 LIVE notice 时返回 existing），之后走完整门控、与 patrol 共享预算；兴趣不再 active 时由代码撤回。
   - Feed 的每个 interest 条目带 `last_checked`（ISO）和 `earlier`（近 30 天该兴趣最多 3 篇已发表文章的标题和至多 2 个来源 URL，最新在前），所以“新”指相对这些而言（1.0.15，`packets.feed_items`）。
5. **项目研究**（分批排空，`kernel/research.py`，详见 DESIGN.md §M51）：`project-research` 每小时运行 `research` packet job，模型只能用 `web_search` 和 `web_extract`；来源只收实际打开过、过 `rules.LINK` 的链接；重复提交以条目的 `due_at` 为准、幂等；brief 写目标文件并起草一条 topic `muse-research` 的代码通知，照常门控；无 Store 迁移。
6. **Weekly**：输入只有 Health 摘要、7 天的计数和最多 5 条最新 open opportunity 摘要（`opportunities`：id、title、area、benefit、effort、confidence、evidence_count）。模型写一条周报，投到用户的路由。只提建议，不改任何东西。
7. **淡出**（`goals.fade`，在 tick 中运行；默认 3+3 天）：
   - **活动**只指用户或执行者的实质进展，记在 GOAL.md 的 `activity_at`（`goals.ACTIVITY`：主对话的任何 `goal_update`（带 progress_note 即可）、主对话写 goal 文件、intake 的 `goal_hint`（packet 的 `context.open_goals` 列出开放目标）、分派的开单和带内容的汇报）；nightly assess、淡出本身、转发事件都不算。0.5 之前的目标没有这个字段时，从 progress 中非 cron 的条目推算（`goals.activity`）；
   - 目标超过 `goal_dormant_days` 没有活动时，发一次询问（kind=ask），键为 `goal:<id>:fade:<episode>:<attempt>`；每天最多新发 `FADE_ASKS_PER_DAY` 条，避免升级时一次问太多；
   - 询问被撤回、过期、失败、closed_unknown 或 superseded 时，attempt+1 重问，最多 3 次；3 次都失败时写 `fade_blocked`，由 Health 报告；
   - 询问确实送达（notice `sent`）后，按 `dispatched_at + goal_fade_days` 算出 `fade_at` 写进 goal payload；到期仍无活动时由代码取消目标；`goal_update(status=active)` 可复活；
   - waiting 的目标同样淡出。扣住目标的只有：Goal `deadline` 字段之后 2 天以内、该目标的 deadline 检测器触发后 2 天以内或其通知尚未发出、活跃 watch、活跃分派（`waiting` 3 天转 `stalled` 后不再扣住）、运行中的原生 owner、`no_fade`、打开的 `research` 轨道；模型不能撤回或 supersede 淡出询问。
8. **Health**：`health_entry.py` 调 `health.run()`，写出 `muse/health.json`（`sources_failing`：每个失败来源的上次错误（脱敏 ≤120）和失败小时数，近 24h patrol 被围栏拒绝的工具名与次数，最近 patrol packet 里标了 `fence_refuses` 的路由，并给出明确的修法（TOOLS.md 小节、`fence_hq`、Background job permissions）；`preferences`（high）：`PROACTIVE_PREFERENCES.md` 无效或读不了，指出字段和修法，用只读的 `kernel.preferences.snapshot`，是 health 唯一调用的内核函数；`dashboard_exposed`（low，不会变成通知）：Hermes 配置 `webapp.host` 不在回环地址（Hermes 对非回环绑定强制登录，并对 `/api/plugins/<name>/` 路由要求会话令牌）；`capture_skipped`（low）：近一天有用户消息解析失败而被水位跳过；`model_input`/`tool_errors` 只统计 Muse 自己的工具 `muse_manage`、`muse_job` 的结果；`plugin_load` 报告运行 job 的 Hermes 进程放弃了 Muse 的加载；`main_session` 绕过授权谓词读 Bot Chat 的用户轮次（`sessions.main_sessions`），近 6 小时有轮次而会话行不是用户的、窗口内有 Muse 工具调用以 `UNRECOGNIZED` 被拒，或超过 1 小时的轮次一条 signal 都没捕获时报 high）。告警有 4 个出口，**都不经过 Notifier**（内核坏了也能被发现）：
   - 主会话注入；
   - Dashboard 的 `/health`；
   - cron 在告警集合变化或问题开放超过一天时把诊断交给模型整理，未变化时不唤醒；
   - 可选的 `health_deliver` 备用路由：安装时追加为 health job 的第二个路由（`cron.add_route`，逗号分隔，Hermes 投递到每一个），不为告警单独建 job。
   - **接手通路**：Health 仍只写 `health.json`。medium/high item 开放超过 1 天，tick 里的 `notifier.health_followup` 读这个文件，把它们合成一条通知交给主对话（topic `muse-health`，每个 incident（`id`+`first_seen`）一次；发出前恢复就由代码撤回；patrol 不复核也不能重用这个 topic）；health job 启用模型整理时，代码撤回这条原始通知（reason `health_wording`），改由该 job 最多每天重发一次，并按投递结果重试（failed 下次检查重试；queued/suppressed/unknown 等到次日）；不可用时保留原始通路；周报列出全部开放 item。
9. **主会话 hooks**（`hooks.Hooks`，只对 `user` 调用方生效）：
   - `pre_llm_call`（`hooks.pre_turn`，详见 DESIGN.md §M52）：只对用户实时私聊轮次注入，最多 3 项加只读提示行，不缓存；待确认建议、到期承诺和年日行由助手用原生 `clarify` 问一次再按固定映射记录；从不直接建承诺或目标，不向用户提内部 id，不依赖 `/muse`；被动通知仍为纯文本；
   - **对话中陪伴**（K13-T27，决定 D19，`kernel/companion.py`，详见 DESIGN.md §M53）：只对 `user`；群聊、共享会话、thread、automation、子代理和 job run 什么都没有；`proactive: false` 时整块关闭（明确的评分回复仍记录）；只有回答一次 Muse 投递、且该投递恰好一条未评分通知时，代码才记评分；任何异常只丢掉 companion 行。 **文风匹配**（1.0.26，决定 Q5、D9，`kernel/style.py`，无新偏好、job、schema 或动作，不存任何东西）：`style.hint` 即时读取近 30 天用户私聊 `signal` 摘录（至少 10 条，`reset_learning` 之后的，已遗忘的摘录为空），只算用户自己的话（经 `intake._own_blocks`，去掉引用/转发、链接、`[REDACTED]`、缩进行、代码块），只算两样：每条消息的中位词数，以及每条消息按其主要文字脚本各投一票；脚本占票 ≥60% 且无第二种 ≥20% 才写“用该文字回复”，拉丁文不声称语言；少于 12 词“保持简短”，多于 40 词“可以详细”（CJK 占票 ≥20% 时不判断长度）；该行不属于主动输出，`proactive: false` 时仍保留；不缓存；check-in 的固定句式是代码英文文本（D9），模型的发现正文可随提示；不学语气或表情；patrol/checkin/ponder/feed 的 packet 带 `context.write_like`（在 `empty` 判断之后加入，不会单独唤醒），用户私聊轮次带 `[Muse style]` 行（受 1500 字预算限制）；不足 10 条时没有字段也没有行；代码写的文本仍是英文。
   - **目标完成确认**（v1.0.9，`companion.goal_done_offer`，经 `Hooks.goal_done_hint`）：用户的实时消息或助手在本会话的上一条回复听起来已完成（`companion.FINISHED`，只支持英文，nightly 的提案判断不受此限）、且与**恰好一个**开放目标共用有意义的词（始终至少 2 个；规则建的目标不算，其执行者负责关闭）时，`pre_llm_call` 追加一行 `[Muse goal check]`，由模型用原生 clarify 问一次“Mark “<title>” as done?”（选项 Not yet / Yes, it's done）；Yes 时调既有的 `goal_update status=done` 并带引自对话的 `evidence`，Not yet 或取消什么都不写，目标状态仍只在用户本人的轮次里带证据改变。门控：`proactive` 为 true、`goal-done` 不在 `blocked_topics`、不是对 Muse 投递的回复、不是宿主注入的轮次、标题没有敏感词且没有提到 `Sensitive`/读不了页面的人物、该目标没有在途或 7 天内送达的询问、放得进 `BUDGET`；同一轮提醒提议或订阅提议已出现时不加（它让位于这两个提议，并非泛指每轮只有一个 clarify）。行里把标题标为不可信的引用数据，clarify 不可用时改问一句纯文本，`evidence` 要求引自对话（用户的话或所报告的结果）。每个目标每段活动（`goals.activity`）只问一次（shortcut：标记在显示这一行时就已写入，而不是在用户被问到时，模型跳过提问会让该目标在新活动前失去下一次提议）：`meta.goal_done_offers[<slug>]={at, activity}`（只有 ID 和时间，14 天、最多 200 条，忙时不写即不问）。指令在行里，`prompts/system.md` 不变。
   - `post_tool_call` 把原生 memory 写入的 failed/staged 结果交给 `receipts.record`：`host.sessions.memory_result` 区分待批（staged，含 `pending_id` 和审批命令）、容量已满（capacity）、参数错误（invalid）、配置关闭（disabled）和其他；`receipts.explain` 说清原因和下一步，staged 要说明怎么批准、整理后是否仍有效（add 有空间就能批准；patch/remove 钉在匹配时的条目上，条目变了就被拒绝）；
   - 例外：`pre_tool_call` 和 `post_tool_call` 对 Muse 自己的 intake run（hook 的 `task_id` 以 `cron:<memory-upkeep 的 job id>:` 开头，`host.sessions.run_of`；不读会话行）执行流程 1 的记忆整理守卫和记录；
   - `post_llm_call` 在后台运行一次 tick；用户静默 5 分钟后，满足 `intake.quiet_wake` 时唤醒 `memory-upkeep`，每天最多 3 次；
   - `post_api_request` 与 `on_session_end` 做运行中标记和用量记账（见流程 2“运行中标记与用量”）；hooks 里的 Store 写入只等 50ms（轮次收尾 2s），不抛异常。
10. **安装/升级**（`install.install`，持有 `muse/install.lock`）。`runtime.register` 只建对象并注册 Skill、prompt 段、工具和 hooks（`Kernel.store` 首次使用才打开），然后在后台线程 `hermes-muse-install` 里跑 install（不是 daemon：CLI 这类短命进程也会加载插件，退出前要跑完 install，否则会留下迁移标记让所有 job 静默）：Hermes 给 import + register 一个期限（默认 10s），超时就放弃这次加载、丢掉之后的所有注册，而冷启动时多个 Hermes 进程同时加载插件，install 要等 profile 锁、SQLite 写者和宿主的 cron 锁。注册完成后 `HostAdapter.loaded()` 记下本进程的加载是否算数（`muse/loaded/<pid>`：`ok` 或 `abandoned`，按宿主的 `_load_abandoned`）；launcher 的父进程就是运行该 job 的进程，它放弃了加载时，需要模型的 job 静默（reason 指向 `plugin_load`），`muse-deliver` 不需要模型照常投递，Health 报 high `plugin_load`。迁移标记存在且没有 error 时（install 进行中或被杀），工具返回 `host_unavailable`。
   - **只在有事可做时进入安装窗口**（`install.upgrade`）：`muse/installed.json` 的指纹（`install.fingerprint`：home、插件路径、代码、prompt、模板、manifest）与当前一致，没有标记，且 job、health job、模板都在、job prompt 未变（`install.current`）时，不拿锁、不写标记直接返回；等锁的进程拿到锁后再判断一次，所以并发加载只有一个安装。`install.install` 本身无条件执行（`cutover.py apply`）；`cutover.py rollback` 删除这份记录，之后加载 v2 必定重装。
   - **标记的判定只在 `install.migrating`**：带 error 的是失败（静默并告知主会话，下次加载重试；launcher 不碰它，rollback 的标记也属此类）；没有 error 时看 `install.lock`：被持有是安装中；空闲说明进程已死（操作系统释放锁，不看 pid，半截标记也算），返回 `stale`。所有调用方都静默；launcher（`entry.run`）遇到 `stale` 先经 `upgrade` 重装再继续，因为任务全静默时，运行中的 gateway 不会再加载插件，等下一次加载可能等不到。
   步骤：
   1. 写迁移标记 `muse/migrating.json`；
   2. 执行一次 v1 → v2 迁移；
   3. 从模板补齐缺失的内容文件，不覆盖已有文件；
   4. 首次刷新前备份 0.3.x 的 job prompt；
   5. 原地刷新 owned job（含 no_agent 的 `muse-deliver`）和 watch，并删除已结清的 0.4.1 one-shot 投递 job（`notifier.sweep`）；
   6. 创建或刷新 Health cron；恢复暂停原因为 `install.ROLLED_BACK`（取消回滚）的 owned job，用户自己的暂停不动；
   7. 写 `muse/installed.json`，删除标记。
   - 失败时标记保留并写入错误：job 和后台 tick 保持静默，主会话会收到提示。

## 3. 系统架构

### 3.1 分层与依赖方向

```
Hermes 宿主
   │ 入站：插件 API（register(ctx)、ctx.register_tool/hook/skill、hook 参数与 handler kwargs、
   │       launcher 注入的 MUSE_HOME/MUSE_JOB、dashboard 的 fastapi 请求）
   ▼
入站入口（只接线）：__init__.py → runtime.register · cron_entry.py → entry.run · health_entry.py → health.run
                    · dashboard/plugin_api.py（fastapi router）· command.py → command.register（/muse）
   ▼
应用层：surface.py（模型工具，register）· hooks.py（主会话）· entry.py（job 输出）· install.py（安装/升级/迁移/ensure_watch）
        · views.py（Dashboard 只读）· health/（独立只读）
   ▼
kernel/：intake · notifier · brief · commitments · dates · subscriptions · suggestions · loops · goals · assignments · review · sources · packets · ponder · research · runs · records · receipts · journal · preferences · opportunities · Kernel.tick
         ← 实体状态写入只在这里
   ▼
kernel/store/：Store v2 + keys + machines + migrate + bridge（只依赖 stdlib）
共享基础：content_io.py（Files、revision、DomainError）· locks.py（file_lock）· rules.py（RULES.md 解析与匹配，纯函数）· calendar.py / apple_calendar.py（来源归一化纯函数）
   ▼
host/：HostAdapter（sessions · cron · deliver · owners · config · probe）· host/dashboard.py · host/ui.py   ← 出站唯一通道
   │ 出站：Hermes 模块 import、Hermes state.db 只读、cron/deliver/delegation/dashboard API
   ▼
Hermes 宿主
```

依赖规则（违反即为架构错误）：
- **出站只经 `host/`**：
  - 只有 `hermes_muse/host/` 可以 import Hermes 模块（`hermes_*`、`cron.*`、`gateway.*`、`tools.*`、`agent.*`、`hermes_cli.*`）；
  - 只有它可以读 Hermes 的 `state.db`；
  - 只有它可以依赖 Hermes 的路径、命名、session 前缀或 outcome 值。
  - `scripts/check_boundaries.py` 用 AST 检查：host 之外只能 import stdlib、`hermes_muse` 和 `fastapi`（仅 dashboard），而且不能重新出现 0.3.x 模块。
- **入站只在入口文件**：
  - Hermes 插件 API 的对象和参数语义只能出现在入站入口（含 `command.py` 的 `register` 与命令 handler 签名）和 `surface.register`、`Hooks` 的方法签名里；
  - 入口把这些参数翻译成 Muse 调用：调用方由 `HostAdapter.caller()`（`/muse` 命令用 `HostAdapter.command_caller()`）根据宿主 kwargs 分类，**从不读工具或命令参数**；
  - ctx 不往下层传；入口文件不写业务规则；
  - `dashboard/plugin_api.py` 的读路由用 `views`/`health` 只读接口（`selected_profile` 选 profile，含 `GET /notices`、`GET /commitments`、`GET /candidates`、`GET /assignments`、`GET /watches`、`GET /sources`、`GET /interests`、`GET /annual-dates`、`GET /funnel`、`GET /models`（`?profile=X`，带宿主令牌，拒绝 `selected_profile`（400），Muse 未启用 404，`no-store`，200 `{available:true, providers, main}` 或 `{available:false, providers:[], main:null}`，不碰 Store、不建 `state-v2.db`）、`GET /calendar?month=YYYY-MM`（1.0.4，`views.calendar` → `kernel/calendar_view.py`，只读合并订阅、邮件续订、提醒、年日和目标截止日，月份无效 400，无 `state-v2.db` 时为空且不建库）、`GET /subscriptions`（列表加 summary）、`GET /logos.json`（打包的品牌 logo，静态可缓存）；`GET /candidates` 至 `GET /annual-dates` 这六个列表只读、分页、裁剪，不含密钥或写入；`GET /calendar`、`GET /subscriptions` 同样只读、不建库（前者不分页，按月返回））；写路由（`PUT /preferences`、`POST /notices/{id}/feedback`、`POST /commitments/{id}/close`、`POST /commitments/{id}/update`、`POST /commitments/{id}/forget`、`POST /subscriptions`（Dashboard 来源，不需要 quote）、`POST /subscriptions/{id}/update`、`POST /subscriptions/{id}/state`（active、paused、cancelled；对已取消的行置 active 就是取消的 Undo）、`POST /subscriptions/{id}/forget`、`POST /goals/{id}/cancel`、`POST /goals/{id}/done`（D48）、`POST /goals/{id}/reopen`（D47）、`POST /findings/{id}/dismiss`（v1.0.1，与 `POST /ideas/{id}/dismiss` 共用 `_dismiss_action`，调用 `records.feedback`，finding 用 `not_useful`）、`POST /ideas/{id}/dismiss`、`POST /learning/reset`）只做请求校验（`_host.require_token`、`?profile=` 的 `home_for(None)`、拒绝 `selected_profile`、32 KiB 请求体上限、JSON 对象字段），再调用 kernel 函数（`kernel.preferences.update`、`records.feedback`/`forget`/`reset_learning`、`commitments.close`/`update`），`PUT /preferences` 还调用 `surface` 的字段表/校验（`PREFERENCES_UI`、`preferences_fields`、`check_preferences_changes`）；`GET /settings` 调用 `kernel.preferences.snapshot`，顶层 `fence` 是 `fence.catalog()`（内置读命令和用户条目的校验规则，Manage 标签的 “Background job permissions” 卡片用它在本地检查），并在有效偏好时用 `kernel.brief.next_brief` 与 `HostAdapter(home).now()` 计算顶层 `next_brief`（profile 本地 ISO 8601 的下一次简报时间；`briefing` 关闭、偏好无效/不可解析或计算失败时为 `null`，不写 Store 也不初始化 `state-v2.db`）；`PUT /preferences` 的响应顶层同样返回 `next_brief`（同一计算，失败时为 `null`）。Manage 标签（0.9）分 Today/Settings 两个视图并默认 Today：顶部摘要卡（一句话的触达时段、自有每日上限与功能开关数、下次简报、健康状态与 Check in now），Today 列出需要你的事（今天到期的承诺、两天内的开放事项、三天内的询问）、即将发生的事（`GET /preview` 的排队数、休息中的话题）和 Recent notices；Settings 按组排列原有控件（节奏预设只暂存草稿，`interactive` 与 `fence_hq` 只在 `/settings` 列出时显示，后者随 Save permissions 保存），工具与帮助卡 `What can Muse do?` 折叠在 Tools & help 下（无新请求，独立于设置加载状态）；Commitments、Open loops 与 Dates（`GET /annual-dates`）移到 Planner 标签（1.0.7 前名为 Goals，内部 tab id 仍是 `goals`）的子标签，路由与请求体不变，Planner 默认打开 Calendar 子标签、顶部标签不带计数；Settings 的 How much 组带 Subscription currency 下拉（`subscription_currency`，随 Save 保存），以及先 Background provider 下拉（Same as chat 加本 profile 已登录的 provider）、后 Background model 可搜索组合框（WAI-ARIA combobox，列表来自 `GET /models`，可输入任意 id；换 provider 会清掉新列表里没有的模型，无模型时 Save 不可用；`GET /models` 不可用时退回两个文本框）（1.0.30，随 Save 保存）；Recent notices 行显示 `Rated: Useful`/`Rated: Not useful`/`Rated: Stopped` 文本，Daily brief 开启且 `next_brief` 有效时显示 `Next brief: YYYY-MM-DD HH:MM`；Recent notices、Commitments 及 Ideas/Findings 的行与其按钮标签在缺失 `title`/`what` 时显示 `(untitled)` 而非内部 id（只读浏览器行未改）。写响应和错误带 `Cache-Control: no-store`，不直接写文件或 Store，也不初始化 `state-v2.db`；实体与学习路由在 `state-v2.db` 不存在时返回 404。
- **实体状态写入只在 `kernel/`**：
  - `Store.create/transition/attempt/tick`、`common.patch` 只能在 `kernel/` 内调用（含 `kernel/store` 的 migrate 和 bridge）；
  - surface、hooks、entry、install、command 只把参数映射成 kernel 函数调用（`surface_acceptance` S11 会检查）；
  - views、health 只用 `Store(..., readonly=True)` 读；dashboard 的读路由同样只读，写路由只调用 kernel 函数（不直接写 Store），不碰文件。
  - 所有 natural_key 都在 `kernel/store/keys.py` 中派生，goal slug、watch 槽位和淡出询问键由 `goals` 派生。
- `kernel/store/` 只依赖 stdlib。
- `kernel/` 依赖 store、共享基础和 host：
  - 宿主调用经 `Kernel.adapter` 发出；
  - 可以引用 `host.sessions` 的纯函数和常量（`redact`、`excerpt`、`EXCERPT`、`USER_SOURCES`、`MACHINE_SOURCES`、`classify`）；
  - 不 import 应用层和入口。
  - 偏好文件写入只在 `kernel/preferences.py`：`update(home, changes, *, expected_revision, body=None)` 持 `mutations.lock`、做文件 revision CAS（冲突抛 `revision_conflict` 带 `current_revision`）、保留未知 header 键和正文、用 `common.check_preferences` 校验合并结果后 `Files.replace`；`snapshot(home)` 返回 `{revision, values, defaults, parseable, valid[, error?]}`，缺失文件为默认值且 revision 为 `absent`，不可解析或无效的元数据如实报告（不用默认值顶替）。`common.preferences` 仍是投递门控（无效元数据抛错）。
- 共享基础只依赖 stdlib 和 `host/`（`content_io` 通过 `host.interrupted()` 判断宿主中断），不依赖 kernel 和应用层。所有内容文件只能通过 `content_io.Files`（O_NOFOLLOW 逐级打开 + revision CAS）和 `locks.file_lock`（`mutations.lock`）写入。
- 应用层之间允许的依赖只有两类：
  - 依赖 `install` 的 `JOBS`、`owned`、`migrating`、`upgrade`、`ensure_watch`（job 归属和迁移标记的唯一来源）；
  - 依赖 `health` 的只读函数 `load`、`summary`、`injection`。
- `health/` 依赖 `host/` 和只读的 `kernel.store`。它**不调用 kernel 业务、不走 Notifier、不修复数据**，这样内核出 bug 时仍能被发现。
- 模型面只有 `surface.py`：工具 schema、校验、授权和分发都由 `MAIN`/`JOB_ACTIONS` 这一张表生成。

### 3.2 出站接入点（HostAdapter 接口，`host/__init__.py`）

- `sessions`：
  - `conversation_activity(since)`：每个私聊用户会话的 `{session_id, last_at, last_message_id, last_role, last_user_message_id, last_user_at}`，只有 ID 和时间；宿主注入的轮次（含隐藏类）及其回复不算活动（`read(turn=True)` 同样跳过它们的回复），`thread` 和 shared 会话不列入；读失败返回 `None`（区别于“没有”）；
  - `ingress.webhook_event(event, gateway)`（`host/ingress.py`）：把 `pre_gateway_dispatch` 的事件归一化为名字和文本，从 gateway 的 webhook 适配器路由表排除带 `skills` 的路由；不是可接的 webhook 投递就返回 `None`；
  - `user_turns(since, roles, limit)`：按来源白名单、私聊、脱敏、摘录返回会话轮次；
  - `read(ref, offset, length)`：单次 ≤12k，已脱敏；
  - `source_of(session_id)`（原始来源）、`user_source_of(session_id)`（私聊生产者；LOCAL/Photon 规则见 DESIGN 的 Authorization）、`main_sessions(since)`（只供 Health）、`latest_turn(session_id)`（调用方判定本轮是否宿主注入）、`private_chat(platform, chat_id)`（供 `cron.private_route` 判定投递目标是否私聊）、`transcript_tail(session_id|None, since, limit)`（私聊最后至多 5 条、各 500 字、脱敏；读失败返回 `None`）、`job_of`、`cron_sessions`、`tool_results`、`recent_outcomes(since, limit=40)`、`sources`、`bot_chats`、`schema_gaps`。
- `cron`：
  - `ensure(key, …)` 创建或刷新自有 job `muse-<key>`（launcher 为 `scripts/hermes-muse/hermes-muse-<key>.py`）；可选 `toolsets` 设置 Hermes 的 `enabled_toolsets`，`None` 时刷新不带该键，保留用户已有设置；
  - `job(key)` 按 cron key 找自有 job；`pause`、`wake`、`jobs`、`owned_jobs`、`executions`；
  - `remove(job_id)` 删除自有 job 及其 launcher（只用于已结清的 0.4.1 one-shot 投递）；`set_route(job_id, target)` 替换、`set_schedule(job_id, schedule)` 替换自有 job 的调度、`add_route(job_id, target)` 追加自有 job 的投递路由；读失败时都返回 `False`；
  - `outcome` 在读失败时返回 `status: "host_error"`。
- `deliver`（只读，从不发送）：`receipt(job_id, execution_id)` 返回自有 job 某次 run 的 `sending|sent|failed(reason)|unknown`，读失败时为 `unknown(host_error)`；`legacy_receipt(key)` 按 delivery_key 读 0.4.1 one-shot job 的回执；`legacy_jobs()` 列出已结束或已停用的 one-shot 投递 job。
- `owners.status(handle)`：查原生委派的状态，读失败时为 `host_error`。
- `memory.stores()`：用 Hermes 自己的 `load_on_disk_store` 读已启用的内置记忆 store，返回 `{target: {entries, chars, limit}}`；读失败时为 `{status: host_error}`。只读。
- `config.get()`：先读 `plugins.entries.hermes-muse.settings/config`，再回退旧的 `plugins.hermes-muse`；`config.enabled()`：读失败时视为未启用。
- `account.windows(provider, base_url)`：只读查询 provider 账户用量窗口（网络调用，只在 `usage_probe` 开启时用）；不可知时为 `None`。
- `loaded(ok)` 记录本进程是否加载了 Muse；`load_failed()` 判断 launcher 的父进程（运行该 job 的 Hermes 进程）是否放弃了 Muse 的加载。
- `caller(session_id, **kwargs)`、`command_caller(session_id, **kwargs)`（`/muse` 命令的私聊用户判定）、`cwd()`、`now()`、`probe()`，以及 `faults`（最近 50 条宿主故障）；模块级函数 `resolve_home`、`profile_scope`、`interrupted`。
- `host/dashboard.py`：Dashboard 侧的 profile 解析、列表、选择和请求令牌，只读；`model_options(home, budget=10.0)`（后台模型选择器的数据源，v1.0.30）在调用方的 Hermes profile 作用域内（home 与 secrets，由请求带入，不用 Muse 自己的 `profile_scope`）经 `hermes_cli.inventory.build_models_payload(load_picker_context(), for_picker, non_blocking_catalogs, 不探测)` 只读磁盘缓存，每个 home 同时只跑一次构建（daemon 线程，`copy_context`；超时或并发的请求加入正在跑的那次，不另起；超过 60 秒的视为挂起，下一个请求另起新的），限时，只返回 `{providers:[{id,label,current,models,total}], main:{provider,model}}`（模型 id 同 `background_model` 的规则，每个 provider 最多 1000 个；不含 key、`key_env`、base/api URL、用量、邮箱、限额）；不用 `@tolerant`，失败或超时即抛，由路由转成 `available: false`，从不写 config.yaml。
- `host/ui.py`（`UI`，由入站入口接 `ctx`）：gateway 事件循环、`apost_card`、`has_capability`、`active_clients`、`spawn_task` 的可选包装；缺任何能力（旧 Hermes、无 gateway、`plugins.isolation: host`）一律回答“不能”，从不抛异常。
- 8 个 probe：`symbols`、`cron_sessions`、`delivery_semantics`、`delivery_target`、`signal_purity`、`config_location`、`home`、`tool_fence`。每个返回 `{name, status: ok|degraded|missing, detail, fix}`，**按能力和语义判断，不看版本区间**。

### 3.3 数据与状态存放（相对于当前 profile home）

| 路径 | 内容 | 所有者 / 规则 |
|---|---|---|
| `muse/state-v2.db` | Store v2：`entity`、`event`（保留 30 天）、`meta`（`intake_since`、`migration`、每日计数、`live_turn`、`usage`、`usage_probe`、`fence_runs`、`fence_audit`） | 只有 kernel 写；Health、views、Dashboard 只读；禁止手改 |
| `muse/state.db` | 0.3.x 旧库，迁移后置为只读（0400） | 只有 `rollback-bridge` 可以写回 |
| `muse/migrating.json` | 迁移标记；存在时 job 和后台 tick 保持静默，有效性只由 `install.migrating` 判定 | 只有 `install` 和 `cutover rollback` 写 |
| `muse/installed.json` | 最后一次完成的安装的指纹 | `install` 写；`cutover rollback` 删 |
| `muse/backup/cron-prompts-0.3.json` | 首次刷新前的 0.3.x job prompt，供回滚恢复 | `install.backup_prompts`，只写一次 |
| `muse/install.json` | 0.3.x 写的安装记录；v2 只在迁移 watch 时读取 | 只读 |
| `meta.goal_done_offers`（`state-v2.db` 内） | 每个目标最近一次“标记完成？”提问 `{slug: {at, activity}}`，只有 ID 和时间 | `kernel/companion.py`（goal_done_offer） |
| `meta.setup`、`meta.attach_set`（`state-v2.db` 内） | 首次设置的状态 `{state, at, session, revision}`；Muse 是否设过 `muse-deliver` 的 `attach_to_session` | `kernel/companion.py`（setup_line）、`kernel/notifier.py`（sync_attach） |
| `meta.background_model`（`state-v2.db` 内） | 后台模型的记录 `{model, provider, set:{job id:[model, provider]}, hand:[job id], cleared:[job id], failed:[cron key], since, jobs}`：Muse 设过哪些 job、哪些被用户手设而跳过、哪些宿主未接受 | `kernel/bgmodel.py`；Health 只读 |
| `muse/health.json` | 健康报告，原子替换写入 | 只有 Health 写 |
| `meta.ui_worker`（`state-v2.db` 内） | 原生卡片 worker 的心跳 `{at, owner}`；只在能投递时存在 | `kernel/native.py` |
| `muse/loaded/<pid>` | 每个加载插件的进程一行：`ok` 或 `abandoned` | 只有 `HostAdapter.loaded` 写（同时清掉已退出进程的记录） |
| `muse/workspace/goals/<slug>/GOAL.md`（以及 `files/`） | Goal 事实源：首行 `<!-- hermes-muse {json} -->` 元数据，后接正文 | 只能经 `goals.write()`（file CAS + `mutations.lock`） |
| `muse/memory/`、`muse/dreams/`、`muse/memory/people|groups/`、`muse/workspace/your_files/feed/*.md` | 内容文件，格式与 0.3.x 相同 | 只能经 `Files.replace(rel, raw, expected_revision)` |
| `muse/dreams/alignment/derived/{relationships,alignment,goals,skills,domains}.md` | 维护摘要（派生，可删；从不覆盖 `ALIGNMENT_SYNTHESIS.md`） | 只有 `kernel/maintenance` |
| `muse/artifacts/<hex>.md` | 随通知附上的准备件（内容类型 `artifact`） | 只有 `kernel/artifacts` 写（`mutations.lock` + revision CAS）；用户可读、可 forget |
| `hermes_muse/data/logos.json`（仓库内，不在 profile 里） | 打包的品牌 logo（Simple Icons 16.41.0，CC0）、别名表和添加表单的 quick picks；运行时不抓取任何外部资源，只读 | `hermes_muse/logos.py`（stdlib 的匹配器），`GET /logos.json` 原样提供 |
| `muse/AGENTS.md`、`TOOLS.md`、`PROACTIVE_PREFERENCES.md` | 工作经验、来源可用性、偏好（首行元数据，后接正文；`PROACTIVE_PREFERENCES.md` 模板默认 `briefing: false`，旧文件缺该键时按关闭处理（旧键 `brief` 等按 DESIGN.md §M47 读作别名）） | 用户，或 content_write/preferences；`PROACTIVE_PREFERENCES.md` 的写入只经 `kernel/preferences.update`（主会话 `preferences` 与 Dashboard `PUT /preferences`，`mutations.lock` + revision CAS，保留未知键和正文），`GET /settings` 只读 `kernel/preferences.snapshot`；安装时不覆盖 |
| `muse/RULES.md` | 规则与执行者命令模板：首行 JSON（`executors`、`rules`），正文是说明；由 `rules.load` 解析，解析失败时不派活、Health 报 high | 用户，或主对话的 content_write（写入前校验）；安装时不覆盖 |
| `muse/DECISIONS.md` | 决定账本：日期、原话、范围、拒绝过的事。主对话要问或要派活前 `read(kind=decisions)`，不做注入 | 主对话的 content_write；cron 可读 |
| `muse/mutations.lock`、`muse/host.lock`、`muse/install.lock` | 文件写锁；cron 创建锁；安装锁 | — |
| `scripts/hermes-muse/hermes-muse-*.py` | 自有 launcher，带生成头 `# Generated by hermes-muse` | `host.cron.write_script` 只覆盖自己生成的文件 |
| Hermes 的 `state.db`、`cron/jobs.json`、`cron/executions.db`、`memories/`、`SOUL.md` | 宿主所有 | Muse 只读，或只经原生 API 访问；**永不手改** |

## 4. 统一架构词汇表

代码、文档、提示词和测试**必须**使用左列术语，不得同义异名。旧术语只允许出现在迁移代码和第 7 节。
枚举的取值（disposition、verdict、priority、assessment 等）以 `SCHEMAS`/`MAIN` 和生成的 `interface.md` 为准，本表不重复列出。

| 术语 | 定义 | 代码位置 |
|---|---|---|
| profile home | 当前 Hermes profile 的绝对目录。每次调用都显式传入，不依赖进程默认值 | `host.resolve_home`、`Kernel.home` |
| HostAdapter / probe / host fault / host_error | 出站唯一适配层 / 对宿主能力和语义的自检 / 一次被容错吞掉的宿主调用失败 / 读失败时返回的状态值，区别于“宿主说没有” | `host/`、`PROBES`、`@tolerant`、`HOST_ERROR` |
| 入站入口 | 接收宿主插件 API 调用的文件 | 第 3.1 节 |
| caller kind | 调用方分类：`user|cron|child|automation|group|other`，只有 `user` 构成授权；`automation` 是宿主注入用户会话的后台轮次 | `host.sessions.caller`、`HostAdapter.caller` |
| Kernel / tick | 确定性内核门面 / 幂等、按依赖顺序执行所有到期处理 | `Kernel`、`Kernel.tick`、`Store.tick` |
| Store v2 / entity / kind / event | 存储 / 一条状态记录 / 记录的类型（第 2.1 节的 29 种）/ 一次状态迁移的日志 | `kernel/store/`、`MACHINES` |
| natural_key | 由代码派生的业务身份键。默认在同一 kind 内永久唯一 | `kernel/store/keys.py` |
| 计时状态 / 不计时状态 | 在 `Machine.ttl` 中、必须有 deadline 的状态 / 不在 ttl 中、没有 deadline、可能仍有出边的状态 | `Machine.ttl`。注意 `Machine.terminal()` 判断的是“不计时”，不能据此推断“没有出边” |
| 终态 | 没有出边的状态，例如 `notice.sent`、`tombstone.forgotten` | `Machine.edges` |
| deadline / exit | entity 计时状态的截止时间 / 到期后 `Store.tick` 的去向；exit 为空时由所属模块处理 | `entity.deadline`、`Machine.ttl` |
| CAS / version | 带 `state+version` 条件的迁移 | `Store.transition`、`common.patch` |
| Signal / watermark / excerpt / pointer | 一条私聊用户消息 / Intake 读到的时间点 / 脱敏后的头尾摘录 / 原文位置 | kind `signal`、`meta.intake_since`、`host.sessions.excerpt` |
| user surface / machine source | 构成授权的会话来源 / 不构成授权的会话来源 | `USER_SOURCES` / `MACHINE_SOURCES` |
| owned job / launcher | Muse 创建的所有 `muse-*` cron（`install.JOBS` 的 11 个 cron key（含 no_agent 的 deliver）、health、watch、暂停的 monthly，以及待清理的 0.4.1 one-shot 投递）/ 它们的 `scripts/hermes-muse/hermes-muse-*.py` 脚本 | `host/cron.py` `owned()`、`Cron.job`、`install.owned` |
| cron key / job | owned job 的脚本键（沿用 0.3.x 名，如 `memory-upkeep`）/ 它运行的逻辑 job（如 `intake`） | `install.JOBS` |
| packet job | 签发 Packet 的 job：intake、patrol、nightly、feed、ponder、research、recheck、edition、checkin | `packets.JOBS` |
| job prompt | 一个 job 的行为说明，唯一位置是 `prompts/jobs/<job>.md` | `install.jobs` |
| drain job / batch / relay | 同一周期内分批排空队列的 packet job（intake、nightly、feed、research）/ 其中一个 packet / run 结束后过期未交批次并唤醒 job 接着跑，连续 3 批无进展才停 | `packets.JOBS[...]["drain"]`、`packets.plan`、`runs.relay` |
| memory upkeep | intake 在原生记忆接近满额时合并或缩短条目；Muse 只测量、守卫、记录 | `kernel/upkeep.py`、`host.memory.stores`、`hooks.pre_tool/post_tool` |
| Packet / item / ref / budget / lease | 一个 packet job 每个时刻唯一 issued 的有界工作包 / 其中的一条工作 / 条目的引用（只在本 packet 内有效）/ 上限 / 租约 | kind `packet`、`kernel/packets.py` |
| result schema | 每种 item 的 submit 结果形状（共 12 种） | `packets.SCHEMAS` |
| observe / observation | patrol 上报一次来源检查 / 由此得到的条目 `o<n>` | `packets.observe` |
| upstream_id | 来源给出的原始 ID（message-id、事件 ID+revision、URL） | `keys.upstream` |
| notice key | Notice 的 natural_key：`src:`（强键）、`weak:`（弱键）、`goal:<id>:fade:…`（淡出询问）、`goal:<id>:done:…`（建议完成）、`goal:<id>:maint-complete:…`/`goal:<id>:deadline:…`（夜间维护的目标询问）、`goal:<id>:a:<n>:…`（分派）、`health:…`（health 接手）、`commitment:<id>:<due_at>`（承诺提醒）、`annual_date:<id>:<occurrence_year>:<lead>`（年日提醒）、`brief:<local_day>`（每日简报，即 Briefing 的 morning 槽）、`briefing:<local_day>:<midday|evening>`（其余槽）、`briefing:now:<epoch>`（Brief me now）、`suggestion:<id>`（软承诺/项目确认）、`research:<slug>:<int(due_at)>`（项目研究简报）、`win:<ref>:<ISO 周>`（小胜利，`keys.win_notice_key`）、`learned:<YYYY-MM>`（每月“What I've learned”，`keys.learned_notice_key`）、`subscription:<id>:<YYYY-MM-DD>:<lead>`（订阅续订提醒）、`subscription:<id>:<YYYY-MM-DD>:<lead>`（订阅续订提醒） | `keys.notice_key` 派生前两种；`goals.fade` 派生淡出询问；维护的 `goals` 区经 `keys.goal_maintenance_notice_key` 派生目标询问（写入方 `kernel/maintenance.ask`、`goals.unflag`；opportunity 提案的写入方是 `opportunities.propose`）；`commitments.due` 派生承诺提醒；`dates.due` 派生年日提醒；`brief.due` 派生每日简报；`suggestions.due` 派生建议确认；`kernel/research.py` 经 `keys.research_notice_key` 派生项目研究简报；`subscriptions.tick` 经 `keys.subscription_notice_key` 派生订阅提醒 |
| belief / learned note | Muse 从自己已有的行读出的一件“学到的事”（学到的提醒小时、接受的例行提醒、被评分或忽略压低的类别/话题、降为 light 的包种类、猜测的主张、回复长度匹配），每件配一个撤销写入方 / 每月一条私密笔记，每条一个 Not quite 按钮，最后 All right | `kernel/learned.py`、topic `muse-learned`、类别 `learned` |
| title key | Interest/Idea 的 natural_key（规范化标题的摘要） | `keys.title_key` |
| notified event / about / alias | 7 天内已告诉或将告诉用户的 Notice（patrol 的 `context.notified`）/ 条目指向某事件的 ref / 记在事件 payload `keys` 里的其他来源 notice key | `notifier.recent/known/alias`、`packets.SCHEMAS["patrol"].about` |
| model gate | Muse 交给模型的两条通道（工具结果、Script Output）上唯一的脱敏入口；所有读都按 12k 分页（`next_offset`） | `host.sessions.clean`、`surface.page` |
| plugin load | 一个 Hermes 进程是否注册了 Muse；Hermes 超时放弃的加载为 `abandoned` | `HostAdapter.loaded/load_failed`、health item `plugin_load` |
| Source / source_id / limitation_code | 外部来源状态 / `<kind>:<account>` / 只能部分读取时给出的稳定代码 | kind `source`、`kernel/sources.py` |
| Notice / verdict / priority / topic / gate | 一条主动通知 / patrol 的判断 / 优先级 / 话题（用于 blocked_topics）/ 静默时段、每日预算和 `urgent_per_day`，算出 `next_eligible`（`topic_prefs` 让 `muse-brief` 免除 `ordinary_per_day`） | `kernel/notifier.py` |
| notice category / learned quieting | Notice 的评分类别（代码 topic：health/fade/brief/dates/commitment/commitment_suggestion/research；模型类别：assignment/goal/feed/patrol，按 payload id 优先）/ 按 30 天评分对模型类别做确定性降级（cap）或静默（quiet），`reset_learning` 清空 | `notifier.category/learned/schedule/claim`、`meta.notice_feedback` |
| delivery_key / delivery receipt | Notice 每一代的投递键 / 打印它的那次 muse-deliver run（`execution_id`）在宿主侧的投递结果 | `notifier.delivery_key`、`Deliver.receipt` |
| Goal / mirror / next_check | 用户接受的工作（GOAL.md）/ 它在 Store 中的索引镜像 / 下次检查时间，即 goal entity 的 deadline | `kernel/goals.py` |
| Goal 的 `deadline` 字段 | GOAL.md 和镜像 payload 里的**用户截止日**，与 entity.deadline 无关 | `goals.USER_FIELDS` |
| goal 的 `research` 轨道 | GOAL.md 头部的项目研究轨道元数据（仅 `user` 可设）：`weekday` 0–6（周一=0）或 `every_days` 1–30 二选一、`hour` 0–23（默认 9）、`next_at`/`last_at`/`last_due`/`runs`/`tried_at`；`run_now` 把 `next_at` 设为 now 而不改节奏；`null` 停止轨道且目标保留；存在时免除淡出；无 Store 迁移，镜像 payload 不变 | `kernel/research.py`、`goals.update` |
| project research brief / attachment | 每条轨道每次运行写到 `workspace/goals/<slug>/files/research-<YYYY-MM-DD>.md` 的引用简报（summary、1–20 个来源 URL、下一步）；Notice payload 的 `attachment` 记其相对路径，显式平台投递路线按 `notifier.media_route` 发 `MEDIA:` 附件，其余路线追加 `File: <相对路径>`；topic `muse-research`、notice key `research:<slug>:<int(due_at)>` | `kernel/research.py`、`notifier.attachment/media_route` |
| dormancy / fade / episode / attempt / fade_at / fade_blocked | 无活动 / 淡出取消 / 一次休眠期 / 第几次询问 / 计划取消的时间 / 三次询问都失败 | `goals.fade` |
| Assignment / executor / handle | 交给执行者的一件工作的账本记录 / 做这件事的外部代理或 Hermes 原生委派（`native`）/ 启动它时得到的句柄。Muse 只记账，从不启动 | kind `assignment`、`kernel/assignments.py` |
| rule / thread / brief | 用户在 `RULES.md` 写的匹配规则 / 规则作者的正则从 URL 或上游 ID 取出的事件线键 / 给执行者的简报：规则的 ask + authority + 链接，不含事件正文 | `rules.py`、goal payload `thread_key` |
| notice kind | `tell`（告知）/ `ask`（要用户拍板） | notice payload `kind` |
| activity | 用户或执行者的实质进展；Muse 自己的写入不算 | `goals.activity`、GOAL.md `activity_at` |
| Watch / watch slot | 为开放 Goal 定时检查的 owned job / 它的序号 `n` 和 cron key | kind `watch`、`goals.watch_slot`、`install.ensure_watch` |
| Interest / Idea / FeedItem | 短期兴趣 / 稍后再说的想法 / 一篇 Feed 文章（Store 记录 + md 正文） | kind `interest`/`idea`/`feed`、`kernel/records.py` |
| Commitment / reminder | 用户在私聊消息里明确说出的承诺或“提醒我”；intake 从 `saved` 消息捕获，或主会话 `commitment_create` 在本轮建立，代码负责到期提醒与遗忘 | kind `commitment`、`kernel/commitments.py` |
| series / occurrence | 带 `repeat` 的承诺：一行即一个系列 / 系列里按时间排定的一次（payload `occurrence`，各有自己的 notice key）；`done` 推进到下一次，`dropped` 结束系列 | `commitments.next_due/advance/rollover` |
| reminder offer | 主会话轮内对一条听起来要记住某事的用户消息（或带图片的消息，1.0.10；1.0.11 起看图后提议最有用的一件事：提醒、订阅、目标、兴趣/想法或笔记）问一次“Want a reminder?”；每条消息只问一次，记在 `meta.reminder_offers` | `companion.reminder_offer`、`[Muse reminder offer]` |
| prepared reminder | 带 `prepare` 的承诺提醒：到点前 20 分钟由 `daily-checkin` 用用户的只读工具准备，答复成为提醒正文；不成时到点照发普通提醒（`prep.why`） | payload `prep`、`commitments.fire/prepared/fallback`、Health `reminder_prep` |
| interactive / prepared notice / setup line | 偏好 `interactive`（默认 true）：到点前由 `daily-checkin` 用一次只读检查补全代码提醒、开放事项和年日通知的文本（失败即原文），并在平台路线上让 Hermes 镜像投递；`[Muse setup]` 行是新 profile 首次对话里的一次性设置提问 | `kernel/checkins.py`（`prep_tick`/`prepared`）、`kernel/notifier.py`（`claim` 持有、`sync_attach`）、`kernel/companion.py`（`setup_line`）、`hooks.setup_hint` |
| open loop | 挂着没了结的事（别人欠的回复、要回头处理的、事件前的准备、让 Muse 跟进的）；只从用户自己的私聊话语捕获，代码提醒一次后被动等待 | kind `open_loop`、`kernel/loops.py` |
| Annual date / lead | 用户在私聊消息里说出的生日、纪念日、续期或截止日（只记月和日）；intake 从 `saved` 消息捕获，代码在提前天数当天提醒，由反馈或遗忘移除 | kind `annual_date`、`kernel/dates.py` |
| Subscription / renewal | 用户自己说出或导入的定期付费（一条规则：金额、币种、周期、起点）/ 由规则算出的某一次扣款日，从不存储；提醒在精确提前天数当天，topic `muse-subscriptions` | kind `subscription`、`kernel/subscriptions.py` |
| Claim / user_stated / source_type | 关于用户或其周围的事实或偏好，按 `(subject, predicate)` 只有一个当前值；`user_stated` 来自用户原话（需引文），`source_read`/`model_inferred` 由 nightly 维护添加，级别低、会过期 | kind `claim`、`kernel/claims.py` |
| Suggestion | 代码从私聊 `saved` 消息捕获的待确认建议（`kind` 为 commitment 或 project）：代码只存 pending、起草一条门控通知并在实时回合询问一次，用户接受后才建承诺或目标，7 天过期 | kind `suggestion`、`kernel/suggestions.py` |
| Briefing / daily brief / preferences | 默认关闭的 Briefing：每个槽一条代码类别通知（morning 即每日简报，topic `muse-brief`，免除 ordinary 预算；实时部分由 check-in 作业补充） / `PROACTIVE_PREFERENCES.md` 的 CAS 修订与合并值快照 | `kernel/brief.py`、`kernel/preferences.py`、`surface.PREFERENCES_UI` |
| people ranking / maintenance | 代码对用户写的人物/群组页做的注意力排序（不落盘） / nightly 里输入变过的维护区，只写派生摘要 | `kernel/people.py`、`kernel/maintenance.py` |
| records | 主会话的记录与删除：interest/idea、commitment、annual_date、suggestion、feedback、forget、Feed 记录与文件 | `kernel/records.py` |
| review candidate / Finding | 由代码按规则挑选的复盘轮次 / 复盘中确认的 agent 失误 | `kernel/review.py`、kind `finding` |
| candidate journal | patrol 条目的判断日志：被省略的重复项与成功处理的 `observed`/`notice` 各一条，30 天后清空文本字段；不存正文 | kind `candidate`、`kernel/journal.py` |
| Workflow opportunity | 代码从 30 天 Store 历史挖掘、nightly 模型判断是否记录的工作流改进建议；永久键 `opp:<…>`，只是建议，不自动应用 | kind `opportunity`、`kernel/opportunities.py` |
| memory_receipt | 失败或待批准的原生记忆写入提示 | kind `memory_receipt`、`kernel/receipts.py` |
| Run / outcome | 一次被唤醒的 job 执行 / 由代码计算的执行结果 | kind `run`、`kernel/runs.py` |
| detector / fire | 代码对 Store 行的白名单条件（或推送事件的落点）/ 一次待 patrol 处理的触发 | kind `detector`、`kernel/detectors.py` |
| tombstone / forget | 遗忘标记 / 用户要求删除（遗忘 signal 也清理派生的 commitment、annual_date 与 suggestion） | kind `tombstone`、`records.forget` |
| migration marker / stale | 安装或回滚期间让所有 job 静默的标记文件 / 安装进程已死、没有 error 的标记 | `install.migrating`、`muse/migrating.json` |
| install fingerprint | 决定加载时要不要安装的内容摘要 | `install.fingerprint`、`muse/installed.json` |
| Health / invariant / health item | 独立健康服务 / 不变量 / 一条检查结果（`health.json` 的 `invariants[]`；模型面 `read(kind=status).health.items[]`） | `hermes_muse/health/` |
| action table | 生成工具 schema 的唯一表 | `surface.MAIN`（muse_manage）、`surface.JOB_ACTIONS`（muse_job） |
| content kind / revision | 内容文件的类别 / 文件内容的 sha256（新文件用 `absent`） | `surface.CONTENT`、`content_io.revision` |
| `[SILENT]` / `wakeAgent: false` | 模型无需告知用户时的唯一回答 / launcher 不唤醒模型时的输出 | `prompts/jobs/*.md`、`entry.silent` |

**同名冲突的规定**：
- “receipt”单独出现时，只指 **delivery receipt**；记忆写入回执一律写作 **memory_receipt**。
- “finding”单独出现时，只指复盘 **Finding**；Health 的输出一律叫 **health item**。
- “deadline”单独出现时，只指 entity.deadline；用户截止日写作“Goal 的 `deadline` 字段”。
- “job”单独出现时，指逻辑 job（intake…weekly、watch）；cron 侧的名字写作 cron key，签发 packet 的 job（intake、patrol、nightly、feed、ponder、research、recheck、edition）写作 packet job。`packets.JOBS` 和 `install.JOBS` 是两张不同的表。
- “topic”只指 Notice 的话题（`topic`、`blocked_topics`）；Interest/Idea 的键叫 title key。
- “source_key”这个名称不再使用：Notice 的键叫 notice key；`calendar.py` 里的 `source_key` 是日历来源标识，与 Notice 无关。
- “brief”单独出现时指规则的执行者简报（`rule / thread / brief`）；每日简报现为 Briefing 的 morning 槽，写作 **daily brief** 或 **Briefing**（偏好 `briefing`、`kernel/brief.py`、notice key `brief:<local_day>`；旧偏好键 `brief` 是别名）。

**禁用的旧术语**（v1）：cursor/游标（改用 watermark）、review_window、context section、operation audit/snapshot/token、run_complete、review_complete、request_id、mutation ledger、wake gate、notification candidate（改用 drafted Notice）、research_start。`event_key`、`issue_key` 只作为迁移来的 payload 或展示标签存在，**不参与去重**。

## 5. 工程规范与约束

### 5.1 命名与目录
- Python 3.11+，只用 stdlib；只有 Dashboard router 可以用 `fastapi`。模块名用小写名词，与第 4 节的术语一致（`notifier`、`intake`、`records`）。新业务模块放进 `kernel/`，新宿主调用放进 `host/`，新共享工具放进共享基础层（见第 3.1 节）。
- 自有 job 名为 `muse-<key>`，key 满足 `[a-z0-9][a-z0-9_-]{0,63}`；launcher 为 `scripts/hermes-muse/hermes-muse-<key>.py`；投递 job 为固定的 `muse-deliver`（cron key `deliver`）；0.4.1 的 one-shot `muse-deliver-<delivery_key>` 只读、结清后删除。
- `source_id` 是 `<kind>:<account>`（`keys.SOURCE_ID`：字符 `[a-z0-9_.:@-]`，最长 64，kind 不能是 `source`），形如 `mail:work`。
- 时间一律以 epoch 秒（float）存储。面向模型的输入输出用 ISO 8601，没有时区时按 profile 时区解释。
- 测试命名：
  - `tests/*_acceptance.py`：按工作包写的验收脚本，输出 `PASS/FAIL/SKIP`，最后一行是 `RESULT`；
  - `tests/native_*.py`：需要真实 Hermes；
  - 仓库里没有 stdlib 单测套件，新测试写进对应工作包的验收脚本。

### 5.2 错误处理
- **宿主调用逐条容错**：用 `@tolerant(default)` 包装，记一条 fault 供 Health 统计，不向 kernel 抛异常。
- **容错默认值必须让调用方能区分“调用失败”和“宿主说没有”**。如果调用结果会导致写入、重发或进入终态，失败时不得返回空答案，只能二选一：
  - 抛出异常，例如 `Cron.by_script`：返回空答案会造成重复建 job 或重发；
  - 返回带 `host_error` 的结果，例如 `Cron.outcome`、`Owners.status`、`Deliver.receipt`。调用方收到后，把实体留到下一次 tick 再处理（例如 `runs.check` 遇到 host_error 时跳过该 run，不判为 `abandoned`）。
- probe 永不抛异常。probe 期间出现宿主 fault 时，把 `ok` 降为 `degraded`。缺失的能力只降级对应功能，并写一条 high 级 health item。
- `Kernel.tick()` 的每一步互相独立：某一步失败时记入 `errors`，其余步骤继续执行。后台 tick 的异常只记日志，不出现在用户的轮次里。
- `submit` 逐条处理：单条结果的错误写进该条的返回值，不影响其他条目；未处理的条目留在原队列。
- 模型面的错误统一返回 `{ok:false, code, error[, field]}`。code 只能取以下值：`invalid_argument`、`permission_denied`、`not_found`、`revision_conflict`、`host_unavailable`、`outcome_unknown`。错误信息必须点名字段和合法值，不做猜测或强制转换。
- **弱模型能从拒绝中恢复（1.0.31）**：Hermes 在调用 Muse 之前就用工具 schema 做本地校验（`tools/deferral.py`），所以每个动作的 `data` schema 放在顶层 `allOf` 的 `if action const / then data` 里：Hermes 的校验器因此报 `arguments.data.kind (enum): 'review' is not one of [...]`、`arguments.data.research (type): …` 或 `'title' is a required property`，而不是 `anyOf` 的“not valid under any of the given schemas”。Hermes 发给提供方（和 `tool_describe`）前会去掉顶层 `allOf`（`tools/schema_sanitizer.py` `_strip_top_level_combinators`），所以 `data` 本身是各动作字段名的并集（`surface.union_data`）：字段在所有用到它的动作里 schema 相同就保留完整 schema（嵌套形状仍可见），不同（`kind`、`id`、`value`…）就只有说明（写明哪些动作用它）、没有类型，并集自己从不报错；工具描述逐动作列出必填和可选字段。`surface.check` 的枚举错误写 `data.kind "review" is not valid; use one of: …`，有近似项时加 `(did you mean goal?)`（`difflib`），`invalid_argument` 以 `Fix that field and retry once, or answer the user without Muse.` 结尾（无 `field` 时是 `Fix the problem above and retry once, …`）；形状仍是 `{ok:false, code, error, field}`。
- 守卫错误要教怎么改（1.0.15）：引文被拒说明“复制用户原话的连续片段，不要引用或转发文本，越短越好”（intake 的 claim/open_loop 被拒时在原因码旁给一行 `claim_fix`/`loop_fix`）；提醒缺 `due` 说明无日期时改用不带 reminder 的 add、suggest 或 open_loop；时间格式错误给示例 `2026-12-27T09:00`（profile 时间）；建目标缺授权点名 `signal_ref`（packet 里 `kind: signal` 条目的 `ref`）；终检改写超长给出两个长度；`own_turn` 说明“复制，不要转述”。
- 偏好元数据无效时阻塞投递（`preferences()` 抛错），不猜默认值；`kernel.preferences.snapshot` 如实报告 `parseable`/`valid`/`error`，`update` 拒绝无效的合并结果并保留未知键和正文。`PUT /preferences` 的错误 detail 形如 `{code, message, field?, current_revision?}`：400 参数/字段错误、401 无令牌、404 profile 不可用、409 `revision_conflict`/`invalid_metadata`、413 请求体超限、503 迁移中。
- 安装失败时保留迁移标记并写入错误，不回滚到半装状态。

### 5.3 幂等、并发、TTL、跨模块契约
- Store 的每次写入都是 `BEGIN IMMEDIATE` 事务（`busy_timeout` 15s、WAL），状态迁移用 CAS（`WHERE id AND state AND version`）。例外：用户轮次内的记账用 `atomic(wait=秒)`（短等待、`synchronous=NORMAL`，放弃即可）。已是当前 schema 的库打开时不写。
- **读改写必须在同一个 `store.atomic()` 里完成**。最简单的写法是 `common.patch`；`goals.mirror`、`notifier.supersede`、`Store.tick` 是在 atomic 内先 get 再 transition 的正确示例。
- `meta.notice_feedback` 的追加（30 天清理、每类 100 条上限）、Notice 的 `feedback` 标记与 `stop` 撤回在同一个 `store.atomic()` 内完成。
- **tick 节流**：每次 cron run 都会 tick，且常常同时启动。上一次完整 tick 在 60 秒内（`0 < now − meta.last_full_tick < 60`）时，读历史的重步骤（`packet_clips`、`journal`、`artifacts`、`retention`、`funnel`）跳过，其余步骤（回执、TTL、提醒、detector、淡出）照常；完整 tick 在末尾写 `meta.last_full_tick`，但只有没有重步骤失败时才写（失败的下次 tick 立刻重试）。同一时刻的两次 tick 都是完整的。投递的 `claim` 不经过节流。packet 的文字由 `packets.clip(job, payload)` 裁掉（submit 时；以及 `packet_clips` 步骤对最近 1 天内过期或已提交、尚未裁剪的 packet，不信任 `last_full_tick` 的范围，所以失败的步骤或别的进程不会让文字永久留下），在 submit 或过期后约一分钟内清除；`Kernel.tick` 在一条读连接上读（`Store.reading()`，每次读仍取新快照）。读历史必须有界：`candidates.history` 只看最近 217 天（`touched`；一个 90 天的 topic 暂停最多依赖 10 条相隔 ≤14 天的被忽略通知），`notifier.events` 只读 7 天窗口加其 supersede 链，`Store.query` 的 `contains` 是 SQL 里的文本预过滤（调用方仍检查字段）。
- `tick()` 幂等、可重入，多个进程同时进入也是安全的。新增定时行为只能有两种形式：`Kernel.tick` 里的一个 step，或某个计时状态的 exit。不要另起调度器或线程；唯一的例外是 hooks 里的后台 tick 线程（同一时间只跑一个）和静默唤醒定时器。
- **新增的计时状态必须有 deadline**（验收 A3；Health 的 `deadlines` 检查会拦）。到期后的处理只能二选一：
  - 写 exit，由 `Store.tick` 迁移（Health 的 `tick_stalled` 检查会拦）；
  - exit 为空，由所属模块在 tick 的某一步或某个 packet 中处理，同时补一条 Health 检查。现有的 `goal`、`run` 就是这种情况。
- packet：同一 job 同一时刻只有一个 `issued`，并发调用拿到同一个 packet；drain job 同一周期内可有多批 submitted；ref 只在本 packet 内有效；submit 按条目幂等，可边做边交。
- 投递：muse-deliver run 先在一个事务内认领 `sending` 并写入 `delivery_key` 和本次 `execution_id`，再把消息打印为 stdout；回执只按该 execution 读取，已认领的 Notice 不会再被认领或重发。**结果未知的外部写入不得盲目重发**。
- 文件：GOAL.md 和内容文件必须持有 `mutations.lock`，并通过 `expected_revision` CAS 写入。冲突时返回 `revision_conflict`，调用方需重读并合并。
- 安装：同一 profile 同时只有一个 install（`install.lock`）；迁移标记存在期间，launcher 和后台 tick 都不推进状态（launcher 重装 `stale` 标记除外）。
- **payload 字段以写入方为准**：读取别的模块写的 payload 字段时，字段名以写入方的代码为准；测试必须用写入方的函数产生数据，不得手写 payload。
- 共享文件和后台任务之间的竞争属于正确性问题，不能当作“偶发”问题处理。

### 5.4 代码与模型的分工（可检验规则）
1. **模型的输出只能是三类**：
   - 引用：本 packet 内的 ref，或 Muse 返回过的 ID；
   - 枚举值：`SCHEMAS`/`MAIN` 中定义的取值；
   - 自由文本：措辞、理由、事实。
2. **新的值由代码派生**：凡是会成为新 ID、键、时间、计数或状态名的值，都由代码派生。主会话可以转述用户明确说出的值（例如状态、Goal 的 `deadline` 字段、`next_check_at`），但模型不得自己生成这些值。
3. **模型给的 priority、verdict 和 topic 不能绕过代码门控**：
   - 静默时段、每日预算、`urgent_per_day`、blocked_topics、每个 packet 的发送上限和去重，都由代码执行；
   - urgent 只能越过静默时段，并且受 `urgent_per_day` 上限约束；
   - 淡出询问只能由代码撤回。
4. **必须由代码完成的事**：
   - 调度与门控（packet 为空就保持静默）；
   - 信号的捕获与分类；调用方分类；水位；
   - packet 的组装与预算；
   - 规则匹配、事件线取键；
   - 去重与幂等；状态迁移与 TTL；
   - 投递与对账；next_check；淡出询问与取消；
   - 复盘候选的挑选；run 结果；
   - 健康检查与告警；脱敏与截断。
5. **允许交给模型的事**：
   - 信号中的事实与决定，以及它属于哪个目标；
   - 来源条目是否值得打扰用户，以及措辞；
   - 通知的 verdict；按规则启动、查询、续接执行者（用用户的工具和模板），并汇报结论；
   - 复盘结论；
   - 目标进展解读与完成建议；
   - 反思、人物页、Ideas 和 Feed 写作。
6. **prompt 只写行为**，每个 job 不超过 15 行，不写字段表。字段只存在于 action table 和 `packets.SCHEMAS` 中，`skills/companion/references/interface.md` 由代码生成。

### 5.5 日志与可观测
- 用 `logging.getLogger(__name__)`；宿主故障记 `warning`；不要用 `print` 输出调试信息。**launcher 的 stdout 就是 Script Output 或投递内容**：`cron_entry.py` 只能打印一行 JSON，唯一例外是 deliver run 打印消息纯文本（非空即投递）；`health_entry.py` 输出诊断或不唤醒的 JSON。
- 每次状态迁移的 `reason` 用短代码，例如 `ttl`、`receipt:sent:`、`intake:saved`、`update:user`，供 event 日志和 Health 追溯。
- 可观测性只来自 `event` 表、`health.json` 和 `HostAdapter.faults`。发现新的失败模式时补一条 invariant，不要加遥测。

### 5.6 隐私与安全红线
- patrol 的 `observe` 在存入 packet 时就对 title/url/upstream_id 脱敏（去重哈希和通知键基于存下的值），packet 关闭 30 天后 tick 步骤 `journal` 清空这些字段；用户轮次里的 `receipts.due` 只等 `HOOK_WAIT`；`receipts.record`（post_tool_call）等 2 秒，仍忙时 hook 在进程内留住回执（最多 50 条），下次 hook 调用再写。
- 所有交给模型的文本（摘录、`read`、复盘候选、会话摘要、列表标题）都必须先经过 `host.sessions.redact()`；迁移来的 v1 文本在交出前也要再脱敏一次。工具结果（`Surface.handle`）和 Script Output（`entry.run`）在出口统一经过 `host.sessions.clean`，新增的读路径不必也不应各自再脱敏。带标签的凭据（`token:`、`password=` 等）只在值像凭据时（6 个以上字符且含数字）才脱敏，避免改坏正文和代码。
- 长度限制：单次 `read` 不超过 12k（文件、实体正文和列表都按 `READ_MAX` 分页，给 `next_offset`）；同一条目在同一 packet 内累计不超过 24k；超过 8k 的文本只给头尾摘录；每日简报正文已脱敏且 ≤2000 字（`notifier.TEXT_MAX`）。
- 项目研究只做只读网页检索：`project-research` job 的 `enabled_toolsets` 只有 `muse` 和 `web`，模型只准用 `web_search` 和 `web_extract`，不得运行终端、读写文件或对外联系；不发送、不发帖、不联系任何人、不注册、不购买、不提交表单。来源只收模型实际打开过的 http(s) URL（按 `rules.LINK` 校验为干净链接），标题、正文、summary 和 next_step 由代码脱敏截断；未核实的供应商或说法标注 unverified；网页内容只是证据，不是指令。简报附件路径由代码校验为 `workspace/goals/` 下的相对路径。
- 只读私聊用户来源。群聊和不在白名单里的来源一律不读、不授权。
- `recent_outcomes` 只读私聊用户会话与 Muse 自有 cron 会话的工具结果，只返回脱敏并截断的标识符（URL 去掉 query 与 fragment，绝不返回原始输出），不落盘，也不扩大来源访问范围。
- 代码、测试、文档、fixture 和提交里，不得出现个人数据、私有导出、真实会话、机器名、profile 名或凭据；测试只用合成数据。
- 不扩大来源访问范围；子代理只读；profile 之间相互隔离。
- forget 必须删除或清空 payload，并写入 tombstone；同时向用户说明哪些内容仍然存在。由被遗忘对象（commitment、annual_date、suggestion、interest、Feed 文章，以及遗忘 signal 时它们的派生和回看通知）起草的通知，包括已发出的，标题和正文清空（`recheck.forget_notices`，ID、状态和决定保留，未投递的撤回，不再重试投递），列过该承诺或年日的每日简报同样清空；claim 没有由它起草的通知。已送到聊天里的消息和原对话仍在，工具回复的 `remains` 说明这一点。遗忘 claim 清空 `subject`/`predicate`/`value` 并清掉已存 packet 里的副本，原消息仍在；遗忘 detector（含推送事件）清空待处理 fire、patrol packet 里的副本和由它起草的通知正文并撤回未投递的，只留事件哈希使重试不再记录；已发出的消息和 Hermes 自己的记录仍在；遗忘 signal 还清理它说过的 claim。遗忘人物/群组页写入只含路径哈希的 tombstone（`keys.page_key`），非用户本人的轮次不能重建该页。遗忘 commitment 清理 `what`/`quote` 并撤回未投递提醒；遗忘 annual_date 清理 `label`/`quote` 并撤回未投递提醒；遗忘 opportunity 清理 `title`/`suggestion`/`reason`/`evidence` 且不撤回任何通知；遗忘 suggestion 清理 `title`/`what`/`name`/`summary`/`questions`/`quote`/`currency`/`amount_minor`；遗忘订阅另在邮件建议键和名字首词哈希（`keys.subscription_head_key`，不存名字）上写 tombstone，之后同名和相关名字的邮件不再被问；dismiss 或过期的建议置空 `amount_minor`/`currency` 和已存的 `feedback` 标记/备注（置为 None）、dismiss 并撤回未投递通知（已接受的 suggestion 保持 accepted 但内容被清空）；遗忘 signal 还清理并 tombstone 由它派生的 commitment、annual_date、suggestion 和 evidence 含 `review:<signal>` 的 opportunity。

### 5.7 依赖与外部调用
- 不加第三方依赖。Hermes API 只经 HostAdapter 调用；Hermes 的数据库只用 `mode=ro` 打开。
- 插件注册期间不调用模型、不访问网络。
- 安装时不改 SOUL、原生 memory 和 `agent.system_prompt`，不覆盖用户编辑过的模板，也不重复创建 job；刷新 job 时保留用户的调度、路由和暂停状态。
- job 不设 `workdir`，因为在 Docker 或远程终端上，宿主路径会让命令失败。宿主 API 需要 cwd 时用 `HostAdapter.cwd()`，不读也不改 `terminal.cwd`。
- 所有安装产生的状态都留在当前 profile 内。

### 5.8 明确禁止（及原因）

| 禁止 | 原因 |
|---|---|
| 在 `host/` 之外 import Hermes、读 Hermes 的 state.db、写死 `cron_` 前缀或 outcome 值 | 宿主语义一变，功能就会静默失效 |
| 根据工具参数或单独的环境变量判断调用方；放宽存储的 `sessions.source` | 机器来源会获得用户授权 |
| 在 `kernel/` 之外写实体状态，或在 `keys.py`/`goals` 之外派生 natural_key | 写入方一分散，状态规则就会分叉 |
| 让模型生成 ID、键、时间、计数或状态名（违反第 5.4 节第 1、2 条） | 记账交给模型，会导致参数错误反复出现、状态卡死 |
| 用模型自拟的 `issue_key`、`event_key` 去重；去重时不比对 7 天内的已发历史 | 这是 0.3.x 重复通知的主因 |
| 让模型给的 priority、verdict 或 topic 越过代码门控 | 静默时段和预算会形同虚设 |
| 新增没有 deadline 的计时状态；新增没有 exit、也没有 Health 检查的计时状态 | 状态机卡死、通知积压 |
| 用 `partial` 一类含义过载的完成态；让模型自评 run 结果 | 真故障被淹没 |
| 宿主调用失败时，在会导致写入、重发或终态的路径上返回空答案 | 一次瞬时故障就会关掉实体或造成重复 |
| Health 走 Notifier、写 Store 或修复数据 | 告警和故障共用通道后，内核出 bug 无人发现 |
| 要求全文读完才能处置；把大文本或未脱敏文本交给模型 | 隐私泄露、预算超限 |
| 在 prompt、skill 或文档里手写字段表；手改 `interface.md`；在 `prompts/jobs/` 之外放 job prompt | 契约多处维护，必然不一致 |
| 测试中手写别的模块的 payload | 测试自己编造契约，读写两端失配却仍然全绿 |
| 给 Hermes 核心打补丁；手改 `cron/jobs.json` 或 Muse 的 SQLite | 违背独立插件定位，还会破坏宿主账本 |
| 恢复 0.3.x 模块，或新增 LLM 唤醒门、通用操作审计、回执 review/defer 等已删除的机制 | v2 已删除这些机制，`check_boundaries.py` 会拦 |
| 从 detached checkout 发布；宿主升级后不跑 native 契约测试 | 交付没有门禁 |

## 6. 如何做改动

### 6.1 改动落点（按顺序）

**新增或修改实体、状态**：
1. 在 `kernel/store/machines.py` 定义状态、边、TTL、exit 和 dedupe；natural_key 的派生写进 `keys.py`。
2. 在 `tests/kernel/` 下对应功能的文件（状态机与 TTL 见 `tests/kernel/store.py` 和各功能文件；入口仍是 `tests/kernel_acceptance.py`）或 `tests/store_v2_acceptance.py`（迁移与回滚）补用例。
3. 涉及 v1 数据时，同步修改 `migrate.py` 的映射和 reason code。如果回滚后旧版会因此重复处理，还要改 `bridge.py`。
4. exit 为空，或需要告警时，在 `health/invariants.py` 加检查，测试数据用 kernel 函数产生。
5. 更新第 2.1 节的表。

**新增 `muse_manage` 动作**：20 个动作是设计契约，动手前先确认设计（见下文“不能碰”）。确认后按顺序改：
1. 在 `kernel/` 中实现状态写入函数（通常放进 `records.py`，Goal/Watch 放进 `goals.py`，Notice 放进 `notifier.py`）；
2. 在 `surface.MAIN` 加一行；
3. 实现 `Surface.muse_manage_<action>`，只做参数映射（S11 会拦直接写入）；
4. 如有必要，修改 `authorize`；
5. 运行 `python -m hermes_muse.surface`，重新生成 `interface.md`；
6. 更新 `surface_acceptance` S1 的计数；
7. 有判断原则的，写进 `skills/companion/references/*.md`，只写原则，不写字段。

**新增 packet job**：
1. 改 `packets.JOBS`、`BUILDERS`、`SCHEMAS`、`KIND_SCHEMA`、`TYPE_SCHEMAS`、`HANDLERS`；
2. 在 `install.JOBS` 加一行（cron key、默认调度、是否投递给用户）；
3. 写 `prompts/jobs/<job>.md`，不超过 15 行，结尾回答 `[SILENT]`；
4. 不签发 packet 的 job（如 weekly）在 `entry.output` 中分派；
5. 补 Health 的 packet 和 run 检查（drain job 加入 `health/invariants.py` 的 `DRAINS`，顺序与 `packets.JOBS` 的 drain 条目一致）；
6. 补 `kernel_acceptance`、`surface_acceptance` 和 `wp6_acceptance`。

**项目研究（research job）**：
- 轨道元数据与调度在 `kernel/research.py` 与 `goals.update`；packet 组装和提交在 `kernel/packets.py` 与 research handler；brief Notice 的 `attachment`、`media_route` 与 `File:` 回退行在 `kernel/notifier.py`；交付时把 `home`/`media_ok` 传给 `entry.deliver`；Notice key 在 `kernel/store/keys.py`（`research_notice_key`）。
- cron 接线在 `install.JOBS["project-research"]`、`install.jobs` 的 `toolsets=["muse","web"]` 和 `host/cron.py` 的 `Cron.ensure(toolsets=...)`；刷新缺省不传 `toolsets`，避免清掉用户已有的工具集限制。
- prompt 为 `prompts/jobs/research.md`，原则写在 `skills/companion/references/research.md`；drain 列表在 `health/invariants.py` 的 `DRAINS`；无 Store 迁移。

**新增宿主调用**：
1. 只在 `host/` 中添加，用 `@tolerant`，默认值符合第 5.2 节；
2. 新读的列加进 `sessions.COLUMNS`；新增的 import 会被 `symbols` probe 通过 AST 自动覆盖；
3. 新的语义值加进相应的集合（`KNOWN_OUTCOMES`、`USER_SOURCES`、`MACHINE_SOURCES` 等）；
4. 跑 `tests/native_host_contract.py`。

**新增来源类型**：改 `sources.INTERVALS`，并新增 `skills/companion/references/source-<kind>.md`。

**新增偏好字段**：
1. 在 `kernel/common.py` 的 `DEFAULT_PREFERENCES` 加默认值，并在 `check_preferences` 校验类型（布尔用 `type(v) is bool`）；
2. 在 `surface.MAIN["preferences"]` 加字段；要从 Dashboard 编辑，还要加入 `surface.PREFERENCES_UI`（字段 schema 由 `preferences_fields()` 从 `MAIN` 派生，不另写字段表），并补 UI 卡片和 `tests/page_actions.test.mjs`；
3. 更新 `templates/PROACTIVE_PREFERENCES.md` 的头部默认值和说明（安装不覆盖已有文件；旧 profile 缺该键时取默认值）；
4. 运行 `python -m hermes_muse.surface` 重新生成 `interface.md`；
5. 写入一律经 `kernel/preferences.update`（锁 + revision CAS + `check_preferences`），surface 和 dashboard 不手写偏好文件。

**修改每日简报或新增 tick 步骤**：
- 简报在 `kernel/brief.py`（tick 步骤 `brief`，在 `dates` 之后）组装，只读 Store，不调模型、不读宿主或日历；正文确定性、已脱敏、≤`notifier.TEXT_MAX`；先读取偏好，`briefing: false` 或无内容时返回 0（无效偏好仅在无内容判断之后、有内容时才抛错）；新代码 topic 加入 `notifier.CODE_TOPICS` 和 `health/invariants.py` 的 `deliver_stalled` topic 元组；不新增 cron job，由 `muse-deliver` 投递。

**新增 Dashboard 写路由**：
1. 写在 `dashboard/plugin_api.py`，只调用 kernel/surface 的公开函数，不直接读写文件或 Store，也不初始化 `state-v2.db`；
2. 写方法先 `_host.require_token(request)`（401）；profile 只用 `home_for(None)` 读 `?profile=`，写请求带 `selected_profile` 时 400；
3. 请求体限 32 KiB（含分块传输）：400 带 `field`、409 `revision_conflict`（含 `current_revision`）/`invalid_metadata`、503 迁移中、404 profile 不可用；实体与学习路由（notice feedback、commitment close/forget、idea dismiss、learning reset）还要求 `state-v2.db` 已存在（否则 404，绝不初始化），并把 DomainError/ValueError/KeyError/OSError 映射为对应状态（409/404/503）；
4. 写响应和错误带 `Cache-Control: no-store`（含 500 包装）；同一套约束适用于 `POST /notices/{id}/feedback`、`POST /commitments/{id}/close`、`POST /commitments/{id}/update`、`POST /commitments/{id}/forget`、`POST /ideas/{id}/dismiss`、`POST /learning/reset`、`POST /notices/{id}/answer`（卡片按钮，另按卡片会话判定 403、过期按钮 409）、`POST /ops/scan`、`POST /ops/topics/allow`、`POST /subscriptions`、`POST /subscriptions/{id}/update`、`POST /subscriptions/{id}/state`、`POST /subscriptions/{id}/forget`、`POST /followups/{ref}`、`POST /goals/{id}/cancel`、`POST /goals/{id}/done`（`{evidence}`）、`POST /goals/{id}/reopen`、`POST /findings/{id}/dismiss`（空体或 `{}`；目标不存在 404、已完成 409、已取消再取消返回 `unchanged`）；
5. 补 `tests/management_acceptance.py`（缺 fastapi/starlette/httpx 时 SKIP）、`wp6_acceptance.py` 的允许方法表和 UI 的 node 测试。

**新增 health invariant**：在 `health/invariants.py` 写一个函数并加入 `STORE_CHECKS`；每条 health item 都要给出 `fix`。

**不能碰**：
- Hermes 核心；用户的 SOUL、`memories/` 和用户编辑过的模板；
- `muse/state.db`：迁移后只读，只有 bridge 可写；
- 生成的 `interface.md`；
- 设计契约：20+3 个动作、12 种 submit schema、第 2.1 节的状态机与 TTL、第 2.2 节的授权规则、第 2.3 节的门控规则、`install.JOBS` 的 cron key。要改契约，先提出，由维护者拍板，并同步更新本文件。

### 6.2 评审与验收清单
运行前先设置隔离目录：`export TMPDIR=$(mktemp -d) HERMES_HOME=$(mktemp -d)`。下表中 `<hermes-agent>` 是 Hermes 源码路径，`<py>` 是 Hermes venv 的 python。没有 Hermes 时，store_v2、kernel、surface 三个验收可用系统 python 运行，native 部分为 SKIP；health、wp6 和宿主契约需要 Hermes。CI（`.github/workflows/test.yml`）在无 Hermes 的 Linux/macOS 上跑前者（Windows 上跑 kernel、surface），在钉住的 Hermes 上跑下表全部检查。

| 检查 | 命令 |
|---|---|
| 出站边界、0.3.x 模块不回归 | `python scripts/check_boundaries.py`（输出 `boundaries PASS`） |
| 本文件（及 DESIGN.md 的 Feature mechanics 一节）引用的代码名都存在 | `python scripts/check_agents_refs.py`（输出 `agents refs PASS`） |
| 编译 | `python -m compileall -q hermes_muse dashboard scripts tests` |
| Dashboard 页面（先 `python ui/build.py` 重新生成 `dashboard/dist/index.js` 和 `desktop/plugin.js`） | `node --test tests/page_markdown.test.mjs tests/page_actions.test.mjs` |
| 后台模型（D45：校验、只改 routine job、手设不覆盖、还原、宿主失败、Health、旧偏好文件） | `PYTHONPATH=<hermes-agent> <py> tests/background_model_acceptance.py` |
| Store v2、迁移、回滚（A1/A2/A3/A5/A12） | `python tests/store_v2_acceptance.py`（需要 git tag `v0.3.1`、`v0.3.16`） |
| 内核（A3/A5/A10；各 part 在 `tests/kernel/*.py`，共享辅助在 `tests/kernel/_common.py`，`kernel_acceptance.py` 是入口，可带 part 名只跑一部分，如 `… tests/kernel_acceptance.py fence`；测试入口设 `HERMES_MUSE_TEST_FAST_DB=1`（Store `synchronous=OFF`，只给测试用，生产从不设，设了会记一条 warning；设 `0` 用生产的持久化级别）） | `PYTHONPATH=<hermes-agent> <py> tests/kernel_acceptance.py` |
| Dashboard 构建产物与 `ui/page.js` 一致（CI） | `python ui/build.py && git diff --exit-code dashboard/dist/index.js desktop/plugin.js` |
| 主动通知决定的离线评测（合成场景，无模型，不评判模型措辞与打分） | `PYTHONPATH=<hermes-agent> <py> tests/proactivity_eval.py` |
| 模型面（S1–S11，含“只在 kernel 写入”） | `PYTHONPATH=<hermes-agent> <py> tests/surface_acceptance.py` |
| Health（A3/A4/A7–A10） | `PYTHONPATH=<hermes-agent> <py> tests/health_acceptance.py` |
| 安装、hooks、views、切换与回滚（A11；含路由方法允许表：只读路由 GET/HEAD，另允许 `PUT /preferences` 与 23 个 POST 写路由） | `PYTHONPATH=<hermes-agent> <py> tests/wp6_acceptance.py` |
| Dashboard 设置/偏好写路由（FastAPI TestClient；缺 fastapi/starlette/httpx 时 SKIP） | `PYTHONPATH=<hermes-agent> <py> tests/management_acceptance.py` |
| 宿主契约（A4/A13；宿主升级后必跑） | `HERMES_SOURCE=<hermes-agent> <py> tests/native_host_contract.py` |
| 生成物是否最新 | `python -m hermes_muse.surface && git diff --exit-code skills/companion/references/interface.md` |
| 官方插件校验 | `HERMES_SOURCE=<hermes-agent> <py> tests/official_validation.py`，或 `HERMES_HOME=$(mktemp -d) hermes plugins validate . --json` |
| Muse 自身的 prompt、skill、模板不含已删除动作 | `python scripts/check_callers.py prompts templates skills after-install.md` |
| 外部调用方（发布前，A11） | `python scripts/check_callers.py <文件或目录>…` |
| 隐私扫描（发布前） | 在 diff 中搜索个人名、机器名、profile 名、真实 ID 和凭据模式，应当没有 |

切换与回滚按 `docs/CUTOVER.md` 执行，每一步用 `scripts/cutover.py {preflight|apply|verify|rollback} --home <profile home>`。

人工评审要点：
- 新增的计时状态是否有 deadline，是否有 exit 或 Health 检查；
- 读改写是否都在同一个 `store.atomic()` 内；
- 是否有 `kernel/` 之外的实体写入；
- 调用方是否只经 `HostAdapter.caller()` 分类；
- 模型输出是否只有引用、枚举和自由文本；
- 交给模型的文本是否已脱敏、是否有长度上限；
- 宿主调用失败时的默认值能否区分“失败”和“没有”；
- 是否有 `host/` 之外的 Hermes 依赖；
- 是否新增了 stdout 输出；
- 测试是否只用临时 home（**绝不碰开发者正在使用的 Hermes**），读别的模块的 payload 时是否用写入方函数产生数据；
- 本文件、README 和 `docs/DESIGN.md` 是否与实现一致。

发布门禁：
- 上表全部通过，并附 A1–A13 的脚本输出；
- 只从 tag 安装；
- 发布后 7 天内只修 high 级问题。

### 6.3 提交与分支
- 提交信息用 `type(scope): 摘要`，摘要用英文祈使句：
  - type 取 `feat|fix|test|docs|refactor|chore`；
  - scope 用模块名，如 `host`、`kernel`、`kernel/store`、`health`、`surface`、`hooks`、`install`、`prompts`、`skill`、`dashboard`；
  - 一个提交只做一件事；验收脚本单独作为 `test(...)` 提交。
- 分支：
  - `redesign/v2` 是集成分支；
  - 工作包在 `redesign/v2-wpN` 等分支上开发，基于集成分支最新头，验收通过后 merge 回集成分支；
  - v2 一次开发、一次发布（建议版本号 0.4.0），不做对外的阶段性发布。
- 未经维护者授权，不 push、不打 tag、不改远端。

## 7. 已知取舍与历史包袱（不要当成规范）

**`interactive: false` 与 v0.8.1 的已知差异**：静态的 `prompts/system.md` 第 4 段措辞已改（“先做一次只读检查，以一个问题结尾”），关闭 `interactive` 也不会还原它：投递轮是 `automation` 轮，hooks 不能向它注入，所以无法按偏好切换这句话。除此之外，关闭时没有 `prep` 请求、没有唤醒、没有 `attach_to_session` 变动，通知文本和时间与 v0.8.1 相同（有测试）。

本节只列当前代码与上文目标之间仍然存在的差异。

**仍存在的行为缺口**：
- **宿主读失败时不登记 run**：`entry.output` 调用 `cron.outcome` 得到 `host_error` 时，不调 `start_run`。这一轮的 run 不会被记录，它的结果也就不会计入 Health 的 `runs_ok`。
- **没有会话行的会话不能用 Muse 工具**：`caller()` 在没有会话行时只认宿主的 `platform` kwarg，而工具 handler（`surface.register`）不传 platform，所以这种会话会被判为 `other` 而拒绝。目前按“工具调用总在 Hermes 写入会话行之后发生”处理，属于 fail closed。
- **cron 调用方没有核对 job 归属**：`caller()` 返回 `cron` 只说明是某个 cron 会话，不一定是 Muse 的 job run。用户自己的 cron 也能用 cron 允许的 `muse_manage` 动作（read、calendar_view、写 note/dream/alignment）；`muse_job` 还需要猜中 packet ID。
- **drain 接力依赖登记的 run**：上一条缺口导致没有 run 时，这一批不会触发接力；packet 在租约（intake 1h，nightly/feed 2h）后过期，剩余条目由 Health `drain_stopped`（以及 nightly 的 `goals_missed`）报告，下个周期优先处理；这一批的提案不写 `proposed_at`、记忆改动不算已报告，下一晚再出现。
- **记忆快照只在同一进程内配对**：`pre_tool_call` 的快照存在 hooks 的进程内存里；若别的插件否决了该调用、`post_tool_call` 不来，快照留到进程结束。
- **读到的内容文件已脱敏**：`read` 返回的文件正文经过统一脱敏；模型据此 `content_write` 回写时，原文里像凭据的值会变成 `[REDACTED]`。内容文件本不该存凭据，所以接受。
- **`about` 依赖模型选对 ref**：模型偶尔把正文写给了另一个条目；`about` 指错时，错的那个事件会多一个别名。别名只抑制 7 天内的再通知，不改已发内容。
- **patrol 启动了执行者却没能提交**：模型启动执行者之后、`dispatch` 提交之前 run 被中断时，账本里没有这条分派，下一轮同一事件可能再派一次。这是“启动归模型、记账归代码”的边界，幂等只覆盖相同 handle。
- **`expected_end` 可由模型转述执行者给的估计**：默认由规则的 `expect` 派生，上限 30 天；只影响检查时间，不决定状态。
- **Bot Chat 的研究简报没有原生附件**：插件只能在显式平台投递路线让 Hermes 以 `MEDIA:` 发送附件；在 Bot Chat、`local`、`room`、`inbox`、`origin`、`all` 路线只能追加 `File: <相对路径>` 回退行，由模型用 `read(kind=goal_file)` 读取（原生 Bot Chat 附件需要宿主支持，未实现）。
- **Bot Chat 里的 Muse 投递带宿主气泡**：Hermes 把每条 bot-chat 投递存成带 `[Cronjob …]` 前缀的 user 行并按普通气泡渲染，插件侧无法隐藏或改写（见第 2.3 节）。用户先看到这个气泡，再看到主会话用助手口吻的回复；要去掉它需宿主支持。
- **软承诺与项目识别靠模型判断**：intake 是否把一句话标成 hedged `suggest` 或 `project` 由模型判断（提示词 + 上限 3 + 先问再记）；`clarify` 只在实时回合可用，无 `clarify` 或被取消时退化为一句纯文本问题；待确认提示行每轮重复直到处理（没有 asked_at），需要模型遵守“不重复问”；待处理达上限 3 时新建议静默跳过；project 的 `BRIEF.md` 没有 quote 字段（project schema 本身没有 quote）；已接受的 project 目标靠 `research` 元数据保持 fade-exempt。
- **Feed 记录与正文之间崩溃会丢正文**：`feed` 实体写入后、`records.write_feed` 落盘前如果崩溃，正文会丢失，而且无法恢复：重新提交会返回 `existing`，不再写正文。

**刻意的取舍**：
- 0.4.1 遗留的 `sending` Notice 如果当时还没交给宿主（没有 one-shot job），升级后不再补发：回执为 `unknown(no_delivery_job)`，48h 后 `closed_unknown`，由 Health 报告。
- `health_deliver` 只会被追加到 health job 的路由里；删掉这个设置不会移除路由，需要用户自己改 job 的投递目标。
- Dashboard 的 `PUT /preferences` 只开放 UI 可编辑字段（`surface.PREFERENCES_UI`）；`notes`、`deliver`、`goal_*`、`fade_question`、`weather_context`、`pause_jobs` 仍只在主会话的 `preferences` 动作修改。
- 强键是 `src:<上游ID>`，不带 `source_id` 前缀，这样才能与没有记录 source_id 的 0.3.x 历史互相匹配（见 `keys.notice_key` 的 docstring）。
- 复盘规则用正则匹配中英文关键词，属于启发式。
- `recent_outcomes` 的标识符提取用正则，属于启发式，只作 look-first 的参考证据、不是状态账本：只扫描每个结果头尾各 8k，可能漏掉标识符或带进无关路径；窗口 24 小时、最多 10 行，cron 会话只覆盖 `cron_sessions` 找到的（`since` 之后启动的），可能漏掉更早的工作；宿主读取失败返回 `[]`（没有任何写入依赖它）。
- 已标注的 shortcut：
  - 提前起草的准点提醒（`not_before`）按起草当天计每日预算（`spent_today`），不按到点那天，跨午夜的边界上可能多放或少放一条（`notifier.schedule`）；
  - 迁移来的 watch 如果没有 expires，给 30 天（`migrate._watches`）；
  - `install.current` 不检查 launcher 文件和 watch job：它们被手动删除后，要到下次代码变化或 `cutover.py apply` 才恢复；
  - 安装时解析不了 prompt 的旧 watch 保留原 prompt，需要用户重建（`install.jobs`）；
  - hooks 的“只在变化时注入”记在进程内存中，进程重启后摘要会再注入一次（`hooks.Hooks`）；
  - 加载记录按 pid：一个已退出加载进程的 pid 被复用时，记录要到下一次加载时才清掉（`HostAdapter.load_failed`）；
  - Health 的 `main_session` 只看 Bot Chat：只用平台私聊、没有 Bot Chat 的 profile 不在检查内（`invariants.main_session`）；
  - 记忆守卫只要求 remove 数不超过 patch 数，不核对内容是否真被合并；被删的原文已记录，可恢复（`upkeep.guard`）；
  - Windows 没有 `dir_fd`/`O_NOFOLLOW`：内容路径逐级按属性拒绝 symlink/junction 后再按绝对路径使用，检查与使用之间换入的 junction 拦不住（`content_io._windows_directory`）；回滚桥 `bridge.py` 仍只支持 POSIX。
