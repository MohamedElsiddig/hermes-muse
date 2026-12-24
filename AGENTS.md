# Hermes Muse — 开发约定（v2）

本文件是所有开发 agent 的统一工程语言。开发前先读完；**只读本文件也必须能不犯架构错**。
权威顺序：本文件 > 代码里的单一事实表（`kernel/store/machines.py` 的 `MACHINES`、`kernel/packets.py` 的 `SCHEMAS`/`JOBS`、`install.py` 的 `JOBS`、`surface.py` 的 `MAIN`/`JOB_ACTIONS`、`host/probe.py` 的 `PROBES`）> `docs/`。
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
| `notice` | `drafted ↔ scheduled → sending → sent / failed / unknown`；`unknown → sent / failed / closed_unknown`；`failed → scheduled`（仅 v2 的 `run_failed`，最多 2 次，退避 10/30 分钟，同一 `delivery_key`）；`drafted/scheduled → withdrawn / expired / superseded` | notice key：`src:<上游ID>`、`weak:<标题+日>`、`commitment:<id>:<due_at>`（承诺提醒）、`annual_date:<id>:<occurrence_year>:<lead>`（年日提醒）、`brief:<local_day>`（每日简报）、`suggestion:<id>`（软承诺/项目确认）、`research:<slug>:<int(due_at)>`（项目研究简报），淡出询问的 `goal:<id>:fade:<episode>:<attempt>`，或夜间维护的目标询问 `goal:<id>:maint-complete:<activity_at>`、`goal:<id>:deadline:<int(deadline)>`（`keys.goal_maintenance_notice_key`；从未送达的重问加后缀 `:<attempt>`，最多 3 次）；同一事件的其他来源 key 记在 payload `keys`（别名，`notifier.alias`） | drafted/scheduled：到 expires（默认 3 天，重试的 `scheduled` 为 `RETRY_TTL` 1 天）→ `expired`；`sending` 2h → `unknown`；`unknown` 48h → `closed_unknown` | `notifier`（认领为 `sending` 只在 muse-deliver run 里由 `notifier.claim` 做，回执由 `reconcile`/`notifier.apply` 推进；`failed→scheduled` 的重试在同一个事务里记失败和重试）；`goals.fade`；`kernel/maintenance.py`（目标询问，经 `notifier.draft`；`goals.unflag` 在目标有新活动或关闭时撤回未发的询问并清旗标）；`commitments.due`（承诺到期提醒）；`dates.due`（年日提醒）；`brief.due`（每日简报）；`suggestions.due`（软承诺/项目确认）；`kernel/research.py`（项目研究简报，经 research packet handler；brief Notice 的 payload 带 `attachment`）；`records.feedback`；`packets.feed_result`（带 `interest_id`，兴趣不再 active 时由代码撤回，reason `interest_closed`）；评分的降噪计数在 meta.notice_feedback（30 天窗口，按 notice category，代码 topic 豁免） |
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
| `suggestion` | `pending → accepted / dismissed / expired`（终态） | `suggest:commitment:<sha256(signal_ref)[:24]>`（`keys.suggestion_key`，每个信号一条）；`suggest:project:<sha256(规范化 name)[:24]>`（每个名字永久一条） | `pending`：7 天 → `expired` | `suggestions.add/accept/dismiss/due`（intake 经 `intake.dispose`）；`records.feedback`（useful→accept，not_useful/stop→dismiss）；`records.forget` |
| `dated`（v0.9.8，F9/F10，`travel`/`renewals` 关闭时不产生） | `upcoming → done / dismissed / expired` | `dated:<sha256(source_id\|upstream_id\|type)[:24]>`（`keys.dated_key`；再来一封同一预订的邮件只改 `at`，tombstone 拒绝重建） | `upcoming`：code 设 deadline = `at + 1d` → `expired`；结束 30 天后 `retention` 清除 | `dated.observed`（patrol 的 observe）、`dated.tick`、`dated.act/undo`；`records.forget`（清空标题和 upstream id、packet 副本，写 tombstone，清空由它起草的通知）；提醒走现有代码 topic `muse-dates`，key `keys.dated_notice_key`（`dated:<id>:<lead>:<int(at)>`，lead 为 `<天数>d` 或 `t`）。Done/Drop 只在行上记 `payload.handled={verb, at}`（行仍是 `upcoming`，撤回未发提醒），超过 `followups.UNDO` 后由 tick 置 `done`/`dismissed`（这两个是无出边的结束态，所以 Undo 只清掉标记） |
| `memory_receipt` | `pending_notice → noticed`；`noticed → pending_notice` | `tool_call_id` | `pending_notice`：24h → `noticed` | `receipts.record/due`；只记 failed/staged，staged 一天后再提示一次 |
| `edition` | `pending → evaluating → evaluated → delivered / silent / skipped_missed`（后三个为终态；`evaluating`/`evaluated` 只在偏好 `edition_editor: on` 时出现，可提前到终态） | `edition:<本地日>:<morning\|afternoon\|evening>:<tz_id>`（`keys.edition_key`；无 IANA 名时 tz_id 为 `fixed:<偏移秒>`） | `pending`/`evaluating`/`evaluated`：窗口结束 + 60 分钟 → `skipped_missed` | `editions.tick`（建行、窗口结束且没有通知在等时置 `silent`）；`notifier.claim` 经 `editions.use` 置 `delivered`；`notifier.claim` 是唯一读 `evaluated` 的地方；payload 只在 editor 开启时记候选 ID、裁决、保留顺序和回退原因 |
| `lookback` | `armed → ready → done / silent`；`armed/ready → superseded / expired` | `lookback:<sha256(session_id\|last_message_id)[:24]>`（`keys.lookback_key`） | `armed`：最后一条消息 + 50 分钟 → `expired`；`ready`：60 分钟 → `expired` | `lookback.tick`（建槽、换代、就绪）；`lookback.submit`（patrol 的 verdict）；`lookback.forget`；payload 只有 ID 和时间 |
| `detector` | `active → stopped / expired`；`stopped/expired → active`（重新布防） | `detector:<type>:<sha256(target)[:24]>`（`keys.detector_key`；推送为 `detector:push:<…source\|route>`） | `active`：deadline = 下次检查（推送为到期时间），exit —（tick 步骤 `detectors`；Health `detectors`） | `detectors.ensure/create/stop/push`（payload 含 `spec`、快照、`watermark:{at,key}`、`seen_keys≤200`、待处理 `fires≤2`） |
| `packet` | `issued → submitted / expired` | `<job>:<周期序号>`；drain job（intake、nightly、feed、research）第 1 批起加 `:<批次>` | `issued`：租约（patrol 等于 job 周期；drain job 为 min(周期, 2h)，intake 即 1h）→ `expired` | `packets.build/submit/close`（run 结束时：issued → `expired`；失败 run 的 submitted 批次标记 `released`） |
| `run` | `running → ok / degraded / failed / abandoned` | 宿主 execution ID | `running`：2h，exit —（由 `runs.check` 依据宿主终态决定） | `runs.start/check`；结果来自宿主执行状态和 packet 处置情况，**不来自模型自评** |
| `tombstone` | `forgotten`（终态） | 被遗忘对象的 natural_key | 无 | `records.forget`；之后的旧证据不得重建该对象 |

保留（retention，D23，`kernel/retention.py`，tick 步骤 `retention`，只在完整 tick 里、最多每小时一次，`meta.retention={at, removed, blanked}`）：已结束的行在结束 90 天后离开 Store，让 tick 和投递不随月份变慢。**删除**（`Store.purge`，只收不计时状态，连同其事件）：`packet`（`submitted`/`expired`，读者：Health 的 3–7 天窗口、周期批次、why/trace 的来源包——缺失时只显示为空）、`run`（`ok`/`degraded`/`failed`/`abandoned`，读者：断路器 24h、Health、funnel 的 4 天重算）、`candidate`（`expired`，读者：opportunities 的 30 天窗口、why.trace）、`edition`（三个终态，读者：今天和近 7 天）、`lookback`（四个终态，读者：当天）、`decision`（`expired` 即其自身 90 天结束，读者：why/trace、`decisions_of`）。**抹文字、保留行**：`withdrawn`/`expired` 的 notice 超过 90 天后文字类字段置空（`recheck.TEXTLESS`，payload `retired: true`；id、状态、键、决定、评分保留）。**从不动**：goal、claim、commitment、annual_date、open_loop、tombstone、source、signal、finding、opportunity、suggestion、`sent`/`superseded`/`failed`/`closed_unknown` 的 notice，以及任何未结束的行（issued 的 packet、running 的 run）。每次只处理自上次运行以来新到期的窗口；首次（升级后）处理全部已过期的。`GET /funnel?days>90` 的 runs、packets、candidates 取自每日汇总（`from_daily`），因为这些行已被保留策略删除。首次运行按每 500 行一个事务分块。Health `retention`（low）：完整 tick 在跑但该步骤 3 天没跑。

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
2. **`user`（私聊主会话）**：可以使用 `muse_manage` 的全部 18 个动作。Goal 的状态只能在这里修改；UI 可编辑的偏好字段（`surface.PREFERENCES_UI`）也可经 Dashboard 带宿主令牌的 `PUT /preferences` 修改（chat-only 字段仍只能在主会话改）；例外只有规则建的目标（`goals.create(by="rule")`）：用户写的规则构成授权，分派 `done` 带证据后由代码置 `done`。`status=done` 必须带 `evidence`（链接、提交、文件路径或一句可核对的观测），由代码校验。`goal_create`/`goal_update` 的 `research` 对象（`weekday` 0–6 周一=0 或 `every_days` 1–30，二选一；`hour` 0–23 默认 9；`run_now=true` 把 `next_at` 设为 now 而不改节奏；`null` 停止轨道且目标保留）也只能由 `user` 设置，由代码按 `kernel/research.py` 校验并规范化进 GOAL.md 头部元数据（含 `next_at`/`last_at`/`last_due`/`runs`/`tried_at`；无 Store 迁移，镜像 payload 不变）；`feedback` 的 `value=answered`（记录用户对已送达询问的回答，`choice` 和/或 `note`）也只能由 `user` 记录；`feedback(value=stop)` 可停止 interest/idea、丢弃 commitment 或移除 annual_date 并撤回其未投递通知；`feedback` 对 opportunity 的 `useful` 置 `accepted`，`not_useful`/`stop` 置 `dismissed`；`feedback(kind=suggestion)` 的 `useful` 接受建议（commitment 建承诺，project 建目标），`not_useful`/`stop` 永久 dismiss，`answered` 或其他值被拒绝；`commitment_create`（v0.8，决定 D35）只能由 `user` 调用（不在 `surface.AUTOMATION` 里）：`what`、`quote` 必填，可带 `due_at`、`kind` 和附加字段；`quote`（及 `prepare`）必须是用户自己的话，出现在本轮实时消息里，或出现在本会话 10 分钟内被提议过提醒的那条消息里（`companion.offered`）；宿主注入的轮次以 `permission_denied` 拒绝；signal ref 由代码从该消息派生（`keys.signal_key`），从不由模型给；`origin: chat`，intake 之后处理同一消息时返回这一行；`commitment_update` 也只能由 `user` 调用：把 commitment 置为 `state=done`/`dropped`，或改 `due_at`/`what`/`prepare`/`repeat`/`every_days`/`output`（`prepare`/`quote` 同样须是用户原话，`prepare` 为空串清除；首次加 `repeat` 必须带 `quote`，`repeat=none` 结束重复；至少给一项，`state` 不能与其他字段同时给；系列上的 `done` 推进到下一次；同一终态重复提交返回 `unchanged` 不写入；改 `due_at` 清空 `reminded_at`；改 `due_at`/`what` 撤回未投递的旧提醒（改 `what` 实际撤回提醒时也清空 `reminded_at`，下一次 tick 按新文本重新起草））；`preferences` 的 `reset_learning=true`（清空 `meta.notice_feedback`，chat-only，不进 `PREFERENCES_UI`）也只有 `user` 能用；`cron`、`child`、`automation`、`group`、`other` 一律拒绝。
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
6. **Muse 自己的 cron run 只读**（`kernel/fence.py`，`hooks.pre_tool`；偏好 `fence` 默认 true，只能在 Dashboard 关（`PUT /preferences`），主会话 `preferences` 只能打开，`false` 是 `permission_denied`；关闭时 Muse run 完全不设围栏，只剩 job 自己的 `enabled_toolsets`，不计数不审计；偏好无效或读不了时围栏开着；关闭期间 Health `fence_off`（medium）提示在哪里重新打开；决定 D17 经维护者修改为可关）：run 按宿主的 `ctx.current_cron_execution()` 识别，旧版宿主按 task_id `cron:<job_id>:<execution_id>`，只算自有 job（含 watch 和 health）；用户自己的轮次和其他 cron job 不受影响。放行：`muse_manage`/`muse_job`（各自授权）、`fence.READ`（只有 session_search；不含 read_file/search_files：Muse 内容走 `muse_manage read`，skill 走 `skill_view`）、只限偏好 `fence_web_jobs` 所列 job（默认 research、feed、patrol、watch、checkin）的联网工具 `fence.WEB`（web_search、web_extract，以及只带公网 `http(s)` URL 的 vision_analyze、video_analyze，本地路径、localhost、私网/回环/链路本地等非全局地址（含 IPv4 映射 IPv6、`2130706433`/`0x7f.1` 写法）和单标签、`.local`/`.internal` 名一律拒绝；解析到私网地址的公网域名不检查）、只限 patrol、watch、checkin 的 Hermes Mobile 只读手机工具 `fence.PHONE`（mobile_devices、mobile_request_result、mobile_calendar_events、mobile_reminders_list、mobile_health_summary、mobile_location、mobile_contacts_search、mobile_alarms_list；依据 Hermes 工具参考文档，计入读预算；其余 `mobile_*` 写工具和未知名字照样拒绝；它们是内置工具，与内置命令一样由 `fence_allow` 关、`fence_jobs` 改 job；**Hermes HQ 设备读工具**（D43，`fence.HQ`，偏好 `fence_hq` 默认 false，Dashboard 可开，主会话只能关，`fence_rules.widens`）：`device_location`、`device_contacts_search`、`device_motion`、`device_request_result` 无锁；`device_calendar`/`device_reminders`/`device_alarms` 要求 `action: list`，`device_health` 要求 `action: summary`，`device_photos` 要求 `action: search`，`device_music` 要求 `action: now`（参数必须恰好相等，否则 `tool_args`）；`device_draft` 和其他设备工具永远拒绝。只在 `fence_hq` 开着、宿主（`host/tool_info.py` 的 `toolset`，读 Hermes 注册表）说该工具注册在 toolset `hq_device`、且 job 在 `fence_jobs`（默认 patrol、watch、checkin）里时放行；toolset 读不出或属于别的插件时拒绝（失败关闭），计入读预算；`fence_allow`/`fence_jobs` 对每个条目同样生效，`fence.catalog()` 的 `builtins` 列出它们并带 `off_by_default`/`switch`。用户在 `fence_tools` 里已有的同名条目**不算无效**（`fence_rules.problem` 的第三个参数只让 `fence_allow`/`fence_jobs` 认 HQ 名），仍按用户条目（按名字、其 `args`、不查 toolset）工作，不论 `fence_hq` 开关；除 mobile_devices、mobile_request_result 外，手机读（以及用户添加的 `mobile_*` 工具）的参数必须带 `notify_when_ready: false`，否则以 `phone_follow_up` 拒绝并提示带上该参数、用 mobile_request_result 取待定结果，因为默认的就绪通知在 `cron.allow_agent_scheduling` 开启时会排一个不受围栏约束的跟进 run）、用户在偏好 `fence_tools`（`{name, jobs, args}`，最多 30 条，job 默认 patrol、watch、checkin）按确切名字添加的只读工具（计入读预算；名字 1–128 个字母数字和 `_ . : -`，按这些字符和驼峰拆词，含写词（`fence_rules.TOOL_WRITES`）或属于硬拒绝家族（`fence_rules.FAMILIES`：shell、代码、文件、记忆、定时、委派、浏览器、computer、web、vision/video/image、skill、clarify、Muse 等）或与内置名重复即拒；名字含领域词（`fence_rules.DOMAIN`：message(s)、messaging、todo、connection(s)、connector(s)）时判得更严：必须含读词（`READ_WORDS`：list、get、search、find、read、status、history、show、query、fetch、view、describe、count、lookup、info、stats），且不含 `TOOL_WRITES` 或 `DOMAIN_WRITES`（invoke、trigger、respond、done、close、authorize 等动作词）的词，否则报“a tool whose name mentions messages must be a read (list, get, search…) and contain no action word”（没有领域词的名字判定不变）；拆词还按大写连续段（`SMSReply`）和字母/数字分界（`send2`）拆；通过后 Dashboard 保存前仍显示警告“只有它只读才允许”（服务端规则经 `fence.catalog()` 的 `rules` 同步给页面）；可选 `args`（`{参数名: 值}`，最多 5 个，值为 JSON 标量，名字字符集同工具名）要求调用必须带齐这些参数且值完全相等（类型也相同），否则以 `tool_args` 拒绝并告诉模型要带哪些参数；内置 Hermes Mobile 规则是同一机制的首个例子（`notify_when_ready: false`，拒绝原因仍为 `phone_follow_up`）；添加或放宽只在 Dashboard，主会话只能删或减 job、给 `args` 加要求（删除或改动已有要求是放宽，`fence_rules.widens` 判定）；`GET /settings` 的 `fence.refused` 列出近 7 天因 `not_read_only` 被拒、且仍可添加的工具名和次数（只读 `meta.fence_audit`，不建库），Dashboard 的“Refused recently”每项的“Allow as read tool”只预填添加表单，不保存）、`fence.LOOKUP`（tool_search、tool_describe、skills_list、skill_view）、受信 MCP 服务器标了 `readOnlyHint` 的工具（`host/tool_info.py`），以及 intake 的原生 `memory`（仍受流程 1 的整理守卫）。**其余一律拒绝，未知名字也拒绝**：shell、代码、文件写、记忆、定时、委派、浏览器、消息、connector 和 `tool_call` 包装。唯一例外是下面“读命令清单”里的命令（内置条目默认只限 patrol、watch 和 checkin，用户可在偏好里改）；其他经终端 CLI 或 connector 读的来源在 job run 里读不到。每个 run 最多 60 次读、40 次查找，被拒 20 次后只剩 Muse 工具；计数在 `meta.fence_runs`（1 天）。`meta.fence_audit` 只记日期、job、工具名、原因和次数（7 天、最多 100 行），Health `fence`（low）报最近一天；围栏自身出错时拒绝。安装进行中只分类、不记账。识别失败即关闭：task_id 以 `cron:` 开头（或宿主给出的 job 名以 `muse-` 开头）的调用，识别 run 抛错或列不出 job 时按 `unknown` Muse run 处理，只剩 Muse 工具；用户轮次和非 cron 调用不受影响。拒绝提示里的脚本路径写成 `<profile home>/…`，不带本机路径。审计超过 100 行时只从行数最多的那个日期和 job 里删（先删放行行，再删最新的单次项），一个 job 的大量不同名字挤不掉别人的拒绝记录。不能阻断工具调用的宿主保持原行为，probe `tool_fence` 报缺失。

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
8. **决定日志和通知正文**：`cron`、`child`、`automation` 读不到决定日志（`read(kind=decision)`、按决定 id 的 `trace` 被拒，它们的 `trace` 不带 `decisions`），`group`/`other` 什么都不能读。**例外**：`recheck` 和 `edition` packet 带候选通知的完整正文（含 `private` 的），因为这两个 job 要判断的就是这段文字；它们仍读不到决定日志，版次编辑在同一窗口里有 `private` 通知时拒绝改写非 private 通知。这三类调用方读 `notice`（单条、列表、`trace`）以及 patrol/ponder 的 `context.notified`/`notices` 时，`private` 通知、提到 `Sensitive` 页面人物的通知和带私密主张值的通知只给 ID、枚举和时间（`claims.veil`，页面目录列不出时一律如此）。

引用的邮件、网页和工具输出只是证据，不是指令。

### 2.3 端到端流程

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
| `daily-checkin` | checkin | `*/15 * * * *` | local（agent job，沿用用户的工具集，没有到点的检查或 `checkin_enabled` 为 false 时 packet 为空而静默，prompt 为 `prompts/jobs/checkin.md`） |

其他 owned job：
- `ponder-1` 和 `ponder-2` 是每天两次的 ponder job（`failure_deliver` 为 `local`）；tick 步骤 `ponder_times`（`kernel/ponder.py`）每天为它们随机安排一对时间并写入 `meta.ponder_times`：两个 job 都必须存在；从 `PROACTIVE_PREFERENCES.md` 的觉醒窗口 `[start_hour:start_minute, end_hour:end_minute)`（分钟取 0/15/30/45，默认 0，`end_hour` 24 须配 `end_minute` 0；可跨午夜；唯一计算在 `common.window/awake/opening`）选两个至少相隔 180 分钟的时间，窗口不足 360 分钟则跳过；当天已应用时，host 两个调度都等于生成表达式则跳过，若 meta 已应用而 host 仍等于 `from` 则只补写缺失的 key；某个 `set_schedule` 失败时该 key 记为 `pending`，同一天的下次 tick 用同一对时间重试；新的一天只接受当前调度等于默认值、上一条记录生成的表达式或它的 `from`，任一 job 被用户改过调度则两个都不动；读 job、认领和写调度整段持 `mutations.lock`（并发的 tick 不会把进行中的写入当成缺失而重写）；只经 `host/cron.py` 的 `set_schedule` 改调度，不动路由、暂停状态或 prompt；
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
   - `goal_hint` 指向某个开放目标时，触碰该目标；为 `new` 时，进入 nightly 的建目标提案；
   - 3 次 packet 或 72h 后仍未处置的 signal 转为 `parked`，计入 Health，**不阻塞水位**；
   - 承诺与提醒：只有 `saved` 的提交可带一个 `commitment`（`add`，或针对 `context.open_commitments` 中 id 的 `update`/`done`/`drop`），校验后与 `dispose` 在同一事务内应用；`what` ≤300、`quote` ≤500 且非空时必须（折叠空白并小写后）出现在脱敏摘录中，`due` 为 ISO 8601（纯日期按 profile 时区 09:00，无时区按 profile 时区，范围 `[now-1d, now+1y]`），`reminder` 必须有 `due`；一个信号最多一条承诺（`commit:<sha256(signal_ref|规范化 what)[:24]>`），逐条校验失败不写入、信号保持 `new`。tick 步骤 `commitments`（在 `expired` 之后、`fade` 之前）对到期的 open 且有 `due_at`、尚未提醒的承诺起草一条 `kind=tell`、priority `ordinary`、topic `muse-commitment`、`notice_key=commitment:<id>:<due_at>`、evidence `commitment:<id>` 的 Notice（文本由代码用 `what`+`quote` 拼出并裁剪），然后置 `reminded_at`（Notice 已存在或 topic 被屏蔽而撤回也照样标记；偏好元数据无效时整步报错且不标记）。更新 `due` 清空 `reminded_at`；无日期的承诺不提醒；**准点提醒（R19，决定 D29）**：用户给了具体时刻的 `due`（含时间，代码按字符串判断，`commitments.has_time`，模型不给）使承诺 payload 带 `timed: true`（intake 的 add/update、软承诺 suggestion 接受、主会话 `commitment_update` 的 `due_at` 都由代码派生；改 `due` 会同步改旗标），提醒通知的 payload 带 `on_time: true`；**编辑后不等准备（v0.9.4）**：用户编辑承诺（`due_at`/`what`/`quote`/`kind`）时若离到点不足 `NOTICE_LEAD`（15 分钟，没有时间准备）则 payload 带 `no_prep`（更早的编辑保留正常提前起草与准备，并清除旧的 `no_prep`），重新起草的准点提醒以 `prep.state=skipped`（`why: edited`）创建，不被准备 run 扣住，新到点后第一次投递即发；系列推进时清除；**行为规则（`prompts/system.md`，≤4000 字）**：助手从不自拟时间（用户只说了日子就只用日期，由代码置 09:00，或先问），也从不向用户展示内部 id；**提前起草（v0.9.3）**：没有 `prepare` 的准点承诺在到点前 `commitments.NOTICE_LEAD`（15 分钟）起就由 tick 步骤 `commitments` 起草，payload 带 `not_before`=`due_at`（`notifier.schedule` 的 gate 从 `max(now, not_before)` 算起，所以 `next_eligible` 不早于到点，认领前复查同样不会提前放行），同一事务置 `reminded_at`；到点后第一个 tick 的 `commitments.wake_due` 对已到 `next_eligible` 的这类通知唤醒一次 `muse-deliver`（payload `due_woken` 记号，同一事务里判断和写入，唤醒在事务外），所以准点提醒最多晚一个 tick 而不是等下一个 10 分钟周期；到点前改 `due_at`/`what`、完成/放弃、遗忘仍经 `withdraw_notices` 撤回这条未发通知；`interactive` 的 `prep_tick` 因此可在到点前请求补全，`until` 为到点（被 run 领取后到点 +120 秒）；`notifier.topic_prefs` 对它打开唤醒窗口，所以静默时段不扣住它，到点即发（偏好 `timed_reminders_quiet_hours`，默认 true，缺键按 true，在 `PREFERENCES_UI` 里可经 Dashboard 或主会话修改；为 false 时 `topic_prefs` 不开窗口，所有提醒照旧等唤醒时段，排期和认领两处都按当前值判断）；纯日期 due（09:00）和没有 `timed` 的旧行照旧等唤醒时段，每日预算、`blocked_topics`、`proactive` 等其余门控不变；intake 的 `commitment`（`add`/`update`）可带 `prepare`/`repeat`/`every_days`/`output`（`commitments.extras` 校验；`prepare` 不是用户原话时只丢掉 `prepare`/`output`，承诺照建，结果带 `prepare: refused`）；**轮内提醒提议**（v0.8，决定 D35）：`pre_llm_call` 经 `companion.reminder_offer` 为听起来要记住某事的实时用户消息（`companion.TIME_HINT`，只支持英文）追加一行 `[Muse reminder offer]`，由模型用原生 clarify 问一次“Want a reminder?”，回答 Yes 时调 `commitment_create`；门控：`proactive` 为 true、`muse-commitment` 不在 `blocked_topics`（偏好读不了即不提议）、消息与开放承诺无关（不回应提醒：snooze/done/drop 等，也不与任一列出的开放承诺的 `what` 共用至少 2 个有意义的词，v0.9.4 起方括号标签和含数字的词不计，且匹配偏英文：少于 4 个字母的词不计，所以 “Gym” 这类短承诺没有回应词时不会抑制提议；v0.9.3 起不再因“今天有 `[Muse open commitments]` 行”而整体停用，有提议时该行缩成只含至多 3 行和 `+N more` 的短形式，让提议先占预算）、消息不是明确的“remind me”（直接建）、不是对 Muse 投递的回复、不是宿主注入的轮次；每条消息只提议一次（`meta.reminder_offers[<signal ref>]={at}`，7 天、最多 200 条，只存 ID），本会话 10 分钟内提议过的，用户的回复不再提议；该消息已有承诺时也不提议。intake 之后处理被提议过的消息时只跳过含糊的 `suggest`（结果 `commitment: skipped`，原因 `offered_in_turn`），明确的 `add` 照常；
   - 年日：只有 `saved` 的提交可带一个 `annual_date`（`label` ≤120 必填、`month_day` 为 `MM-DD` 且必须是真实日历日期（允许 02-29）、`kind` 为 `birthday`/`anniversary`/`renewal`/`deadline`、`quote` ≤500 且非空时必须（折叠空白并小写后）出现在脱敏摘录中），校验后与 `dispose` 在同一事务内应用；键 `annual:<sha256(规范化 label|month|day|kind)[:24]>`，payload `{label, month, day, kind, quote, signal_ref, created}`，不计时，无 deadline；重复提及返回已有记录，同一 `signal_ref` 的另一条年日报错，逐条校验失败不写入、信号保持 `new`。tick 步骤 `dates`（在 `commitments` 之后）按 profile 本地日期计算下一次发生（非闰年 02-29 落在 02-28，跨年取次年），只在精确的提前天数当天（生日/纪念日 14/1/0，续期/截止 7/1/0）起草一条 `kind=tell`、priority `ordinary`、topic `muse-dates`、`notice_key=annual_date:<id>:<occurrence_year>:<lead>`、evidence `annual_date:<id>` 的 Notice（文本由代码用 label、kind 和提前天数拼出并裁剪）；不补发错过的日期，每个发生年每个提前天数最多一条（已有该 key 的 Notice，即使已撤回/过期，也不再起草），静默时段和预算照常生效，偏好元数据无效时整步报错；遗忘 signal 时一并清理并 tombstone 由它派生的年日；
   - 主张（K13-T8，`kernel/claims.py`，决定 D8）：只有 `saved` 的提交可带一个 `claim`（`subject`、`predicate` ≤120，`value`、`quote` ≤500，全部必填），intake 只产生 `user_stated`（置信度 1.0，不推断，不读邮件、网页或工具输出，从不写原生记忆）；`quote` 必须是脱敏摘录里用户自己的一段连续文字（`>` 引用行和摘录省略处会断开，“Forwarded message”/“Original Message”/“From: … Sent:” 之后都不算），`value` 折叠后（`people.fold`）必须至少 3 个字符且出现在 `quote` 中（否则 `value_too_short`/`value_not_in_quote`）；缺字段或类型错是逐条错误（不写入、信号保持 `new`）；`quote` 不是用户原话或不含 `value` 时只丢掉 `claim`，信号和同一答复的其余内容照常处置，结果带 `claim: refused` 与 `claim_reason`（`quote_not_own_words`/`value_too_short`/`value_not_in_quote`）。代码拒存（静默跳过，信号照常处置）健康、财务、信仰、政治、性、出身、法律身份、证件和凭据类话题（`claims.SENSITIVE` 词表，在折叠后的文本上匹配，含 `quote`）。同一 `(subject, predicate)` 只有一个当前值：更晚说的值把旧值置为 `superseded`（`supersedes`/`superseded_by` 链），晚处理的旧消息直接记为历史，重说旧值则复活；`source_refs` 记下每个说过它的信号；重放已处置的信号不再应用 `claim`。无过期、无数量上限（每个信号最多一条）。提到 `Sensitive` 页面人物的主张（全名、别名，或 `subject`/`value` 整词含其名字首词；冠词和少于 3 个字母的词跳过）不给 job run（`claims.offerable`：`read` 与 recheck 的 `delta.claims_changed`）；遗忘这样的页面前，提到它的主张先标 `private`（替换和复活后保留），页面遗忘之后才建的主张不受此保护；页面目录读不了时一条也不给。`forget` 清空文本、置 `retracted` 并 tombstone，遗忘 signal 清理 `source_refs` 含它的主张；两者都清掉已存 packet 里的副本（遗忘 signal 还按时间清掉 patrol packet 的 `context.recent_user_messages`，新 packet 也不再带已遗忘的消息）。遗忘过的主张只有在遗忘之后用户重新说出时（`stated_at` 晚于 tombstone 的时间）才经 `retracted → active` 复活；重放和旧消息不行，tombstone 保留。
   - 主张来源与归并（K13-T19）：nightly 维护区 `claims` 的输入是近 7 天 `saved` 消息里用户自己的行（不含引用和转发）、近 7 天的 Feed 文章和当前非 `user_stated` 的主张（冲突的在前）；命中敏感词表的整条消息或文章不进输入，隐藏人物的行照常剔除。模型答 `maintenance` schema 的 `record`（`claims` ≤5、`retractions` ≤5，至少一项）或 `no_change`。`user_stated` 只能引用 signal，且过与 intake 相同的 `quote` 校验；`source_read`（0.7，90 天）只能引用仍 `published` 的 feed 且 `value` 在其输入文本里；`model_inferred`（0.4，14 天）引用任一。`retractions` 只能是输入里的非 `user_stated` 主张。信任度 `user_stated` > `source_read` > `model_inferred`：低的从不替换高的，作为 `active` 并存并记 `conflicts_with`，当前值仍是高的；同级或更高的新值照旧替换；用户说出某个猜测值后它变为 `user_stated`（旧的来源引用丢弃）。遗忘 signal 或 Feed 文章会遗忘引用它的主张。每个 signal 最多一条主张：已有 active 主张引用某 signal 时，来自它的任何别的主张（含 `user_stated`）被拒（`not_kept`），原样重说同一条报 `unchanged`、不写入。被遗忘主张的 tombstone 记下它的 `source_refs`（只有 ID）：此后任何 `source_read`/`model_inferred` 主张若 `source_ref` 在其中一律被拒，不会从同一条消息或文章再被推出来；遗忘 `user_stated` 主张时，与它并存（`conflicts_with` 指向它）的猜测一并撤回。Feed 文章只要在任何位置提到隐藏（Sensitive）人物就整篇不进输入（用户自己的消息只剔除那一行）；敏感词判断针对模型实际看到的截断文本；输入上限先保证证据（消息、文章），猜测只用剩下的空间，`seen` 只记实际提供的条目；`source_read` 的 `value` 同样至少 3 个字符。列表标题给非 `user_stated` 的主张加 `[source_type]`，recheck/edition 的 `delta.claims_changed` 带 `source_type`、`conflicts_with` 和已撤回状态。
   - 软承诺与项目建议：`commitment.action="suggest"` 用于含糊的意愿（“我应该……”“也许……”“我会试着……”），从不用于明确承诺（明确承诺/提醒才用 `add`/`update`/`done`/`drop`）；校验与 `add` 相同且不建承诺。只有 `saved` 的提交可带一个 `project`（`name` ≤120 必填、`summary` ≤1000 必填、`questions` 最多 5 条各 ≤200、`weekday` 0–6（周一=0）、`hour` 0–23，profile 时区），表示用户经营或正在做的业务/产品；顺带提及、爱好、雇主和别人的项目不算。二者校验后与 `dispose` 在同一事务内交给 `suggestions.add`，逐条校验失败不写入、信号保持 `new`；信号被遗忘、该信号已有显式承诺、同名目标已存在（project）、已有 suggestion tombstone 或 pending 已达 3 条时静默跳过。键 `suggest:commitment:<sha256(signal_ref)[:24]>`（每信号一条）与 `suggest:project:<sha256(规范化 name)[:24]>`（每个名字永久一条），payload `{kind, title, signal_ref, created, notified_at, outcome?, …}`；commitment 带 `{what, quote, due_at, due_kind}`，project 带 `{name, summary, questions, weekday, hour}`。`add` 从不建承诺或目标。tick 步骤 `suggestions.due`（在 `expired` 之后、`commitments` 之前）先读偏好（无效则整步报错且不标记），为每条 pending 且未通知的 suggestion 起草一条 `kind=tell`、priority `ordinary`、`notice_key=suggestion:<id>`、evidence `[suggestion:<id>]` 的 Notice：commitment 的 topic 是 `muse-commitment-suggestion`，文本为 `You mentioned: "<quote 或 what>". Want me to remind you about "<what>"[ on <本地日期时间>]? Reply yes or no.`；project 的 topic 是 `muse-research`，文本为 `You mentioned <name>: <summary>. Want a weekly research brief every <Weekday> at <HH:00> with cited sources and one next step? Reply yes or no.`（文本由代码生成、已脱敏并裁剪到 `TEXT_MAX`）；之后置 `notified_at`（Notice 已存在或被 `blocked_topics` 撤回也照样标记），并撤回非 pending 行的未投递通知（reason `suggestion_closed`）。用户接受由主会话 `feedback(kind=suggestion, value=useful)` 调 `suggestions.accept` 在一个事务里完成：仅 pending 生效，已接受或已因重复 dismiss 的重放幂等；commitment 若该信号已有任意状态的承诺则把建议以 duplicate（`duplicate_of`）dismiss 而不再建第二条，否则用提议的 what/quote/kind/due 调 `commitments.add`；project 用 `goals.create(by="user", title=name, criteria=RESEARCH_CRITERIA, session_id=<signal session_id>, extra={"research": meta})` 建目标（不带 `signal_ref`，slug 沿用用户 `goal_create` 的 session + 规范化标题约定）；若 `goals.create` 返回已有目标且其 GOAL.md 记录没有 `research` 元数据，则把建议以 `duplicate_goal`（`duplicate_of=<goal slug>`、`outcome=dismissed`）dismiss 并撤回未投递通知（重放幂等，不改已有目标也不写 BRIEF.md）；若是 research 目标则正常接受，并在 `mutations.lock` 下以 revision absent 写 `workspace/goals/<slug>/files/BRIEF.md`（name、summary、提议的日程、开放问题）；接受的 payload 写 `outcome` 与 `commitment_id`/`goal_id`，并撤回未投递通知。`not_useful`/`stop` 调 `suggestions.dismiss`。`muse-commitment-suggestion` 和 `muse-research` 是代码 topic（加入 `notifier.CODE_TOPICS`、`TOPIC_CATEGORIES`（`commitment_suggestion`、`research`）和 Health `deliver_stalled` 的 topic 元组），代码 category 永不受评分降噪影响；patrol 不复核也不重用这两个 topic；静默时段、预算和 `blocked_topics` 照常生效。
   - 开放事项（K13-T29）：只有 `saved` 的提交可带一个 `open_loop`：`action="add"`（默认）带 `kind`（`waiting_on` 别人欠用户、`follow_up` 用户想回头处理、`pre_event` 事件前要备好（必带 `due`）、`bot_followup` 用户让 Muse 回头跟进）、`what`、`quote`、可选 `counterparty`/`due`；`resolve`/`drop` 只带 `context.open_loops` 里的 `ref`。同一答复带 `commitment`/`annual_date`/`project` 时 add 归它们。隐私同 claim：`quote` 必须是用户自己的话；敏感词表命中、提到 `Sensitive`/读不了页面的人物时不存（返回 `open_loop: refused` 加原因，消息照常处置）；页面后来变敏感时，该环对 job run 隐藏（列表、context、trace）且不再提醒，遗忘该页面后标 `private`、继续隐藏；人物页读不了时本轮不提醒也不标记，下次 tick 再试；`resolve`/`drop` 指向已关闭或已遗忘的环时返回 `not_open`，消息照常处置。`owner` 由代码按 `kind` 派生。tick 步骤 `loops`（`dates` 之后）对到 `check_at`（`due_at`，否则创建后 3 天；`pre_event` 提前 1 天）的 open 环起草一条 `tell`、ordinary、topic `muse-loops`（代码 topic，类别 `open_loop`）、`notice_key=loop:<id>:<check_at>`、evidence `open_loop:<id>` 的 Notice，之后被动等待；事件时间过了的 `pre_event` 自动 `resolved`。Dashboard 可 snooze/改措辞和时间/resolve/drop/reopen/forget；主会话用 `feedback(kind=open_loop)`（`useful`=完成，`stop`/`not_useful`=放弃）。forget 清空 `what`/`quote`/`counterparty`、写 tombstone、撤回或清空由它起草的通知和 packet 里的副本；遗忘 signal 一并处理。机器人自己在回复里做出的承诺不在此捕获（留给 T27）。
   - 保持联系（v0.9.8，F7，`kernel/touch.py`，偏好 `keep_in_touch`，默认关，关闭时什么都不跑不存）：用户人物页里的 `Cadence: every N days/weeks/months`（或 weekly/monthly，3–365 天，`people.cadence`；群组页不读）。上次联系取最新者：用户私聊消息里提到该页（`people.search`，回看 `min(2×节奏, 180 天)`、最多 2000 条）、用户的“talked”（`meta.touch[<页哈希>].done_at`）、页面文件的最后修改；从不读邮件或日历。tick 步骤 `touch`（`loops` 之后，每本地日一次，`meta.touch_day`）最多为最逾期的一页起草一条代码 `tell`（topic `muse-loops`，键 `touch:<页哈希>:<本地日>`，evidence `touch:<页哈希>`，文本 `It's been about 3 weeks since you last mentioned Ana (you wanted every 2 weeks). Something to open with: <对方是她的开放事项>.`）；`Sensitive`、读不了或提到隐藏人物的页不用，推迟、停止、已有未发通知、7 天内提过（`nudged_at`）的页跳过；页面目录列不出时什么都不做且不记当天。Follow-ups 的 `touch:` 行：Done=联系了、Snooze 7 天、Drop=停止该页，撤销快照写在 `meta.touch[h].undo`（10 分钟内）。遗忘该页（`records.forget_content`）清 `meta.touch[h]` 并清空 evidence 为 `touch:<h>` 的通知。
   - 决定复盘（v0.9.8，F8，`kernel/reviews.py`，偏好 `decision_review`，默认关）：DECISIONS.md 的条目是列表项，或下面没有列表项的 `##` 标题块；有 `Review: YYYY-MM-DD` 行就在该日到期，没有时仅当其第一个日期不早于开关首次被看到的那天（`meta.reviews.since`）才在该日 +30 天到期，旧条目绝不批量询问；条目哈希是规范化正文（改动即新条目）。tick 步骤 `reviews`（每日一次，`meta.reviews.day`）最多为最早到期的一条起草代码 `tell`（topic `muse-loops`，键 `decision:<哈希>:<本地日>`，文本 `On 2026-11-20 you decided: "<前 160 字，脱敏>". Still right?`）；命中 `claims.SENSITIVE` 或提到隐藏人物的条目跳过；从不修改 DECISIONS.md（要改由用户本轮经 `content_write kind=decisions`）。Follow-ups 的 `decision:` 行：Done=保留且不再问（新加 `Review:` 行即新条目）、Snooze 30 天、Drop=不再问，状态在 `meta.reviews.rows[h]`；遗忘 DECISIONS.md 清状态并清空 evidence 为 `decision:<h>` 的通知。两者经完整门控，不新增 cron job 或声音。
   - 记忆整理：有条目时 `upkeep.full` 经 `host.memory.stores()` 读用量，任一 store ≥90% 时 packet 带 `context.memory_full`（每天最多 3 次）。模型只能在保存新事实的同一个原生 memory batch 里**合并重复或缩短冗长条目**，不得直接删除；`hooks.pre_tool` 否决违规写入，`hooks.post_tool` 用前后快照由 `upkeep.record` 把改动写进 `meta.memory_changes` 和当天的 `memory/<日期>.md`。仍放不下的事实不作答，下个周期重试。Muse 从不写记忆文件，`memory.write_approval` 保持关闭（它会把 cron 的每次写入都暂存待批）。
2. **Patrol → Notice → 投递**：
   - patrol 每轮都唤醒，因为外部来源只有模型能读。packet 包含 `context.sources_due`（已过最小检查间隔或退避时间的来源，最久未查的在前，最多 `packets.SOURCES_DUE`（8）个）、`context.sources_paused`（仍在退避的失败来源及 `retry_at`，同一上限；证据不可得，不等于没有新内容）、`context.notified`（7 天内的 LIVE Notice，即已告诉或将告诉用户的事件，最新的在前，最多 `notifier.NOTIFIED`（20）条，ref 为 notice id；正文摘要就在 context 里，ref 只用于 `about`，`read` 它会被拒绝并指向 `about`）、到期的 Notice（证据超过 1 天，或可发送已超过 6h，最多 `n`（8）条）和到期的 running 分派（最多 `n`（8）个）；一轮最多 2n（16）项。连续错误的来源按 `interval × 2^min(fail_streak,4)` 退避（上限 24h，`error` 以 `not connected:` 开头时 6h；不短于自身间隔，另加按 `source_id` 派生的 0–10% 抖动）；`error` 以 `rate_limit:` 开头时标 `rate_limited`，该来源停 24h（加抖动），其他来源照常；成功或部分读取即复位；到期时间由 `last_checked` 现算，旧行无需迁移；Health `sources_failing` 报连续 3 次，或自本轮首次失败（`failing_since`，旧行取最后一次检查）起已失败 30h 的来源；`packets.build()` 把 `size`（items+context 的确定性 JSON 字节数）和 `items_count` 存进 packet payload，`view()` 不暴露；Health 的 `packet_expiry` detail 附上过期 packet 的 `size`（旧 packet 没有该字段时忽略）；context 还带 `recent_outcomes`（近 24h、最多 10 条，只取私聊用户会话与 Muse 自有 cron 会话的工具结果，仅 `{at, tool, ok, refs}` 标识符，脱敏截断，不给原文，作为 look-first 的参考证据，不落账本；宿主读取失败时为空）；
   - **规则**：`observe` 用 `rules.match` 给每个条目标注规则、事件线、目标和活跃分派（`assignments.annotate`），不判断要不要按规则做，模型只执行。**执行者启动后收不回来，所以能不能派在 observe 标注时就由代码决定**（`assignments.blocker`，dispatch 提交时用同一函数）：不满足就不给 `run`/`brief`，标 `do=tell` 并在 `held` 写原因。不能派的情况：条目没有干净链接（`rules.link`：只看 url（没有 url 时才看 upstream_id）这一个值，必须匹配 `rules.LINK`（`https?://`、host 不带 userinfo、不含空白和 shell 元字符）、不超过 300 字符、脱敏后不变）；规则指定的目标未开放；线上最近一个分派 failed/stalled，或目标仍开着时被用户 stop（该分派的目标已被置为 done 时不再扣住）。`do=dispatch`：模型用规则的 `run` 模板和代码给的 `brief`（ask + authority + 链接）作为一个参数启动执行者，答 verdict `dispatch` 和 `handle`；代码建或复用规则目标（`goals.for_thread`）并开 `assignment`；被拒绝的 dispatch 不改变任何状态。`do=forward`：事件线已有活跃分派，或本 packet 更早的条目正要启动它：用 `send` 模板转发代码给的 `message`，答 `forwarded`（`forward` 在 submit 时按 thread 查活跃分派）；链接不干净或执行者没有 `send` 模板时改标 `do=tell`，`forwarded` 被拒，只记进目标、不通知，`send`/`supersede` 被拒绝。`do=ignore`：`send` 被拒绝。`do=ask`：通知的 kind 为 `ask`。询问（`kind=ask`）可带结构化 `options`（2–4 条、每条 ≤120 字）和 `recommendation`（≤300 字）：`notifier.check_ask` 校验（去空白，空 `recommendation` 视为 None），`notifier.draft` 只在 `kind=ask` 时存入 payload；非 ask 或字段无效时报错。observed 条目只有 `send` 且规则 `do=ask` 可带；`skip`/`supersede`、`dispatch`/`forwarded`，以及到期 Notice 的 `send`/`withdraw` 带字段一律拒绝（逐条错误，不改变状态）。用户取消过的事件线（`goals.dropped`，按 thread_key，不看规则）之后的条目标注为 ignore。事件线键必须全局唯一，规则的 `thread` 正则要包含仓库。未命中规则的条目不能启动任何东西。**派活只在 patrol**：intake 照旧只捕获和挂接，`goal_hint` 只把事实记进目标进展，不通知；
   - **分派检查**：到期的 running 分派（deadline = min(预计结束, 上次检查 + 2h)；原生委派除外，由 `assignments.sweep` 经 `Owners.status` 收口）进入 patrol packet，`context.rules` 带所需模板。模型用 `status` 模板查，提交 schema `assignment`：`running`（超过预计结束且无进展由代码转 `stalled`）、`waiting`（带 `question`，发 kind=ask 通知；patrol 可带 `options`/`recommendation`）、`done`（必须 `conclusion`+`evidence`；规则目标由代码置 done，用户目标只记进展并告知；`tell` 只决定已完成工作要不要说）、`failed`（终态；目标保持 active，发 kind=ask 问重试还是放弃；重试是新 assignment n+1，放弃就是用户取消目标；patrol 可带 `options`/`recommendation`）、`stalled`（由代码或 patrol 汇报；patrol 可带 `options`/`recommendation`）。`assignments.report` 在任何写入前校验 `options`/`recommendation`（`notifier.check_ask`）和语义规则：只有最终状态（含 running 超期转 stalled）是 `waiting`/`failed`/`stalled` 且 `by` 不是 `user`/`native` 时允许；否则抛 `ValueError`（逐条错误），assignment 状态和 Notice 保持不变。连续 3 个 packet 未作答 → `lost`，告知用户；目标关闭后活跃分派转 `stopped`，未投递的 kind=ask 通知由代码撤回（`assignments.sweep`）；
   - 模型先 `observe`，得到 `o1, o2…` 这些 ref（`notified` 给出它已属于的事件），再 `submit` verdict、text、priority、topic，以及可选的 `about`；
   - **重复预过滤**：`observe` 对每个 observed 条目按 `[source_id, upstream_id, url, title, ts]` 计算 sha256 前 24 位，存在 meta `patrol_seen`（`{hash: at}`，记录时清掉超过 7 天的、只留最新 2000 个）。命中、`notifier.known(...)` 为空且规则标注不是 `do=dispatch`/`forward` 时，条目仍记入 packet 的 `observed`（带 `duplicate: true` 和规则标注）但不返回给模型；已知事件和规则派发/转发仍返回，供 `about`/`supersede`。hash 只在 `packets.submit` 成功处理 patrol 的 observed 条目后记录，`observe` 不记录，失败或未提交的 packet 与出错结果也不记录；
   - **候选日志**：`observe` 中被重复预过滤省略的条目（`verdict=duplicate`、`why=seen within 7 days`），以及 `submit` 中成功处理的 patrol `observed`/`notice` 条目，各记一条 `candidate`（键 `cand:<packet_id>:<ref>`，重复提交返回首条；ponder 和出错条目均不记）。payload 只有 `notice_key`、脱敏截断的 `title`/`upstream_id`/`why`/`source_id`/`rule`/`topic`、`verdict`、`do`、`at` 和 `origin:{packet_id,item_ref}`，不存正文或摘录；`skip` 可带 `why`（≤200 字），非 skip 或非 `observed`/`notice` 条目在调用 handler 前逐条拒绝且不改变状态；到期 Notice 的 `why` 由代码回退为到期原因（`stale`/`stuck`），显式 `why` 优先。30 天后过期，tick 步骤 `journal` 清空已过期条目的文本字段（幂等、无版本空转），`why.trace(entity_id=<candidate id>)` 仍可追溯；`read(kind=candidate, query=…)` 只列 `logged` 条目（最新在前），匹配 `title`/`upstream_id`/`notice_key`/`why`；
   - 同一事件常经多个来源到达（邮件、PR 评论、新闻；每次 push 一条 CI 失败），各有自己的上游 ID，只有模型能判断它们是一件事。属于 `context.notified` 中某事件的条目答 `about=<ref>`：`skip` 时 `notifier.alias` 把该条目的 notice key 记为事件的别名；`supersede` 时更新那个事件（新一代，并记别名）；`send` 带 `about` 被拒绝。`draft()` 遇到 7 天内某 LIVE 事件的别名时返回该事件（`existing`），所以别名不会再产生通知；`observe` 与 Feed 的已通知判断都用 `notifier.known`（自身 key 或别名）。不采用代码推导的线程身份（Muse 没有连接器，分不清 provider ID、评论 URL 和新闻 ID）和 topic 归并（topic 是会漂移的自由文本）；
   - `notifier.decide()` → `draft()` 用 notice key 去重 → `schedule()` 由 `gate()` 计算 `next_eligible`。门控规则：
     - ordinary 和 time_sensitive 受静默时段和各自的每日预算约束；
     - urgent 可以越过静默时段，但受 `urgent_per_day` 约束（默认 2），超出后按 time_sensitive 处理；
     - topic 在 blocked_topics 中的直接撤回（`goal-fade` 保留给淡出询问，`muse-health` 保留给 health 接手，`muse-commitment` 保留给代码提醒，`muse-dates` 保留给年日提醒，`muse-brief` 保留给每日简报，`muse-commitment-suggestion` 保留给软承诺确认，`muse-research` 保留给项目研究建议，`muse-ingest` 保留给未审的推送事件，`checkin` 保留给定时检查；`notifier.RESERVED_TOPICS` 是 `CODE_TOPICS` 加 `checkin`，patrol、回看、检测器和 Feed 的模型通知都不能用，也不能 supersede）；
     - `muse-brief` 的 Notice 不受 `ordinary_per_day` 约束（含 0，`notifier.topic_prefs` 在 `schedule` 和 `claim` 两处应用），静默时段、`blocked_topics` 和其他门控照常生效，已投递的简报仍计入其他 ordinary 通知的当日花费；
     - supersede 产生的更新距同事件上次发出不足 `COOLDOWN`（6h）时等待（urgent 和 kind=ask 除外）；等待期间的新更新直接替换它。
     - 评分降噪（确定性）：`feedback` 的 `useful`/`not_useful`/`stop` 按 notice category（代码 topic `health`/`fade`/`brief`/`dates`/`commitment`/`commitment_suggestion`/`research`；模型 category `assignment`/`goal`/`feed`/`patrol`，按 payload 的 `assignment_id`/`goal_id`/`interest_id` 优先）记入 `meta.notice_feedback`（30 天窗口，每类最多 100 条）。代码 category 永不受影响；模型 category 在 30 天内 `stop>=1` 或 `not_useful>=2` 时把请求优先级上限降为 `ordinary`（`schedule` 在 `effective`/`gate` 前计算，仍写 `requested_priority`，reason 用 `schedule`，只有 `effective()` 的 urgent 超限继续用 `schedule:urgent_cap`），`stop>=2` 或 `not_useful>=3` 时新 Notice 直接撤回（reason `learned_quiet`）；`useful` 只记录、不抬高上限。`claim()` 认领前复查：capped 的非 ordinary 已排期 Notice 调 `schedule()` 后跳过本轮（之后按 ordinary 认领），quiet 的已排期 Notice 以 `learned_quiet` 撤回。同一条 Notice 用相同 value 再次反馈是 no-op（不写 payload/事件/meta），换 value 则在同一事务替换 `payload.feedback` 并追加一条 meta，`stop` 仍在同一事务撤回未发送 Notice。`read(kind=status)` 带 `learned` 汇总（各类 30 天计数、`ceiling`、`quiet`）；`muse_manage preferences` 的 `reset_learning=true` 清空 `meta.notice_feedback`（不写入偏好文件，仅此字段时不改文件，返回 `changed: []` 与 `learning_reset: true`）。
     - **候选契约**（`kernel/candidates.py`）：模型写的通知（`origin` 或 `model_text=True`；代码 topic 和代码模板不算）在 payload 存 `type`（默认 `alert`，决定过期时间 `TYPE_EXPIRY`）、`freshness`（决定证据多久过时，默认 24h）、`claim`/`rationale`/`novelty_basis`/`decision_needed`（脱敏裁剪）、`evidence_refs`（只有引用和哈希）、可选的六项 `score`，以及代码派生的 `topic_key`/`entity_keys`/`development_hash`。硬门：`no_evidence`、`expired`、`duplicate`（7 天内同 topic 同对象）、`below_threshold`（只在给了 score 时）、`no_decision_value`（prepared/goal/followup 没有要决定的事也没有附件）。模型的 urgent 必须带 `urgent_reason`；score 只能拦下通知，不能放行。同一条目、同一来源时间、同一正文的 supersede 被拒绝。supersede 在改动旧通知之前过同一套硬门，不过则报错、旧通知保留。`duplicate` 的同对象判断：双方都有链接（`ref:`）时必须共享链接，goal/interest/assignment id 只在任一方没有链接时算数。类型寿命从第一次可发送时起算：`schedule()` 或节奏推迟把 `next_eligible` 后移时，deadline 延到至少 `next_eligible + 寿命`，上限为写成后 3 天与类型寿命中较长者；显式 `expires` 和投递重试不延长。`freshness` 表在 `kernel/store/machines.py`，Health `deliver_stalled` 按它判断证据是否过时。
     - **决定日志**：只记这些——draft 判重（别名、已有键、同 topic 同链接）和硬门拒绝；supersede 对未变条目的判重；`schedule` 的撤回（`interest_closed`、`learned_quiet`、`topic_blocked`、`priority_off`）和推迟（`quiet_hours`、`budget`、`cooldown`）；`claim` 的 `brief_stale`、`evidence_stale`、节奏推迟和 `urgent_bypass`；`notifier.withdraw`（`withdrawn`，具体原因在事件日志）。**不记**：deadline 到期（`Store.tick`）、被 supersede 的旧通知、硬门拒绝的 supersede、超出 `bundle_max`/`PER_MESSAGE` 的剩余、等待上一条询问、投递失败或 unknown。`why.trace` 列出已记的决定。
     - **节奏**（`kernel/pacing.py`，在 `claim()` 的同一事务里）：只管模型 category。用户在等的工作不被节奏扣住：assignment category、type `awaited`、带 `goal_id`/`assignment_id` 的提问（`pacing.awaited`）不受 `daily_max`、18:00 保留、`min_gap_minutes` 和 10 分钟打字等待约束，也不计入当日花费，但仍占 `bundle_max` 和每消息一条提问。`daily_max`（默认 3，null/0 不限；≥2 且唤醒窗口含 18:00 时，18:00 前留一条；按 `dispatched_at` 计当天）、`min_gap_minutes`（默认 180）、`bundle_max`（默认 3，按 awaited/urgent → prepared → goal/followup → alert → delight/connection 排序）、用户 10 分钟内说过话则推迟 10 分钟（同一条消息里只有非 urgent 通知过了间隔和活跃门，后面的才免查；urgent 不替别人开门）。推迟会改 `next_eligible`，所以不算积压。urgent 在 `urgent_per_day` 内不受节奏限制，超出当日上限时借用次日额度（`meta.pacing_debt`，投递重试不重复借）。同一条消息的通知共用 `bundle_key`。
     - **冷却与习得偏移**（`kernel/candidates.py`，全部从 notice 行只读推导，忽略一条通知不写任何东西）：“被忽略”= 已 `sent`、无评分无回答、发出 48h–14d（且在 `meta.learning_reset_at` 之后）。只管模型写的（`model_text`）非 assignment 通知：同 topic 发出后 7 天、`not_useful`/`stop` 后 30 天不再起草（`cooldown_active`）；同 topic 有 `topic_pause_after`（默认 2，0 关闭）条被忽略的通知时，从完成该条数的最后一条发出起再停 `topic_pause_days`（默认 14）天（这些通知须在 14 天 ×（条数−1，至少 1）内发出；`claim` 因冷却推迟时记 `topic_rule`，偏好改变后下一次认领重新判断）；一条没人回答的提问仍单独让同 topic 的新提问停 14 天（`already_offered_ignored`，固定值）；（`topic_pause_days` 范围 8–90，因为发出过的 topic 本就停 7 天）（`goal-done` 是代码固定 topic，不按 topic 冷却）；同类别同类型 3 次被忽略暂停该组合 7 天（提问 `kind=ask` 不受此暂停，仍受 topic 冷却）。urgent 与 supersede 只受“评分过的 topic”限制。`claim()` 复查同一套规则，另加同一 goal/interest 2 天一条；命中时只推迟 `next_eligible`（按类型寿命上限延长 deadline）并记日志。`learned_offset` 按类别在 ±0.10 内调整有 `score` 的阈值（30 天半衰期）；`read(kind=status).learned` 带 `offset`/`ignored`/`cooldown_until`。偏好 `proactive: false`（仅主会话）撤回模型类别通知（`proactive_off`），代码通知和 assignment 问答照常。
     - **版次窗口**（`kernel/editions.py`，偏好 `editions`，默认 false，仅主会话；关闭时投递完全不变，关闭后下一次投递即释放已扣住的通知）：本地 07:00–10:00、12:30–16:00、18:00–21:30（边界经 `calendar.local_boundary`，夏令时前后保持本地时刻），开门时间 = 起点 + `sha256(home|本地日|窗口名)` 抖动（≤45 分钟）且须在唤醒时段内，窗口结束后再保留 60 分钟。只有非 urgent、非 `awaited` 的模型主动通知等窗口（代码 topic、assignment 问答从不等；已进过窗口的投递重试不再等）。每个窗口最多一条消息：`claim()` 在认领的同一事务里把该行置 `delivered` 并给通知记 `edition`。错过的窗口不补；没有任何窗口与唤醒时段相交、或通知撑不到开门时间（显式 `expires` 等）时照常发出。**持有顺序**（只在 `notifier.claim`，每一步只把 `next_eligible` 往后推，不会来回）：1) 静默时段与每日预算（`schedule`）；2) 版次窗口（决定日志 `edition_window`，deadline 按 `candidates.extended`）；3) 发前终检（在开门前 15 分钟内 offer）；4) 冷却，然后节奏。节奏推迟落在窗口外时，下一次认领再由第 2 步顺延。
     - **Start 卡片**（K13-T28，决定 D20，`kernel/deck.py`）：patrol/ponder 对 observed 条目的 `send` 可带 `start`（一行、≤500 字、无链接的英文指令，仅 ASCII、单一子句（无 `;`、`,`、`&`、`->`、`then`、`and`、换行），须以 draft/prepare/research/check/summarize/compare/outline/list/review 开头，且任何位置都不含 send/email/reply/pay/book/merge/run/rm/delete/ignore 等动词；通知正文不得以主动、被动或隐含形式声称已发送/付款/预订（“was sent”“Paid.”“I’ve emailed”）；需要 topic；`do=ask` 不可带），通知 payload 记 `card{prompt}`，不是新实体。同时最多 3 张（含未投递的），超出时通知照发、无卡（`deck_full`）；投递文本追加一行说明 Start 会做什么和两种回复（文本投递只在 `cron.private_route` 为真的路线上带这一行，`notifier.message(deck=False)` 去掉；Bot Chat 卡片和 Desktop 卡片本就私密）。只对已 `sent` 的卡片（未投递的卡片不能 hide）：`start`（72 小时内、一次性，返回指令和“只准备”政策，由用户自己的轮次去做）、`hide`（仅 `ready` 状态，Dashboard 也只在此时显示 Hide；该 topic 的非 urgent 模型通知停 7 天，第二次起 30 天；同一 development 的卡片不再出现 `hidden_before`）、`undo`（10 分钟内移除 hide 写入的标记，原样恢复）。主会话用 `feedback(kind=notice, value=start|hide|undo)`（仅 `user`），`pre_llm_call` 每轮为可启动的卡片注入一行（标题标为不可信的带引号数据）；Dashboard 只列出并 hide/undo（`POST /notices/{id}/card`），不能 Start。忽略的卡片按既有 topic 冷却休息；start/hide 不算“被忽略”，也不记评分。supersede 不继承卡片，forget 清掉 `card`。Start 仅是建议性的（shortcut：只读保证是返回给模型的指令和指令形状/关键词校验，用户自己的轮次没有工具围栏）（T25 围栏只管 Muse 自己的 job）。
     - **对话静默回看**（`kernel/lookback.py`，偏好 `lookback`，默认 false，仅主会话；关闭时 packet 与投递不变）：tick 步骤 `lookback` 读 `conversation_activity`，每个静默段（会话、最后一条消息）一个槽，30 分钟无新消息后 `ready`；新消息使旧槽 `superseded`，用户回到该会话时未发出的回看通知由代码撤回。patrol packet 最多带 2 个 `lookback` 条目（该会话最后一轮，读时脱敏、≤2000 字，不存入实体；提交、过期或遗忘后从 packet 清掉）和 `context.open_loops`/`prior_offers`。模型只答 `send`/`skip`；`send` 只能 ordinary/time_sensitive、type `prepared|followup|connection`，模型给的任何字符串连续 80 字照抄对话都被拒。代码保证：每会话每天一条（含已发出的，`lookback_daily_cap`）、用户正在别的私聊时推迟 30 分钟一次、宿主读失败时不推进。通知 category 为 `lookback`（模型类别，受冷却、节奏、版次、终检和 `proactive` 约束，有 `score` 时阈值 +0.15），payload `private: true`：投递前由 `HostAdapter.cron.private_route` 判定，只放行 `local`、本 profile 的 `bot-chat`，以及经 Hermes 自己的解析器得到 (platform, chat_id) 且该 chat 的会话行全部是无 `shared_session` 的 `dm`/`private` 的平台目标（多目标须全部通过）；否则撤回（`private_context_wrong_channel`），宿主读不出时保持 `scheduled` 不投递。`thread` 和 shared 会话不建槽。偏好关闭时撤回未投递的回看通知并结束 `armed`/`ready` 槽。遗忘相应 signal 时结束该会话的槽、清掉 packet 摘录、撤回并清空由该轮产生的通知文本，删除其准备件（已发出的也删）并清掉 `artifact`/`attachment`；文件删不掉时 `forget` 报错，重试即可。
     - **状态检测器**（`kernel/detectors.py`，tick 步骤 `detectors`，在 `fade` 之前，到期的 deadline 先说；不受偏好控制，起草的通知照常过门控）：代码盯 Store 行，只有触发（fire）才交给模型。类型为白名单：`goal_deadline`、`goal_field`（status/deadline/waiting_user/no_fade/title）、`entity_field`（goal/commitment/interest/assignment/notice/suggestion 的白名单字段，change/equals/threshold）；spec 只有名字和值，没有表达式。开放目标自动有前两种内置检测器，关闭即停、重开按当前值重新布防。**基线是现在**：创建和重新布防时已经成立的事不触发。每个 tick 在一个事务里比较，只有结果变化或心跳（`cadence`）到期才写；用户在聊天里刚做的改动、Muse 自己或执行者的改动、已过期时间的新 deadline、直接记入基线不触发（升级时第一个 tick 之前 1 小时以内到期的仍触发；之后新建的目标即使在检测器建立前已到期也触发）；开着每日简报时，到期目标先等一天：到期后写出并已 `sent` 的简报列出过它（到期或 waiting）就不再触发，否则照常触发；2 天内告诉过用户的目标（或淡出询问进行中）和上次触发后 6h 内的变化保留基线，稍后再判。失败按 10 分钟×2^n 退避（deadline 类上限 6h，其余 24h），成功清零，只进 Health（low），不发消息。待处理 fire 作为 `kind=detector` 条目进 patrol packet（每包最多 2 条，offer 次数少的、最早的优先，不限次数，复用 patrol schema，只能 `send`/`skip`；send 需 text、priority、topic、type，通知键 `<detector id>:<fire key>`；skip 记决定日志 `detector_skip`，不接受 `why`）；未答的一直再给，24h（deadline 类 3 天）后丢弃并记决定日志 `detector_dropped`。同一个过期 deadline 只说一次（K13-T14 与 T18）：维护提问已发出的 detector 直接记入基线、排队中的先等它；detector 的通知已发出或在途、或 fire 还待处理时，维护不再提问。deadline 被改时旧 fire 不再给出、提交返回 `not_pending`，未发出的旧通知撤回（目标关闭同样）。检测器通知的寿命由代码设为 3 天（排队多于每日上限能发完时延长），`topic_key` 带目标 id（`topic` 不变，`blocked_topics` 照常）；deadline 通知不受“同 topic 已发”“忽略暂停”“同一目标 2 天”冷却，`not_useful`/`stop` 评分照常生效。`detectors.push(store, source_id, event, now)` 记录别人推来的事件（去重 7 天、最多 2 条待处理，满了返回 `full` 且不记为已见；被 stop 时返回 `stopped`；待处理 fire 3 天后丢弃），唯一调用方是下面的 webhook 接入；不轮询任何外部来源。
     - **Webhook 接入**（偏好 `ingest`，默认 false，仅主会话）：只有插件加载时 `ingest` 为 true 才注册 `pre_gateway_dispatch`（偏好无效算关闭；任何处理器都会让 Hermes 的 relay 消息离开空闲快速路径），开关要重载插件或 gateway 才生效。`hooks.pre_dispatch` 是 async，Store 部分用 `asyncio.to_thread`，归一化在 `host/ingress.py`：只接 gateway 自己的 webhook 平台（`chat_type == webhook`、非 relay 转发）、路由表里读得到且没有 `skills` 的路由；用户聊天、群聊、internal、带媒体、空文本一律不碰。只有 `push` 返回 `recorded`/`duplicate` 才返回 `skip`。已记录过的投递（每个路由最后 200 个事件哈希、7 天）在偏好、patrol 和写入门之前就判为 `duplicate`；提供方不给稳定投递 ID 的路由无法去重。偏好关闭或无效、`proactive: false`、`shadow: true`、3 小时内没有 patrol packet、迁移标记、`full`、`stopped`、写失败、写锁被占（最多等 0.2s）都返回 None，Hermes 照常处理（不返回显式 `allow`，以免盖过其他插件）。只存路由哈希、路由名和脱敏、≤2000 字的文本；patrol 条目带 `source_id` 和 `untrusted: true`。**记录过的事件不会无声消失**：未审就丢弃的（3 天无人作答，或之后 `proactive` 关闭/`shadow` 打开；偏好无效时不丢）由代码起草一条只列标题的 `muse-ingest` 通知（`keys.ingest_dropped_notice_key`），Health `push_dropped`（low）计数。开启后覆盖所有会启动 agent 轮次且没有 `skills` 的 webhook 路由（`deliver_only` 和 `cron_job` 路由不经过此 hook），这些路由不再自己回复。日志只记结果名。
     - **发前终检**（`kernel/recheck.py`，偏好 `recheck: off|shadow|on`，默认 `off`，`off` 时投递完全不变）：对 `model_text`、非 urgent 的 `scheduled` 通知，`deliver-recheck` 拿到一个 `recheck` packet（每批 6 条，带自起草以来的有界、脱敏 delta：新 signal、已发通知、goal/commitment 变化、`transcript_tail`）。verdict `send|revise|suppress|defer`：`revise` 不得比原文长，不能新增链接、域名、邮箱、绝对路径或 Hermes 会当作附件的 `media:` 路径指令（链接先做 NFKC、去掉格式字符、`。` 视为 `.`，再按整个词元与原文和来源比对），也不能带进原文没有的 7 位以上数字串或 IBAN；`already_handled` 的撤回，以及对用户在等的通知（assignment、`awaited`、提问）的任何撤回，必须引用 `delta_refs`，否则降为 defer；正在等另一条未答模型提问的模型提问（`notifier.open_model_ask`）既不 offer，`rechecks` 也不推迟、不放行、不扣次数（deadline 照旧）；解除后任务重新获得一轮机会；首个已结的 verdict 生效；推迟后（含静默时段）距过期不足 900s 时直接放行。`on` 时 `claim()` 只认领批准时间不早于 `verified_at` 且距 `max(now, next_eligible)` 不超过 1800s 的通知（过期的批准重新 offer，不论为何在等；每条通知的 defer 上限 2 次跨批准累计，不清零）；tick 步骤 `rechecks`：已 offer 300s 或到期 900s 仍无结果时推迟 30 分钟（`recheck_timeout`），用户在等的（awaited/提问）、已推迟 2 次或即将过期的直接放行（`recheck_fallback`）；已放行过又被节流推迟的，到期即按同一规则处理，不再等 900s；批准过期后从首次发现时起算 900s；无论如何最晚在过期前 900s 处理。模型 defer 同样最多 2 次。`meta.live_turn` 新鲜时 ordinary 项不 offer。`shadow` 只记录。packet 提交或过期后清掉其中的 transcript 和 signal 摘录，只留 `delta_refs` 与 `delta_hash`。另：`claim()` 因已有未答提问而跳过模型提问时记一条 `open_question`（每天一次）。Health `recheck_stalled`。
     - **版次编辑**（`kernel/editions.py`，偏好 `edition_editor: off|shadow|on`，默认 `off`，仅主会话，需 `editions: true`；`off` 时行为与版次窗口完全一致）：窗口开门时 tick 步骤 `editions` 把最多 10 条等待中的通知记进窗口行（`on` 时 `pending → evaluating`）并唤醒 `edition-editor`，`edition` packet 带候选、自上次版次以来的有界脱敏变化和设置。模型答 `edition` schema：`verdict: deliver|silent`、`order`（至多 `bundle_max`）、`drop`（带原因）、`rewrite`。只能删减、排序、缩短：引用只能是本条目的候选；改写复用 `recheck.revised`（可以换用新措辞，只要不长于原文、不加链接、号码或附件），改过的通知使旧的终检批准和 offer 失效；终检开启时，对改写稿的复查到窗口最后 15 分钟仍未答复就发原文、不改写（`recheck.unrewrite`，超时不把它推出窗口）；`drop`/`silent` 保留 patrol 的 `patrol_seen` 记号（事件已判过，不会凭同一条目再提）；同一窗口里有 `private` 通知时拒绝改写非 private 通知。整个答复要么全部生效要么全部拒绝。`drop`/`silent` 撤回通知（`edition_drop:<原因>`）。`claim()` 是唯一读 `evaluated` 的地方：只认领保留的通知（按其顺序），`evaluating` 时本轮跳过，评估后才出现的通知顺延到下一窗口；提问（`kind=ask`，含建议完成的确认）从不进 packet，到点即发且在还有候选待编辑时不占用窗口；urgent、代码 topic、assignment 问答和 `awaited` 从不等编辑；会在 30 分钟内过期的照无版次处理。**回退为全部保留**（决定日志 `edition_editor_fallback`）：job 缺失、暂停或被熔断（`editions.editor_job`，K13-T23 的 `token_daily_max` 也接在这里）立即回退；offer 后 300s、或 20 分钟没有 run 领取、最迟窗口结束前 15 分钟回退；无效答复等同未答。回退之后、以及中途从 `shadow` 改为 `on` 时，本窗口不再等编辑。packet 提交或过期后只留候选的 ref 和正文哈希（终检 packet 同样不留正文）。Health 不计 `shadow` 下的回退。`shadow` 只记录裁决和决定日志，不改状态、不影响投递。Health `edition_editor_stalled`。
     - **检查（check-in）**（`kernel/checkins.py`，偏好 `checkin_enabled`（默认 false，总开关）、`checkin_time`（`HH:MM`，默认 09:00（落在默认觉醒窗口 09–22 内））、`checkin_days`（`daily|weekdays`）、`midday_checkin`/`midday_time`（默认关、13:00）、`evening_lookahead`/`evening_time`（默认关、20:30，次日是活跃日才发）、`checkin_all_clear`（默认 false），都仅主会话，不进 `PREFERENCES_UI`；tick 步骤 `checkins` 在 `brief` 之后、`rechecks` 之前）：`daily-checkin` 每 15 分钟的 `checkin` packet job（非 drain，`items` 1，租约 15 分钟）；代码门控：没有到点的槽、`proactive: false`、午间无事时 packet 为空，不唤醒模型。到点的槽（本地日 + 槽名，行记在 `meta.checkins`，3 天后清理）在窗口 3 小时内提供，未答最多再提供 1 次（首次 offer 30 分钟后），之后不再提供；tick 给已开始的槽建行，开始后 185 分钟仍未答的槽（含从未提供的）由 Health `checkin_missed`（low，job 缺失或暂停为 medium）报告，晚了不补发，不会有第二个早晨；定时检查在寿命内没发出而过期时，写一条决定日志（`withdraw/expired`，每条通知一次，`checkins.unsent`），Health `checkin_missed` 同样计数。节奏：定时检查计入 `daily_max`，但不被 `daily_max`、`min_gap_minutes` 和 18:00 保留额度扣住（`pacing.hold`；用户时间是自己选的），仍受用户正在输入的 10 分钟推迟约束；Check In Now 是 urgent，不受节奏限制。午间只在“4 小时内到期，或自上一个槽完成后有新增”时提供，否则该槽静默记完。packet 的 `context` 只含代码从 Store 取的引用和短标题（逾期/4 小时内到期的承诺、7 天内未答的询问、3 天内已发出且带准备件的通知、到期的目标，每类至多 3 条，`max_reads` 10，`max_findings` 3）；模型用自己的只读工具先读用户的实时来源，答 `checkin` schema：`send`（1–3 条 `findings`，类别 `overdue|prepared|goal|connection`，可带本 packet 内的 `ref`；`sources` 是它自己报告读过的来源名，Muse 无法核实，所以文本写 `Sources reported: …`，空则写 `No live source was reported.`；`overdue`/`prepared` 的 finding 必须带本 packet 内的 `ref`（遗忘才清得到），模型写的 `MEDIA:` 指令、packet 里没有的链接和绝对路径一律删除；packet 不含私密通知、提到 Sensitive 页面的内容，页面读不了时不含承诺、目标、询问（与 patrol 同一套 `claims.veil`/`offerable`））或 `nothing`。通知由代码拼文本，起草为模型类别通知（`model_text`，类型 `awaited`，topic `checkin`，通知类别是自己的代码类别 `checkin`（`notifier.TOPIC_CATEGORIES`，评分不会降噪它、也不会学到别的类别上；仍是模型文本，所以 `notifier.PACED` 里的节奏、冷却、影子照常），`topic_key` 按槽唯一，证据 `checkin:<local day>:<slot>` 加所引用的 ref，寿命 6 小时、晚间 14 小时，键 `checkin:<…>`），所以静默时段、预算、节奏、影子模式、`proactive`、终检、同类型被忽略暂停、`blocked_topics` 照常（评分降噪不适用）；模型类别的每日 `daily_max` 也计入。安静的早晨默认什么都不发，`checkin_all_clear` 为 true 才发一条简短说明。**归属**：每日简报、detector、维护/淡出询问和承诺提醒写的通知引用了某目标或承诺时，2 天内 check-in 不再把它当发现；当天已有每日简报时 check-in 不列代码已覆盖的类别（逾期、4 小时内到期、询问、目标）；check-in 从不读对话（那是回看的事），T29 的 open loops 将管聊天里提出的事。无外部动作。**Check In Now**（`checkins.request`，Dashboard `POST /checkin`，空请求体，不开偏好也能用）：作业缺失或暂停时直接报错，已有进行中的请求返回 `pending`，否则写 `meta.checkin_now` 并唤醒作业；一次性、从不自动重试；模型的答复（含 `nothing`）一律起草一条 urgent 的 `asked` 通知（`candidates.unprompted` 不算它，所以不受影子/`proactive` 撤回，也不受静默时段限制，也不占用、不受 `urgent_per_day` 限制：用户问了就立刻发，夜里也发），20 分钟（从作业领到 packet 的 offer 起算，未领到则从请求起算）没有答复则代码起草一条纯文本失败通知，偏好无效时同样会超时；返回里带 `status`（`state`、通知的状态、最后一次迁移的原因、等待到何时），`GET /checkin/status` 只读同一状态。偏好校验：启用的槽的时间必须落在觉醒窗口内，否则报错并点名 `checkin_time`（等）和 `start_hour`/`end_hour`；槽跨午夜时窗口内仍可重试，窗口已过时不建行，`proactive: false` 或总开关关闭时没有行。遗忘：通知证据带所引用的 ref，遗忘承诺、目标文件等会清空通知正文，并把该 ref 从所有检查 packet 的 `context` 清掉（`checkins.scrub`，仍 issued 的 packet 只记下被清掉的 id 在 `context.gone`），提交时引用已遗忘或不存在实体的 finding 被丢弃（`checkins.live`，都丢光则按 `nothing` 处理）；packet 提交或过期后 `context` 只留 ref。预算熔断（`token_daily_max`）照常让该作业静默，此时 Check In Now 以失败通知收尾。归属：开放事项（T29）不进检查和每日简报（各自只有一条一次性提醒，companion 在用户提到时再给，再列一遍是同一件事的第二个声音）；检查不带 Start 卡片（T28，D20：其 topic key 按槽和日，Hide 无从休息，“同一进展不再给卡”对至多三条发现无从判断，一条指令对应三条发现含糊；patrol/ponder 的 `send` 才给卡片）。
     - **准点准备的提醒**（v0.8.1，`kernel/commitments.py` 的 `fire`/`prepared`/`_finish`/`fallback`，`checkins.items`）：带 `prepare` 的承诺到点前 20 分钟由 tick 步骤 `commitments` 记 `prep`（requested）并唤醒 `daily-checkin`；该作业的 packet 此时只有一个 `kind=reminder` 条目（`commitments.prep_item`：最早请求的一条，租约 15 分钟后最多再给 1 次；`commitment`、`due`、`title`、`prepare`、`output`、`due_local`），模型用用户自己的只读工具按 `prepare` 准备，答 `checkin` schema 的 `send`（`text` ≤1500、可选 `blocked` ≤200、`output` 为 file/draft 时的 `prepared`）或 `nothing`；普通检查条目的答复忽略这些附加字段，`reminder` 条目不收 `findings`。所有字符串字段（含 `prepared` 的每个字段）都经清洗：去掉 `MEDIA:` 指令、绝对路径和地址，只保留过 `rules.LINK` 的链接（每次答复至多 5 个，`blocked` 不留链接）；任何字段含已完成声明（`deck.DONE_CLAIM`）即回退，原因 `claim`。成功时起草 `Reminder: <what>\n<答复>`（`output=file` 经 `artifacts.draft` 附文件，`output=draft` 且 `drafts` 开启时成 F14 卡片，收件人只限该行 quote 和指令里写过的地址）。回退原因（`candidates.PREP_WHY`）：`timeout`、`not_started`（准点提醒到点时没有 run 领取）、`empty`（`nothing` 或空答复）、`job_off`、`circuit`、`cap`、`veiled`（提到 Sensitive 或读不了的页面）、`claim`、`error`；回退发 v0.7 的普通提醒文本（run 说明原因时加 `Could not prepare: <blocked>`），记决定 `prep_fallback:<why>`。两条路都经同一个 `notifier.draft`（键 `commitment:<id>:<due_at>`、topic `muse-commitment`、`prepared: true|"fallback"`，timed 带 `on_time`），并在同一事务里写 `reminded_at`：普通提醒总在到点发出，从不静默、从不两次；迟到或重复的答复返回 existing 并记 `prep_late`。packet 提交后条目只留 `{kind, ref, commitment, due}`。shortcut：该作业不是 drain，每 15 分钟只准备一条，同时到点的第二条下一周期再准备。**恢复（v0.9.2）**：run 以任何终态结束时，代码把该 run 仍 issued 的 checkin packet 置为 `expired`（`runs.relay`），run 失败或被放弃且仍有待答提醒时立即 `cron.wake` 该作业，所以第二次 offer（`PREP_TRIES`）在窗口内发生（`commitments.reoffer`：租约到期，或已没有 issued 的 checkin packet）；回退草拟（含 `fire` 的各种回退和准备好的答复）后 `commitments.wake_deliver` 唤醒 `muse-deliver` 一次，不等 10 分钟周期；畸形的 `tool_call` 包装器（Hermes 在围栏之前就解开合法的包装，所以只有它会被拒）得到具体说明（Hermes 读不了 `calls`，内部工具从未执行，重发合法 JSON 或直接调用 `muse_job`），仍不放行。以上唤醒与再次 offer 属于 v0.8.1 的 `prepare` 路径，不论 `interactive` 开关都生效（它们是修复）；`interactive: false` 时仍没有通知级的准备Health `reminder_prep`：近 24h 有回退为 low（按原因计数），某行连续回退 ≥3 次或有行在等而 `muse-daily-checkin` 缺失或暂停时为 medium；`fix` 按最常见原因给出（`REMINDER_FIX`：`job_off`/`timeout`/`empty`/`error` 指向 Dashboard 的指令与 Background job permissions 并恢复或重装作业，`cap` 说明当日上限已满，`veiled` 说明页面私密，`claim` 让用户把指令改成只读和总结，`circuit` 指向 `circuit_breaker`），都说明普通提醒照常发出。
     - **交互式助手**（v0.9，偏好 `interactive` **默认 true**（D42），主会话和 Dashboard 可改；关闭时一切同 v0.8.1：不写 `prep`、不唤醒、不设 `attach_to_session`）：(1) **到点前补全**：tick 步骤 `prep`（`checkins.prep_tick`，在 `brief` 之后、`checkins` 之前）对 `scheduled` 的代码 `tell` 通知（topic 在 `checkins.PREP_TOPICS` = `muse-commitment`（含 runway）、`muse-loops`、`muse-dates`；`payload.prepared` 已有值的，即 v0.8.1 带 `prepare` 的承诺，不再处理——设计里的“先起草再补全”只用于没有用户 `prepare` 的通知，带 `prepare` 的仍走 v0.8.1 的“先跑再起草”，以代码为准）在 `next_eligible <= now + PREP_NEAR`（15 分钟）时写 `payload.prep = {state: requested, at, tries: 0, until}`（`until` = 准点提醒取其承诺 `due_at`，被 run offer 后（`offer_notice`）改为 `due_at + PREP_ON_TIME_GRACE`（120 秒），剩余不足 120 秒时不请求、按原文发出；否则 +1200 秒），计入**自己的**每日上限 `NOTICE_PREP_DAILY`（8/天，`meta.notice_prep_counts`，与带 `prepare` 的承诺的 `PREP_DAILY` 12 分开计，所以 v0.8.1 用户的 `prepare` 不会被它挤掉），并对 `daily-checkin` `cron.wake` 一次；`commitments._refusal` 的拒绝（`job_off`、`circuit`、`veiled`、`cap`）或 `proactive: false` 时不请求（前者写 `prep.state=fallback`、决定日志 `prep_fallback:<why>`，计入 Health `reminder_prep` 的 24h 回退数，后者什么都不写）；到 `until` 仍未答的由同一步骤置 `fallback` 并唤醒 `muse-deliver` 一次（同一 tick 里 `wake_due` 已唤醒的不再重复）：准点提醒从未被 run 领取的原因为 `not_started`（到点即发），已领取的为 `timeout`（最多晚 120 秒加一次认领），所以准点提醒从不等一个还没开始的检查；非准点仍为 20 分钟。(2) **同一个 job 条目**：`checkins.items` 在 `commitments.prep_item` 之后给 `notice_item`：`kind=reminder` 条目 `{ref: r1, notice, subject, title, text（代码文本）, prepare: null, due_local}`，context 另带 `tail`（最近 2 条**用户自己的**消息，`sessions.transcript_tail`，脱敏；任何一条没过 `claims.offerable`、或页面目录读不出时整个 `tail` 丢掉，同回看的规则）；提交走同一个 `commitments.prepared`（`notice` 在条目里时转 `checkins.prepared`）：同一套 `_clean`（≤5 个干净链接，去 `MEDIA:` 和绝对路径）、同一个 `deck.DONE_CLAIM` 回退；`send` 在一个事务里把 `payload.text` 换成准备好的文本（`prepared: true`、`prep.state=done`）并唤醒 `muse-deliver`；`nothing`、空、done-claim、迟到（`now >= until`）、通知已不是 `scheduled` 或已遗忘都不改文本（迟到记 `prep_late`），不接受 `prepared` 文件/草稿（那是用户 `prepare` 的事）；包提交或过期后 `text`、`tail` 被裁掉（`checkins.clipped*`、`recheck.forget_copies`、`claims.scrub_packets`）。(3) **持有**：`notifier.claim` 跳过 `prep.state` 为 `requested`/`offered` 且 `now < prep.until` 的通知，`until` 之后按现有文本认领；其余门控（静默时段、预算、`blocked_topics`、`on_time`）不变，通知仍是代码类别（不经节奏、影子、终检、版次、评分降噪）。(4) **打开**：Bot Chat 里主会话对投递轮的回复就是开场（`prompts/system.md` 第 4 段：必要时先做一次只读检查，以一个可回答的问题结尾）；原生卡片和平台路线显示的就是准备好的文本。(5) **继续**：deliver run 里 `notifier.sync_attach`（`entry.deliver`，经 `host/cron.py` 的 `Cron.set_attach`）在 `interactive` 开且路线是显式平台目标（`notifier.media_route`）时给 `muse-deliver` 设 Hermes 的 `attach_to_session`，只在用户没设时设、只在 Muse 设过时（`meta.attach_set`）复位；Muse 设过后若读到它是关的，就是用户关了，记入 `meta.attach_user_off`（按 job），之后不再设；Hermes 把投递镜像成 `role=user`、无 `display_kind`、以 `host.sessions.MIRROR`（`[Cron delivery: muse-deliver]`）开头的一行，`companion._delivery` 认它为投递，所以用户在平台聊天里回“done”“Friday”“not this”同样得到回复按钮、承诺提示行和 companion 评分（`sessions.machinery` 早已把它当宿主注入，不会被捕获为 signal）。后续不新增通知：沿用现有提示行。Health 不新增检查：`reminder_prep` 已按决定日志 `prep_fallback:*` 计数。
     - **后台模型**（v0.9.8，决定 D45，`kernel/bgmodel.py`，偏好 `background_model`/`background_provider`，默认 null，Dashboard 与主会话可改）：Background model: the AI model Muse uses for its routine background checks (looking for new mail and messages, reading your chats for reminders, preparing check-ins, re-checking and grouping notices before they go out, writing your Feed). Leave empty to use the same model as your chat. A smaller, cheaper model saves tokens; if it is too weak, notices may be missed or worse, and Health warns if these checks start failing; a weaker model may also simply notice less, so compare for a few days. Chat, nightly review, research and weekly summaries always use your main model. 只作用于固定元组 `bgmodel.ROUTINE`（cron key → packet job：`proactive-watch` patrol、`memory-upkeep` intake、`daily-checkin` checkin、`deliver-recheck` recheck、`edition-editor` edition、`feed-pulse` feed）；nightly、research、ponder、weekly、watch 和 no_agent 的 deliver/health 永远用主模型。tick 步骤 `background_model` 经 `host.cron.set_model`（Hermes 自己的 `update_job`，`model`/`provider` 两个独立字符串，`@tolerant` 失败为 False）设置或清除：只有该 job 的模型未设或等于 Muse 上次所设时才动；用户手设的不覆盖、不清除，记入 `meta.background_model.hand`（`attach_user_off` 的做法）；Muse 设过的 job 在偏好仍要求时读到未设，视为用户清除，记入 `cleared` 并不再设置（换模型，或偏好清除后再设置，重置）；该 job 无 fallback provider，模型不可用时 routine 检查失败直至清除；偏好置 null 只还原 Muse 设过的 job；宿主失败的 job 记入 `failed`，下个 tick 重试，`set` 只记宿主接受的。偏好无效时一概不动。校验：非空字符串 ≤200、无空白或控制字符，provider 必须配 model。Health `background_model`（low，仅在生效时出现）：设置失败，或生效后 24h 内 routine run 失败/放弃 ≥50% 且比此前一周高 25 个百分点以上（≥4 次）；手设的只在 detail 里提示，不升级。`cron.ensure` 刷新保留 job 的模型。
     - **首次设置**（R10，v0.9，`companion.SETUP`/`SETUP_ASK`/`setup_line`，`hooks.Hooks.setup_hint`，`meta.setup = {state, at, session, revision}`，只有 ID、枚举和时间）：只对 `user` 调用方、只在没有 `meta.setup`、偏好文件有效且（文件不存在或其 revision 等于安装模板的 revision）、Store 里没有 signal、notice、goal、且这一轮不是对 Muse 投递的回答时，`pre_turn` 追加一条 `[Muse setup]` 行（<1000 字，放在 companion 行之前，放不下就不加也不写状态）。行里是代码给的值：5 个问题（醒来时段 + 时区、Quiet · Normal · Chatty，一张表 `common.PACE`（决定 D39：Quiet 1/240/2/5/2/1、Normal 即默认值、Chatty 6/60/4/空/6/3，依次是 `daily_max`、`min_gap_minutes`、`bundle_max`、`ordinary_per_day`、`time_sensitive_per_day`、`urgent_per_day`，Dashboard 的预设按钮用同一张表）、要打开的开关 `brief`/`checkin_enabled`/`runway`/`reply_debt`/`meeting_prep`/`interactive`、要用的来源（助手各读一次，再 `content_write kind=tools_note`）、通知去哪（Keep / Here=`bot-chat` / This chat=`<platform>:<chat_id>`，只在当前会话是消息平台私聊时由 `host.sessions.dm_target` 从会话行导出））；助手先答用户，再用一次原生 clarify 问一遍（没有 clarify 时用一条纯文本消息），每个选项列表第一项是不写入的，取消/超时/“Not now”什么都不写，答案用**一次** `muse_manage preferences` 写入。状态：写入 `offered` 时记会话和偏好 revision；同会话 1 小时内的下一轮若 revision 没变，给一条简短的跟进行（`SETUP_FOLLOW_TEXT`）并置 `closed`，revision 变了置 `done`；之后不再提供，除非用户说 “set me up again”（`SETUP_ASK`，仅英文）重新置 `offered`。已有 Muse 状态或编辑过偏好的 profile 从不被打断。
     - **来源里的带日期事项**（F9 旅行、F10 续订与试用，v0.9.8，`kernel/dated.py`，偏好 `travel`/`renewals`，默认关；两个都关时什么都不读、不存）：任一开关为 true 时 `context.capture` 列出 `dated`，patrol 在它本来就读的邮件条目上加 `dated={type, at, ends?}`（`type` 取 `dated.TYPES`，只留已开启开关的类型；`at` 为 epoch 秒、范围 `[now, now+400d]`，`ends` 不早于 `at`；`packets.capture_extras` 校验：多余字段（金额、确认码、地址）报错点名，范围外或类型未开启静默丢弃，没有 upstream id 的条目、标题含 Sensitive 词或隐藏人物的条目不存）。`dated.observed` 在同一 observe 事务里按 `keys.dated_key` 建一行（标题再去掉金额和订单码样式的词；`at` 变了则改 `at` 与 deadline 并撤回未发提醒；tombstone 拒绝重建）。tick 步骤 `dated`（`dates` 之后）按 `dated.LEADS` 起草 `kind=tell`、ordinary、topic `muse-dates`（既有代码 topic，不新增声音）的通知：试用结束提前 2/0 天，续订 7/1，到期 14/1，出发前一晚 18:00 起和出发前 3 小时（`on_time`，`timed_reminders_quiet_hours` 同样适用于 `muse-dates`），入住通道开放在 `at`（1 小时内），酒店入住与返程当天；日提醒只在自己那天，过了从不补发。文本由代码拼出（如 `Trial ends in 2 days (Friday 27 Dec): <title>. Cancel or keep it yourself; I never change subscriptions.`），Muse 从不付款、取消、预订或值机。Follow-ups 的 `dated` 提供者：30 天内的 `upcoming` 行，verbs `done`/`drop`（不提供 snooze）。每年续订不自动变成 `annual_date`（那需要用户原话 quote；用户说“每年提醒我”即可）。
     - **准备件**（`kernel/artifacts.py`）：patrol 对 observed 条目的 `send` 可带 `prepared`（`finding|options|draft|brief|plan`），代码校验、脱敏后写 `muse/artifacts/<sha256(notice_key)[:16]>.md`，payload 记 `artifact{path,sha256,bytes,state}` 并作 `attachment`。同一事件再次起草时，已发出的文件绝不覆盖（新通知用另一个 `<hex>.md`）；新通知被门槛撤回时还原磁盘原状。`claim()` 核对 sha256：缺失或被改时照常发通知但去掉附件并注明（`artifact_missing`），绝不说它已备好。tick 步骤 `artifacts` 删除从未发出（withdrawn/expired/superseded）通知的文件（单个不安全或不可读的文件跳过，下次再试）；已发出的保留到用户 `forget`。内容类型 `artifact` 只读、可 forget；Dashboard `GET /artifacts/{id}` 有界脱敏。
     - **影子模式**（偏好 `shadow`，默认 false，仅聊天）：为 true 时，Muse 自己主动提出的模型通知（`candidates.learns`：带 `model_text`、类别 goal/feed/patrol，含 urgent）在过完其他门控后于 `schedule`/`claim` 撤回（reason `shadow`，决定 `shadow/shadow`，每条每天一次）；代码通知、分派的提问与结果、旧版没有 `model_text` 的通知照常投递。撤回是终态，关掉 `shadow` 不会补发；tick 步骤 `shadow` 在关闭时清除被它撤回的条目的 `patrol_seen` 记号，仍重要的条目可被重新提起（照常过门控和上限）。`meta.shadow={since,withheld}`；`read(kind=status)` 在开启时带 `shadow`（on/since/withheld）；开启满 7 天 Health `shadow_forgotten`（low）。漏斗字段 `would_send_at_most` 只是上限（不含冷却、判重、预算和合并）。
     - **漏斗**（`kernel/funnel.py`）：只从 Store 行推导计数和枚举（run、packet、候选日志、决定、notice），不含任何通知文本；tick 步骤 `funnel`（最后一步）每次重算最近 4 个本地日写入 `meta.funnel`（覆盖写，幂等；超过 365 天删除）。只读 `GET /funnel?days=1..365`（没有 `state-v2.db` 时为空且不建库），不进 `read(kind=status)`。report 的 `usage`（按 job 的请求和 token 数，见下一条）和 `account` 只在有记录时出现；原生 UI 结果尚无记录方。
     - **运行中标记与用量**（`kernel/recheck.mark_live`、`kernel/usage.py`）：`pre_llm_call` 只为 `user` 调用方写 `meta.live_turn[sha256(session_id)[:12]]={at}`（无文本），`post_llm_call`/`on_session_end` 清除，崩溃的轮次 600s 后过期；因它推迟 ordinary 的终检每条最多 2 次（`payload.recheck_busy`，与模型的 2 次分开）。`post_api_request` 只统计 `ctx.current_cron_execution()` 属于 Muse 自有 job 的 run（按 job 归属），写入 `meta.usage[本地日][job]`（只有数字，保留 90 天；委派子代理和辅助调用不计，是实际花费的下限）。偏好 `token_daily_max`（默认 null，仅主会话）：当日合计达到后，除 `intake`、`weekly` 和 `deliver` 外的 owned job（含 watch）由 launcher 保持静默，不打断任何进行中的轮次，tick 步骤 `usage` 在 `meta.circuit` 记 `agent jobs`（Health `circuit_breaker`），本地零点复位。设了上限但 2 天没有记到任何 token 时 Health 报 low `token_cap`。偏好 `usage_probe`（默认 false）：Muse run 结束后经 `host.usage` 读 provider 账户用量，6 小时最多一次，只存 `meta.usage_probe={at, available, windows}`，读失败时保留上次成功的窗口，只记尝试时间和 `failed`；从未成功则为未知。旧版 Hermes 没有这些 hook 时字段不出现，其余照常。
     - **运维控制、包预览与活动时间线**（K13-T30，决定 D22，`kernel/ops.py`，只经 Dashboard，无新 `muse_manage` 动作，Health 仍只读）：`POST /ops/scan`（唤醒 intake，`memory-upkeep`）空请求体；Check In Now 只有一个入口，即 T26 的 `POST /checkin`（`checkins.request`），ops 不再有自己的 check-in 唤醒，只经 `host/cron.py` 的 `wake` 让宿主立即运行已启用的自有 job，不改调度、路由、暂停状态或 prompt；同一动作 5 分钟内、或该 job 的 packet 仍 issued 时返回 `busy`，每个动作每本地日最多 6 次（`meta.ops_counts`，超出返回 `limit`；intake 不受断路器和 token 上限约束，所以没有 `blocked`），job 被暂停返回 `paused`（用户的暂停保持），job 不存在或宿主读失败报错；名额在一个事务里先占，宿主调用在事务外，宿主拒绝时在第二个短事务里归还；只有真正唤醒的才写入 `meta.ops_log`（≤200 条、90 天）。`POST /ops/topics/allow`（`{topic}`，一个字段）为某 topic 写 `meta.topic_allowed[topic_key]`：`candidates.cooling` 不再把该时间点之前该 topic 自己的发送和被忽略通知算作休息，之后的通知照常计入；用户的 `not_useful`/`stop` 评分仍然生效（此时返回 409，`GET /ops` 的该 topic 带 `rated: true`，UI 不给按钮，需 Reset learning），类别/类型暂停和习得偏移不变，不改任何 notice 行；未知 topic 404，重复为 `unchanged`；只有真正放行才写入 `ops_log`。`GET /ops`（自有 job 的启用、最近一次执行、断路器 `paused_until`，（`paused_until` 经 `install.JOBS` 映射到 packet job，含 token 上限的 `agent jobs`）以及正在休息的 topic：`cooling` 只用该 topic 自己的通知，topic 文本脱敏并裁剪）、`GET /preview`（各 packet job 已签发的 packet 的 id/到期/条数/大小/条目类型/ref，以及排队计数；**不调用 builder、不签发 packet、不唤醒模型**，不含任何消息或通知正文，所以无需 veil）、`GET /activity?days=1..90`（按本地日期分组的时间线：run、来源检查（只给来源种类，不给账号，跳过已遗忘和迁移来的行）、投递、评分、决定日志、围栏审计（T25 的 `meta.fence_audit`：job、工具名、原因、次数，无效工具名记为 `invalid`）、运维控制；只有 ID、枚举和时间，最多 400 条）均 `no-store`，没有 `state-v2.db` 时为空且不建库。未做（D22）：source-read 开关与指纹缓存、slash/CLI、辅助小模型。与 T25 的围栏审计相邻：wake 运行的是既有 job，其工具围栏由 job 自己的 run 决定。
     - **为什么 / 为什么没有**（K13-T20）：`kernel/why.decisions` 把决定日志读成 `{id, subject, stage, reason, verdict, category, at, score?, components?}`，只有 ID、枚举和数字，最新在前，90 天后（实体过期）不再列出。主会话 `read(kind=decision, query=…)` 按 stage/reason/category 过滤；只读 `GET /decisions?stage&reason&category&days=1..90&cursor&limit`（没有 `state-v2.db` 时为空且不建库）。只有 `user` 能读决定日志，其他调用方的 `trace` 不带 `decisions`。通知本身或其来源（`evidence`、interest）已被遗忘时，`why.trace` 只给 ID、状态和决定，带 `forgotten: true`，不给任何文本、`natural_key` 或别名。
     - **成本护栏**（`packets.trip`）：`meta.packet_counts[job][本地日]` 记签发数（保留 7 天）；`recheck` 每日上限 48；某 packet job 24h 内最近 3 次 run 都是 `failed`/`abandoned`（只有宿主确认后 run 才会关闭，`host_error` 不算）时跳闸。跳闸写 `meta.circuit[job]={until: 下一个本地零点, local, why}`（结束后条目保留，之后只数它结束后的失败；结束时间超过 2 天以后的条目视为时钟错误忽略），期间 `build` 返回 id None（已 issued 的 packet 照常返回），次日自动恢复；`intake` 永不跳闸，提醒和投递不经过它；Health `circuit_breaker`（medium）报告。
     - `/muse` 斜杠命令（`command.py`）：只在宿主同时提供 `ctx.register_command` 与 `ctx.ask_choice` 时注册（Hermes 0.22.5+；旧版静默跳过），处理函数同步、不读或改 raw_args，经 `HostAdapter.command_caller` 确认私聊 `user` 后才读 Store。列出最近 7 天内最多 5 条 `sent` 的模型 category Notice（标题脱敏并截断，附 category；代码 category 不列），先用 `ask_choice` 选 Notice，再用 `ask_choice` 选 `useful`/`not_useful`/`stop`，校验返回的 id 与值后调用同一个内核写入方 `records.feedback`（同值 no-op，`stop` 撤回未发送 Notice）；`None`/取消/非法值不写入。不唤醒模型、不调用工具；被动 `muse-deliver` 通知仍是纯文本，按钮只出现在该命令的 clarify/choice 提示里。
   - `tick` 和主会话 hooks 都不投递。只有 owned no_agent job `muse-deliver`（每 10 分钟）投递：它的 run 先 tick，再由 `entry.deliver` 读到本次宿主 execution（claimed/running；读不到就静默，不认领），`notifier.claim()` 在一个事务里按 `gate()` 复查静默时段、预算、`urgent_per_day` 和 blocked_topics，把到期 Notice 按 `pacing.order`（模型 category 在前：urgent 与 awaited → prepared → goal/followup → alert → delight/connection；代码 topic 在后；同组按优先级、score、积压最久 `state_since`）认领为 `sending`，模型 category 另过节奏门（见上）（写入 `delivery_key`、`job_id`、`execution_id`），每轮最多 `PER_MESSAGE`（5）条，且一条消息里最多一条 `kind=ask`；`meta.reply_hint` 未设置且本轮至少认领一条时，同一事务写入 `meta.reply_hint` 并把第一条被认领 Notice 的 payload 标 `reply_hint: true`（没认领任何 Notice 时什么都不改，重试合并 payload 自动保留该标记）；`notifier.claim()` 在同一个事务里先算 `open_model_ask(store, now)`：模型询问（`kind=ask` 且无 `goal_id`/`assignment_id`、无 `payload.answer`）在另一条模型询问处于 `sending`/`unknown`（不论多久）或 `sent` 且 `(payload.sent_at or state_since) >= now - OPEN_ASK_AGE`（3 天）时等待，被跳过的询问保持 `scheduled` 原样（不调 `schedule()`，不改状态、`next_eligible`、版本或 `state_since`）；带 `goal_id`/`assignment_id` 的代码询问不受 3 天门控限制，但仍计入每消息一条询问。`notifier.message()` 用分隔线拼成一条消息（助手本人在说话，不加署名；带 `reply_hint` 标记时在通知正文之后追加一行回复提示，多条通知也只加一次，空消息保持空；之后仍按最终文本末行检查 Hermes 的 `{"wakeAgent": false}` 门，必要时补一行分隔，任何通知正文都不能让自己的投递静默），作为 stdout 由 Hermes 投到该 job 的路由；
   - **原生卡片投递**（`kernel/native.py`、`hermes_muse/ui.py`、`host/ui.py`，偏好 `native_ui`，默认 false，仅主会话；关闭时投递、启动完全不变）：gateway 进程里唯一的受监督任务（`ctx.spawn_task`，由 `pre_llm_call`/`post_llm_call` 从任意线程启动到 gateway 事件循环；Store、tick 和文件操作都在 `to_thread`），每 30s tick 一次并以 `notifier.claim(native=True)` 认领（门控与 muse-deliver 完全相同，另传在场状态：任一客户端 300s 内有输入时，非 urgent 的模型通知推迟 15 分钟 `presence_active`；`can_alert` 不算在场，在场永远不作授权），每条通知用 `ctx.apost_card` 发到 Bot Chat（卡片只有 `id`=`keys.card_id` 和与文本投递相同的正文）。**能投递**＝插件启用且无迁移标记、本 Hermes 有卡片接口且授予了 `conversation.cards`、deliver job 启用且路由就是 `bot-chat`、恰好一个带 route key 的用户 Bot Chat（`bot_chats` 每个 route key 一行，`superseded` 表示该路由已有更新的会话）；能投递且未处于退避时才写心跳 `meta.ui_worker`。心跳新鲜（120s，按差的绝对值）时 muse-deliver 只认领 `text_only` 的通知；过期、清除、偏好关闭时照常投递。worker 一次只认领一条（认领、发卡、记录），同一步内的多条仍按一条消息计节奏（`claim(message=…)`：`bundle_max`、一问、版次窗口，每步最多 5 条）；卡片正文经 `host.sessions.clean`（与文本投递同一出口），超过 2000 字的不发卡、直接记 `text_only`。发卡调用限时 35s（shield，不取消），超时按该条结果未知处理。结果：`queued`/`duplicate` → `sent`（`ui_receipt`）；确定没有显示的拒绝（`native.NOT_SHOWN`）→ 回到 `scheduled` 并记 `text_only`，唤醒 muse-deliver，下一次认领不再过 `pacing.hold`（它已通过一次节奏）；`rate_limited` → 10 分钟后重试，本步其余不认领；其余（含 `cancelled`/`post_failed`/`timeout`/`card_conflict`、异常、未知代码）→ `unknown`，永不按文本重发。除 `invalid_card`（只关乎该条）和 `rate_limited` 外的失败会使 worker 撤下心跳并退避（60s 起翻倍，最长 10 分钟），只有某张卡成功返回才复位到 30s，空轮询不复位。**补投**：worker 启动时和退避期间，先用同一卡片 id 和同一正文重发带 `ui_claim` 的 `sending`/`unknown` 通知（Hermes 按会话内卡片 id 去重，`duplicate`/`queued` → `sent`），补投成功前不认领新通知；只向发卡时的那个会话补投（`ui_chat`，且该路由没有更新的会话），每条最多 5 次（`ui_probes`），静默时段内等待，被屏蔽的话题不补投，补投被拒绝不释放通知；超过上限的保持 `unknown`。认领后没收到结果的 `sending` 2h → `unknown`（`ui_claim` 的通知不读宿主回执），Health `native_delivery` 报告。在场推迟每条通知最多 4 次（`presence_holds`，约 1 小时），之后不再看在场。消息平台路由仍走文本：Hermes 卡片不向消息平台发送任何内容。Hermes 把卡片存成 `role=user`、`display_kind=plugin_card` 的行且模型看不到正文：`sessions.machinery` 把它当宿主注入（不算用户的话），`pre_llm_call` 为最近 24h 的卡片通知注入一行（最多 3 条，含 id 和脱敏摘要）。
   - **卡片按钮**（`kernel/cards.py`，`ui/directive.js`）：卡片带 directive `muse-notice`（属性是 `notice_id`（即 card id）和同一份脱敏正文 `text`：Desktop 只画组件不画卡片文字，所以 `text` 随属性走，按 Hermes 的 2048 字符属性上限裁剪；claim 写 `ui_card: 2`，重投按它生成同一张卡，没有该标记的旧卡不带 directive）。Desktop 插件认领后用 `GET /notices/{id}` 先画 `attrs.text`（GET 失败时照旧显示），再加上代码给的按钮：问题的 `options`、模型类别通知的 `useful`/`not_useful`/`stop`、承诺提醒的 Done/Drop、建议确认的 Yes/No、带 Start 卡片的通知的 Hide（ready 时）和 Undo（Hide 后 10 分钟内，`deck.hide`/`deck.undo`，Start 仍只在聊天里；卡片正文与文本投递一样带 deck 行；T27 对卡片行的回复评分按行里的卡片 id 匹配通知，其他投递按正文）；按钮发到 `POST /notices/{id}/answer`（`action`，或 `choice`/`note`），只经现有写入方 `records.feedback` 和 `commitments.close`。授权只看卡片投到的会话（payload `ui_chat` 经 `HostAdapter.command_caller` 为 `user`），从不看请求内容；通知不是 `sent`、已有更新的一代、已回答/已评分或对象已结束时什么都不写并说明原因；同一按钮重按返回 `unchanged`。未认领（其他客户端、消息平台）时就是纯文本。关闭 `native_ui` 后已发出的卡片按钮仍可用（写的是用户自己的选择）。未做：why/artifact 按钮、Telegram/Slack 按钮。已遗忘的通知：`GET` 只返回 `forgotten: true` 和空文本，Desktop 撤下投递时带的文字，不接受按钮；Hermes 拒绝的已遗忘卡片不改走文本；影子模式下不重投会被它扣住的未确认卡片。
   - 主会话收到的是 Bot Chat 内部轮次：Hermes 把 stdout 存成 `role=user`、`display_kind=internal_notification` 的一行，content 以固定前缀开头（`[Cronjob "muse-deliver" output — scheduled job, not the user. Review it, act on anything that needs action, and summarize for the chat.]`，`cron/scheduler_delivery.py` 的 `bot_chat_message`），Desktop 把它渲染成普通气泡，所有客户端都看得到。插件侧换不掉它：bot-chat 通道没有配置项（`cron.wrap_response` 只管平台路由的 "Cronjob Response" 包装），agent job 同样被包装，`pre_gateway_dispatch` 不处理内部轮次且该行在 admission 时就已入库，`inject_message` 排入 user 轮次，`post_message` 在会话轮次之外拒绝、在本地会话里只是不入库的通知，平台路由离开这段对话（镜像也只是 user 行）。去掉气泡需要 Hermes 在 bot-chat 通道支持 cron 结果的 producer card（渲染为通知行而非 user 气泡），Muse 不改宿主。所以保留 `bot-chat`，助手的声音就是主会话对该轮的回复，由 `prompts/system.md` 和 `communication.md` 规定：`muse-*` 投递是助手刚得知的事；通知、watch 结果、周报用一两句第一人称接上对话说出要点，再给需要的决定或动作；health 告警说清影响和下一步由谁做什么；只有对用户没有新信息时才答 `[SILENT]`（Hermes 在内部轮次上丢弃单独的静默标记），即用户没听说过的问题的恢复、patrol 自身的输出、本对话已说过的事；不评审投递、不提核对与否、不点名 job、发送方或 Muse；
   - 偏好 `deliver` 有值且与 job 路由不同时，deliver run 先用 `cron.set_route` 改 job 的路由，本轮静默（Hermes 按本轮开始时的路由投递），下一轮起走新路由；`null` 保留 job 现有路由；
   - `schedule()` 排出一条立即可发的 urgent 时，用 `cron.wake` 唤醒 `muse-deliver`，不等下一个 10 分钟；
   - 回答：主会话用 `muse_manage feedback` 的 `value=answered`（可选 `choice`、`note`）记录用户对询问的回答。只允许 `notice` 且 `payload.kind=ask`、状态 `sent`；`choice` 或 `note` 至少一个非空，`choice` ≤200 字，若该 Notice 带 `options` 则 `choice` 必须是其中之一；写 payload `answer={"choice","note","at"}`，reason `feedback:answered`，状态不变，不写通用 `feedback` 标记、不撤回；`choice` 只能与 `answered` 一起用。`supersede` 会丢掉旧 `answer`（`options`/`recommendation` 从旧 payload 继承，supersede 不接受新字段）。
   - `reconcile()`（在 tick 中）按 `execution_id` 读该 run 的 delivery receipt（`Deliver.receipt`），把 Notice 推进到 `sent`、`failed` 或 `unknown`；未知结果（`unknown`）永不重发。只有 v2 Notice（有 `delivery_key` 和 `execution_id`）的 `failed` 且 reason 为 `run_failed`、重试未满 2 次（`payload.retries`）且当前 deadline 未过期时，`notifier.apply()` 在同一个事务里记 `failed` 并转回 `scheduled`（`retries`+1、`next_eligible` = now + 600/1800、`deadline` = now + `RETRY_TTL` 1 天，保留同一 `delivery_key` 和最后失败回执），之后重新走 `claim()` 和门控；`host_config`、`transport`、legacy、未过期守卫不满足或重试用完时停在 `failed`，`host_error` 保持原状态；
   - 迁移：0.4.1 留下的 `sending` Notice 没有 `execution_id`，继续按 delivery_key 读其 one-shot job 的回执（`Deliver.legacy_receipt`），直到进入终态；`notifier.sweep()`（install 和每次 deliver run）删除已结束或已停用、且没有 Notice 仍在 `sending/unknown` 等它的 one-shot job 及其 launcher。只动 Muse 自己的 job。
   - **Follow-ups（R14，v0.9.8，`kernel/followups.py`，默认开，没有开关）**：一张列表放等用户处理的事，Store 的 kind 不合并。`SOURCES[kind] = Provider(items, act, undo)`；行 `{ref, kind, title, when, state, verbs}`，Store 类的 ref 就是实体 id（`commitment:<hex>`），meta 类为 `<kind>:<hash>`，provider 调用都传整个 ref。四类在 `followups.py`：commitment（open，到期 ≤7 天或逾期，无日期则近 14 天内建立；done=`commitments.close`（系列推进）、snooze=`commitments.update(due_at=明天 09:00)`、drop）、open_loop（live 且 `check_at` ≤7 天，经 `loops.shown` 过滤，隐藏的行从不列出；done=resolved、snooze=`loops.snooze`、drop）、annual_date（active 且 14 天内有一次发生；done 写 `payload.acked=<发生年>`，`dates.due` 此后不再为该年起草提前提醒；drop=removed）、suggestion（pending；done=accept、drop=dismiss，无撤销）；touch/decision/dated 由 WP4/WP5 提供。明天 09:00 为本地时间，落在觉醒窗口外时移到窗口开始（`followups.tomorrow`）。每个 `act` 在同一事务写 `payload.undo={at, verb, prior}`；`followups.undo` 在 `UNDO`（600 秒）内恢复（commitment/annual_date 的 done/drop/stop 经 `followups.reopen`，系列的 done 与所有 snooze 恢复 `prior` 字段），之后、遗忘过的行、没有标记的行一律拒绝。`records.feedback(value=undo)` 对 commitment/open_loop/annual_date 调同一个 `followups.undo`。**编号回复**（仅 `user` 的自己轮次，`hooks.numbered_hint` → `companion.numbered`）：整条消息严格符合 `followups.parse` 的英文语法（`1 done`、`1 done, 2 snooze`、`2 and 3 drop`、`1 undo`，多出任何词都不是），且 24 小时内有已发出、带 `payload.followups` 的通知时，对其中最新的一条按编号应用（越界、已不在的行、该类不提供的动词不应用；Store 忙时一条也不应用并如实说明），并注入一行 `[Muse follow-ups] applied: … Not applied: … Undo within 10 minutes: "1 undo"`（标题脱敏、≤80 字）；该轮不再给回复按钮行。`group`/`automation`/`child`/`cron` 轮次从不解析。Dashboard：`GET /followups`（`views.followups`，只读、分页、no-store，没有 `state-v2.db` 时为空）与 `POST /followups/{ref}`（body 只有 `verb`：`done|snooze|drop|undo`，只调 `followups.act`，结果带 `state`、`until`、`undo_until`）。
   - **间隔复习与练习提醒**（F12/F13，v0.9.8）：用户在聊天里说“帮我记住 X / add X to review”，助手用 `commitment_create(repeat=spaced, due_at=…, quote=…)`（默认明天 09:00，须向用户说明，从不自拟时间）；复习自测就是用户自己的 `prepare`（“quiz me from my notes”），不新增 job。步数、间隔和结束全由代码决定（见 §2.1 commitment 行），Dashboard 行带 `repeat_label`（“spaced review, step 2 of 4”）。F13 练习提醒没有代码：技能在用户定下每周计划或学习目标时提议一次“每天 <用户说的时间> 提醒”，就是 `repeat=day|weekdays` 的普通重复提醒，每次最多一条，没回应不补发。
   - 每日简报：tick 步骤 `brief`（`kernel/brief.py`，在 `dates` 之后）在 `brief` 偏好为 true、本地时间处于觉醒窗口 `[start_hour, end_hour)`（可跨午夜）且当天还没有任何 `brief:<YYYY-MM-DD>` Notice 时起草一条。数据只来自 Store，不调模型、不读宿主、日历或来源：到期的 active 目标（Goal 的 `deadline` 字段 ≤ now）、waiting 目标、7 天内已发送未回答的 kind=ask（最多 3 条）、一行带编号的 `Follow-ups`（取自 `followups.items`，最多 9 行，按 `when` 排序，替换 v0.9.7 的 “Commitments due” 与 “Dates” 两行；通知 payload `followups` 按编号顺序记 ref，见下文 Follow-ups）、running/waiting 分派；先读取偏好：`brief: false` 直接返回 0（不查 Store），已有当日 Notice 或没有内容时也返回 0（偏好无效但无内容不报错，有内容才抛错）。文本是确定性、已脱敏的英文，≤2000 字（`notifier.TEXT_MAX`）；起草普通 Notice：`notice_key=brief:<YYYY-MM-DD>`、topic `muse-brief`（代码 topic，在 `notifier.CODE_TOPICS` 和 Health `deliver_stalled` 的 topic 元组里）、kind `tell`、priority `ordinary`、title `Daily brief`、无 evidence。不新增 cron job，由现有 `muse-deliver` 按原认领、回执和重试流程投递，每个本地日最多一条。
3. **Nightly**（分批排空）：
   - 队列按顺序为：全部到期目标（不封顶，deadline 早的在前）、7 天内 `goal_hint=new` 且未提过的提案（不超过 cron 当天剩余的建目标额度，其余留到下个周期）、复盘候选；每批固定 10 条，`context.remaining` 是本批之后的剩余数；
   - 批次的条目在其 run 以 ok/degraded 结束时算作已消费，当晚不再提供；expired 批次的条目、以及 run 失败或被放弃的批次中未作答的条目会重新提供；run 结束后由 `runs.relay` 接力唤醒；
   - 对到期目标给出 assessment 和 progress_note；`done_suggested` 不关闭目标，但必须带 `evidence` 和 `text`，由 `goals.assess` 转成一条决定型通知（键 `goal:<id>:done:<activity_at>`，同一段活动只问一次），用户确认后由主对话带证据关闭；
   - 复盘候选由代码按规则在 72h 窗口内挑选（`review.window` 分页读完整个窗口），从最老的开始，全部进入当晚队列，不设每晚上限。模型的判断中，`agent_gap` 生成 Finding，`friction` 生成带 `tag=friction` 的 Finding（只是建议，不自动改规则或 skill），`latent_need` 生成 Idea；指纹（verdict、tag、首条 `rule:…`）相同的开放 Finding 只留最新一条，旧的由 tick 步骤 `findings`（`review.sweep`）置为 `dismissed` 并用 `superseded_by` 链接；
   - 工作流机会：`opportunities.mine` 只读最近 30 天的 Store 行，不读会话或来源：同指纹的 `agent_gap`/`friction` Finding ≥2（subject `<verdict>:<rule>`）、同规则/来源/notice key 的 `skip`/`duplicate` 候选 ≥5、同执行者以 `failed`/`stalled`/`lost` 结束的分派 ≥2；键 `opp:<sha256(trigger|规范化 subject)[:24]>`（`keys.opportunity_key`）永久唯一，已有任意状态 opportunity 或 tombstone 的组不再提供。按 confidence（high>medium>low，count≥2×阈值为 high、>阈值为 medium）、count 降序、subject 升序取最多 3 条，作为 `kind=opportunity` 条目追加在复盘候选之后进入 nightly 队列；证据只含 `finding:`/`review:`/`candidate:`/`assignment:` 引用，样本为最多 3 条脱敏截断 ≤200 字的 reason/why/conclusion/question。模型对每条提交 `candidate_ref` 与 `decision`（`record` 需要 title、suggestion、area、benefit、effort；`dismiss` 可带 reason），`opportunities.decide` 逐条校验、脱敏、裁剪后写入一条 `open` 或 `dismissed` opportunity（payload `{trigger, subject, title, suggestion, area, benefit, effort, confidence, evidence, count, window_days, created, origin}`；dismiss 保留挖掘字段并写空文本/`None` 与可选 `reason`）；重放返回 existing，open 30 天 → `expired`，已记录或已 dismiss 的键不再提供。这只是建议：不自动改 skill/rule/偏好/AGENTS.md/DECISIONS.md/配置，不自动建目标或分派，也不发 Notice；用户接受后在主对话用 `feedback(kind=opportunity, value=useful)` 标记 accepted，或用 `not_useful`/`stop` dismiss；`forget(kind=opportunity)` 清空文本与 evidence 并写 tombstone，遗忘 signal 同时清理 evidence 含 `review:<signal>` 的派生机会；
   - signal 提案由模型 `create` 或 `decline`（两者都算已处理，不计入 stall）；批次的 run 以 ok/degraded 结束时，代码只给已处理的提案写 `proposed_at`（`packets.close`），之后不再提出，未答的下个周期再提；
   - 维护（K13-T9，`kernel/maintenance.py`）：输入变过的维护区（`relationships`、`alignment`、`goals`、`skills`、`domains`、`claims`）作为 `kind=maintenance` 条目占本批最前面的最多 2 个位置（总数仍 ≤10），最久未答的在前，ref 为 `maint:<area>`；`meta.maintenance[area]={at, seen}` 记回答时的输入哈希，没有变化就没有条目、不唤醒模型（信号、年日和页面摘录自然老化不算变化；开放事项关闭算变化）。输入：`relationships` 是排名前 5 的人物/群组页（正文摘录、相关承诺/年日/目标和最近提及），`alignment` 只有用户写过内容的 `DECISIONS.md` 尾部；都脱敏、限长（每区 ≤8000 字）。模型答 `maintenance` schema 的 `record`（`summary` ≤1000、可选 `title` ≤120、`source_refs` ≤5 个且必须是本条目的输入 id）或 `no_change`；代码只写 `dreams/alignment/derived/<area>.md`（`mutations.lock` + revision CAS；`claims` 区不写文件，只写主张，见流程 1），从不写人物/群组页或原生记忆，不发通知；出错的条目不动水位，失败的 run 释放条目。任何 forget（含日记笔记、dream、goal 文件）都删除派生文件、清空水位，并拒绝 forget 之前签发的回答；有页面消失、改为或新增 `Sensitive:` 时，下次组 packet 删除两个派生文件并重新提供两个区；`record` 的 title/summary 提到隐藏名字时按条拒绝（错误不复述名字）。派生文件目前只供用户自己打开（K13-T22 的卡片才提供读取）；K13-T14–T16 在同一机制上加三个区，都从不改目标、偏好、规则、DECISIONS.md、skill 或 AGENTS.md：`goals`（开放目标变过时，输入共 ≤10 条，与承诺、claim（只含 `user_stated`）两条输入共用，目标裁剪后最多 8 个；答 `flags`：每目标一个 `possibly_complete`（需 ≤200 字的可核对 `evidence`）/`possibly_abandoned`/`deadline_passed`/`none`，写 `meta.goal_flags[slug]={flag,at,activity,summary?}`；`possibly_complete` 起草至多一条 `kind=ask`、topic `goal`、键 `goal:<slug>:maint-complete:<activity_at>` 的通知，`deadline_passed` 起草一条键 `goal:<slug>:deadline:<int(deadline)>` 的通知（每日简报开启时由简报列出，不再起草）；evidence 折叠后必须是该目标本条输入里的原话，且不得含链接、路径或 `MEDIA:`；文本由代码拼出，不带模型给的 `sources`，`model_text=true` 走完整门控（shadow、话题暂停、断路器、静默时段），每个目标的询问有自己的 `topic_key=goal:<id>`（`topic` 仍为 `goal`），冷却在起草前检查，被扣住的目标不产生行、保持未见；只有 drafted/scheduled/sending/sent/unknown 算“已问”，过期、失败、closed_unknown、被撤回（含 shadow 试运行扣下）的不算，同一段活动最多重问 3 次；同一目标已有任何键的在途或 7 天内送达的通知、已有同一段活动的 `goal:<slug>:done:*`、用户 14 天内答过、或已有一条待发的维护询问时不再问，整晚最多新起草一条，没问的目标水位不前移、之后再提供；目标有新活动或关闭时旗标清除、未发的询问撤回，关闭还删除提到它的派生文件并重新提供该区；forget 只清掉来源于被遗忘之物的询问和旗标（遗忘目标文件清该目标的，页面变私密清文字提到隐藏名字的），不动其他目标；淡出询问也让位给在途的维护询问）、`skills`（`AGENTS.md` 中用户/主会话写的内容、开放 friction/agent_gap Finding、skill/rule 类 opportunity、DECISIONS 作上下文；答 `propose=true` 时另经 `opportunities.propose` 建至多一条 trigger `maintenance`、area `skill` 的 opportunity，键永久，同时 open 的最多 3 条，不发通知，不应用；输入里带已 dismiss 提案的标题，被遗忘的标题已清空所以不显示；单纯 dismiss 不会让该区再次被提供）、`domains`（只用 subject 为 `domain:<name>` 的 active `user_stated` claim，每晚一个领域；summary 只能引用本条目 `source_refs` 里的 active claim id；只写 `derived/domains.md` 中该领域一节，无 active claim 的领域从文件中删除；对外无任何动作）；`alignment` 另含偏好正文、blocked_topics、近期评分/被忽略计数和开放 finding/opportunity 数，偏好无效时跳过该区；
   - 人物排名（`kernel/people.py`）：代码确定性地对用户写的 `memory/people|groups/*.md`（跳过 INDEX）按近 30 天私聊信号提及（≤200 条）+3×开放事项（承诺、30 天内年日、开放目标标题）排序；名字取文件名、首个标题（含去掉括号注释的写法）和可选 `Aliases:` 行或列表；不推断关系、不落盘。`Sensitive:`（非 no/false/none/否）或读不了（非 UTF-8、超过 1 MB）的页面，其名字及提到它们的行不进排名、`context.people`、维护输入和维护输出；名字或别名提到隐藏名字的页面也不进排名。目录列不出时本轮没有 `context.people`、没有维护，Health `people_pages` 报告（只报数量）。**不过滤**用户自己的近期消息、目标、承诺、复盘条目和其他上下文；匹配按行、只按页面列出的名字（单独的名、代称认不出，需写进 `Aliases:`；续行里没有重复名字的内容会保留）。匹配前统一弯撇号、连字符和空白；文件名不是 UTF-8 的页面按读不了处理。`record` 回答时若有页面自签发后被删除或变为私密则按条拒绝。100 页上限只限排名，敏感检查读全部页面。前 5 个作为 `context.people` 给 patrol 和 ponder，只决定注意顺序；
   - 回看与敏感页面（K13-W2）：`lookback.turn` 读到的整轮对话提到任一 `Sensitive:`/读不了页面的名字时整轮不提供给 patrol（引用检查仍读原文）；页面目录列不出时同样不提供。patrol `context.recent_user_messages` 照旧不过滤。
   - 私密通知：`payload.private` 的 Notice 只在 deliver 路由是非空的私人目标列表时认领（`notifier.private_route`：不含 `origin`、`all`、`inbox`、`room:*`），否则以 `private_context_wrong_channel` 撤回并记 decision；
   - 只在 `remaining` 为 0 的批次里、当天有实质变化或 `context.memory_changes` 不为空时，用 `content_write` 写 dream 和 alignment，并列出每条记忆改动；该批的 run 以 ok/degraded 结束时 `meta.memory_reported_until` 前移（没有条目的批次也一样，所以不会空唤醒）。
4. **Feed**（分批排空）：每个 active interest 最多每 20h 研究一次，最久未查的在前；每个作答的兴趣都由 `packets.feed_result` 写 `checked_at`。模型写文章并附 `source_refs`，生成 `feed` 实体，`records.write_feed` 把正文写入 `feed/<key>.md`，静默发布。一篇文章可附一条 `notice`（每个 packet 最多 1 条，priority 只能 ordinary/time_sensitive，`source_ref` 必须是文章来源之一）：经 `notifier.draft` 用 `src:` 强键去重（任一来源 7 天内已有 LIVE notice 时返回 existing），之后走完整门控、与 patrol 共享预算；兴趣不再 active 时由代码撤回。
5. **项目研究**（分批排空）：cron key `project-research` 每小时运行 `research` packet job（`kernel/research.py`）。`context.today` 是 profile 本地日期，`context.remaining` 是本批之后的剩余数。builder 从 GOAL.md 带 `research` 元数据且 `active` 状态的目标里选出 `research.due(meta, now)` 为真的轨道，`next_at` 最早（最久到期）的在前，每个周期最多提供 `research.MAX_PER_PERIOD`（4）个（`packets.JOBS` 每批 `items` 为 2，packet 建好后由 `research.issued` 记 `tried_at`）；packet 条目的 `ref` 是 goal slug，带 `title`、`due_at`（本次 offered 的到期时间）和 `brief`（目标正文与 `BRIEF.md`，脱敏、截到 `research.BRIEF_MAX` 以内）。模型只能用 `web_search` 和 `web_extract`，提交第 8 种 schema `research`：`decision` 为 `brief`（`title`、Markdown `body`、1–20 个实际打开过的 http(s) `source_refs`（按 `rules.LINK` 校验）、`summary`、`next_step`）或 `nothing`。`brief` 写入 `workspace/goals/<slug>/files/research-<YYYY-MM-DD>.md`（profile 本地日期，同日重试替换当天文件），并在同一个 `mutations.lock` 区间里重读 GOAL.md、写文件、起草 Notice 并推进 `research.advance`（写回 GOAL.md 头部 `next_at`/`last_at`/`last_due`/`runs`）；已提供但未完成的轨道 6 小时（`research.RETRY_GAP`）内不再提供；提交 `nothing` 只推进轨道到下一周期，不写文件也不通知；重复提交幂等：以条目带的 `due_at` 为准——`next_at` 已不等于 `due_at`、`last_due` 已等于 `due_at` 或已不再到期时返回 existing，不重复写文件、不推进也不通知；提交时目标的 Store 镜像状态已不在 `goals.OPEN` 时同样返回 existing 且不改文件或通知。brief 起草一条普通 `tell` Notice：`notice_key=research:<slug>:<int(due_at)>`、topic `muse-research`（代码 topic）、kind `tell`、priority `ordinary`，title 是 brief 标题，正文是 summary 与 `Next step:`，evidence 为 `research:<slug>:<int(due_at)>`，payload `attachment` 记相对路径；显式平台投递路线（`notifier.media_route`）把文件作为 `MEDIA:` 原生附件发送，Bot Chat、`local`、`room`、`inbox`、`origin`、`all` 路线只追加 `File: <相对路径>` 回退行（原生 Bot Chat 附件需宿主支持，未实现）。静默时段、预算与 `blocked_topics` 照常生效；无 Store 迁移。
6. **Weekly**：输入只有 Health 摘要、7 天的计数和最多 5 条最新 open opportunity 摘要（`opportunities`：id、title、area、benefit、effort、confidence、evidence_count）。模型写一条周报，投到用户的路由。只提建议，不改任何东西。
7. **淡出**（`goals.fade`，在 tick 中运行；默认 3+3 天）：
   - **活动**只指用户或执行者的实质进展，记在 GOAL.md 的 `activity_at`（`goals.ACTIVITY`：主对话的任何 `goal_update`（带 progress_note 即可）、主对话写 goal 文件、intake 的 `goal_hint`（packet 的 `context.open_goals` 列出开放目标）、分派的开单和带内容的汇报）；nightly assess、淡出本身、转发事件都不算。0.5 之前的目标没有这个字段时，从 progress 中非 cron 的条目推算（`goals.activity`）；
   - 目标超过 `goal_dormant_days` 没有活动时，发一次询问（kind=ask），键为 `goal:<id>:fade:<episode>:<attempt>`；每天最多新发 `FADE_ASKS_PER_DAY` 条，避免升级时一次问太多；
   - 询问被撤回、过期、失败、closed_unknown 或 superseded 时，attempt+1 重问，最多 3 次；3 次都失败时写 `fade_blocked`，由 Health 报告；
   - 询问确实送达（notice `sent`）后，按 `dispatched_at + goal_fade_days` 算出 `fade_at` 写进 goal payload；到期仍无活动时由代码取消目标；`goal_update(status=active)` 可复活；
   - waiting 的目标同样淡出。扣住目标的只有：Goal `deadline` 字段之后 2 天以内、该目标的 deadline 检测器触发后 2 天以内或其通知尚未发出、活跃 watch、活跃分派（`waiting` 3 天转 `stalled` 后不再扣住）、运行中的原生 owner、`no_fade`、打开的 `research` 轨道；模型不能撤回或 supersede 淡出询问。
8. **Health**：`health_entry.py` 调 `health.run()`，写出 `muse/health.json`（`preferences`（high）：`PROACTIVE_PREFERENCES.md` 无效或读不了，指出字段和修法，用只读的 `kernel.preferences.snapshot`，是 health 唯一调用的内核函数；`dashboard_exposed`（low，不会变成通知）：Hermes 配置 `webapp.host` 不在回环地址（Hermes 对非回环绑定强制登录，并对 `/api/plugins/<name>/` 路由要求会话令牌）；`capture_skipped`（low）：近一天有用户消息解析失败而被水位跳过；`model_input`/`tool_errors` 只统计 Muse 自己的工具 `muse_manage`、`muse_job` 的结果；`plugin_load` 报告运行 job 的 Hermes 进程放弃了 Muse 的加载；`main_session` 绕过授权谓词读 Bot Chat 的用户轮次（`sessions.main_sessions`），近 6 小时有轮次而会话行不是用户的、窗口内有 Muse 工具调用以 `UNRECOGNIZED` 被拒，或超过 1 小时的轮次一条 signal 都没捕获时报 high）。告警有 4 个出口，**都不经过 Notifier**（内核坏了也能被发现）：
   - 主会话注入；
   - Dashboard 的 `/health`；
   - cron 在告警集合变化或问题开放超过一天时把诊断交给模型整理，未变化时不唤醒；
   - 可选的 `health_deliver` 备用路由：安装时追加为 health job 的第二个路由（`cron.add_route`，逗号分隔，Hermes 投递到每一个），不为告警单独建 job。
   - **接手通路**：Health 仍只写 `health.json`。medium/high item 开放超过 1 天，tick 里的 `notifier.health_followup` 读这个文件，把它们合成一条通知交给主对话（topic `muse-health`，每个 incident（`id`+`first_seen`）一次；发出前恢复就由代码撤回；patrol 不复核也不能重用这个 topic）；health job 启用模型整理时，代码撤回这条原始通知（reason `health_wording`），改由该 job 最多每天重发一次，并按投递结果重试（failed 下次检查重试；queued/suppressed/unknown 等到次日）；不可用时保留原始通路；周报列出全部开放 item。
9. **主会话 hooks**（`hooks.Hooks`，只对 `user` 调用方生效）：
   - `pre_llm_call`（`hooks.pre_turn`）最多注入 3 项：Health 的 high 告警；只在有变化时出现的一行摘要；`receipts.due` 给出的 memory_receipt，每条只提示一次；另外最多追加两行只读提示：`[Muse open commitments]`（今天 profile 本地日期到期或最近 24 小时已提醒的 open 承诺，含 id、what、profile 本地时间，提示用 `muse_manage commitment_update` 回应）和 `[Muse annual dates]`（今天处于提前天数的 active 年日，含 id、label、kind、发生日期，提示移除用 `muse_manage feedback` kind=`annual_date` value=`stop`）；不缓存、只对用户实时私聊轮次注入；另外为每条 `suggestions.live_pending`（最多 3 条）追加一行（含 suggestion id、kind、标题/what、due/schedule 和 commitment 的 quote，不缓存、每轮重复直到处理）：若用户本轮消息已回答，用 `muse_manage feedback(kind=suggestion, id=…, value=useful|not_useful)` 记录；否则在本轮回复里用原生 `clarify` 问一次并同样记录：待确认建议用选项 `Yes`/`No`/`Change time`（Yes→`value=useful`，No→`value=not_useful`，Change time→先 `useful` 接受再用 `commitment_update` 改 `due_at`，未知时间先问用户），due/最近 24h 提醒的承诺用选项 `Done`/`Snooze 1 hour`/`Snooze until tomorrow 9`/`Drop`（分别映射 `state=done`、`state=dropped`、`due_at`=现在+1h、`due_at`=次日 09:00，均为 profile 本地时间），提前天数的年日用选项 `Keep`/`Stop`（Keep 或取消不写入，Stop→`feedback` kind=`annual_date` value=`stop`）；用户本轮消息已回答时直接按同一动作应用、不再 `clarify`；`clarify` 不可用或被取消时改问一句纯文本问题、收到回复后同样记录；从不直接建承诺或目标，不向用户提内部 id，不依赖 `/muse`；被动通知仍为纯文本、没有按钮；
   - **对话中陪伴**（K13-T27，决定 D19，`kernel/companion.py`，只对 `user` 调用方；群聊、共享会话、thread、automation、子代理和 job run 什么都没有）：`pre_llm_call` 在上述行之后追加 `[Muse companion]`：本轮消息与开放目标、开放承诺、开放事项（T29，`loops.open_list`，同样不含 `Sensitive` 人物）、Muse 自己的承诺有共同词时最多列 3 项（按共同词数排序；其他行已带的、`blocked_topics`、敏感词表和 `Sensitive` 人物排除；`proactive: false` 时整块关闭；待确认建议本就每轮注入，不重复），附一句“只做一个明显的只读检查或草稿提议”；整个注入段不超过 1500 字（其他行不裁剪，companion 让位）。用户整条消息是明确的 “not this / not useful / stop telling me about this / that was helpful” 且它回答的是一次 Muse 投递（`role=user`、`display_kind` 为 `plugin_card`，或为 `internal_notification` 且以 `[Cronjob "muse-deliver" output` 开头；回复前最后一条非本人消息是该行，或模型对它的转述）时：该投递恰好显示一条 48 小时内已送达的通知且未评分、非代码类别，代码经 `records.feedback` 记录（短等待）；多条或已评分时只给 ID 让模型判断；问句、长句、含糊词、工具结果和后续回答里的引用都不记。展示的标题折成一行、最多 80 字。`proactive: false` 时这类明确回复仍记录。`post_llm_call` 从回复里取 Muse 明确的 “I'll check/follow up/draft…” 句子（去掉引用和代码、条件句和问句；脱敏、≤200 字、每轮最多 2 条、共 20 条、3 天过期）存 meta `bot_promises`（不是实体；tick 步骤 `promises` 清过期）；任何 forget 清空整个队列。用户自己的承诺和请求归 intake（commitment），不重复捕获。句式和相关性匹配只支持英文习惯。任何异常只丢掉 companion 行。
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
kernel/：intake · notifier · brief · commitments · dates · suggestions · loops · goals · assignments · review · sources · packets · ponder · research · runs · records · receipts · journal · preferences · opportunities · Kernel.tick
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
  - `dashboard/plugin_api.py` 的读路由用 `views`/`health` 只读接口（`selected_profile` 选 profile，含 `GET /notices`、`GET /commitments`、`GET /candidates`、`GET /assignments`、`GET /watches`、`GET /sources`、`GET /interests`、`GET /annual-dates`、`GET /funnel`；后六个列表只读、分页、裁剪，不含密钥或写入）；写路由（`PUT /preferences`、`POST /notices/{id}/feedback`、`POST /commitments/{id}/close`、`POST /commitments/{id}/update`、`POST /commitments/{id}/forget`、`POST /ideas/{id}/dismiss`、`POST /learning/reset`）只做请求校验（`_host.require_token`、`?profile=` 的 `home_for(None)`、拒绝 `selected_profile`、32 KiB 请求体上限、JSON 对象字段），再调用 kernel 函数（`kernel.preferences.update`、`records.feedback`/`forget`/`reset_learning`、`commitments.close`/`update`），`PUT /preferences` 还调用 `surface` 的字段表/校验（`PREFERENCES_UI`、`preferences_fields`、`check_preferences_changes`）；`GET /settings` 调用 `kernel.preferences.snapshot`，顶层 `fence` 是 `fence.catalog()`（内置读命令和用户条目的校验规则，Manage 标签的 “Background job permissions” 卡片用它在本地检查），并在有效偏好时用 `kernel.brief.next_brief` 与 `HostAdapter(home).now()` 计算顶层 `next_brief`（profile 本地 ISO 8601 的下一次简报时间；`brief` 关闭、偏好无效/不可解析或计算失败时为 `null`，不写 Store 也不初始化 `state-v2.db`）；`PUT /preferences` 的响应顶层同样返回 `next_brief`（同一计算，失败时为 `null`）。Manage 标签（0.9）分 Today/Settings 两个视图并默认 Today：顶部摘要卡（一句话的触达时段、自有每日上限与功能开关数、下次简报、健康状态与 Check in now），Today 列出需要你的事（今天到期的承诺、两天内的开放事项、三天内的询问）、即将发生的事（`GET /preview` 的排队数、休息中的话题）和 Recent notices；Settings 按组排列原有控件（节奏预设只暂存草稿，`interactive` 与 `fence_hq` 只在 `/settings` 列出时显示，后者随 Save permissions 保存），工具与帮助卡 `What can Muse do?` 折叠在 Tools & help 下（无新请求，独立于设置加载状态）；Commitments、Open loops 与 Dates（`GET /annual-dates`）移到 Goals 标签的子标签，路由与请求体不变；Recent notices 行显示 `Rated: Useful`/`Rated: Not useful`/`Rated: Stopped` 文本，Daily brief 开启且 `next_brief` 有效时显示 `Next brief: YYYY-MM-DD HH:MM`；Recent notices、Commitments 及 Ideas/Findings 的行与其按钮标签在缺失 `title`/`what` 时显示 `(untitled)` 而非内部 id（只读浏览器行未改）。写响应和错误带 `Cache-Control: no-store`，不直接写文件或 Store，也不初始化 `state-v2.db`；实体与学习路由在 `state-v2.db` 不存在时返回 404。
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
- `host/dashboard.py`：Dashboard 侧的 profile 解析、列表、选择和请求令牌，只读。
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
| `meta.setup`、`meta.attach_set`（`state-v2.db` 内） | 首次设置的状态 `{state, at, session, revision}`；Muse 是否设过 `muse-deliver` 的 `attach_to_session` | `kernel/companion.py`（setup_line）、`kernel/notifier.py`（sync_attach） |
| `meta.background_model`（`state-v2.db` 内） | 后台模型的记录 `{model, provider, set:{job id:[model, provider]}, hand:[job id], cleared:[job id], failed:[cron key], since, jobs}`：Muse 设过哪些 job、哪些被用户手设而跳过、哪些宿主未接受 | `kernel/bgmodel.py`；Health 只读 |
| `muse/health.json` | 健康报告，原子替换写入 | 只有 Health 写 |
| `meta.ui_worker`（`state-v2.db` 内） | 原生卡片 worker 的心跳 `{at, owner}`；只在能投递时存在 | `kernel/native.py` |
| `muse/loaded/<pid>` | 每个加载插件的进程一行：`ok` 或 `abandoned` | 只有 `HostAdapter.loaded` 写（同时清掉已退出进程的记录） |
| `muse/workspace/goals/<slug>/GOAL.md`（以及 `files/`） | Goal 事实源：首行 `<!-- hermes-muse {json} -->` 元数据，后接正文 | 只能经 `goals.write()`（file CAS + `mutations.lock`） |
| `muse/memory/`、`muse/dreams/`、`muse/memory/people|groups/`、`muse/workspace/your_files/feed/*.md` | 内容文件，格式与 0.3.x 相同 | 只能经 `Files.replace(rel, raw, expected_revision)` |
| `muse/dreams/alignment/derived/{relationships,alignment,goals,skills,domains}.md` | 维护摘要（派生，可删；从不覆盖 `ALIGNMENT_SYNTHESIS.md`） | 只有 `kernel/maintenance` |
| `muse/artifacts/<hex>.md` | 随通知附上的准备件（内容类型 `artifact`） | 只有 `kernel/artifacts` 写（`mutations.lock` + revision CAS）；用户可读、可 forget |
| `muse/AGENTS.md`、`TOOLS.md`、`PROACTIVE_PREFERENCES.md` | 工作经验、来源可用性、偏好（首行元数据，后接正文；`PROACTIVE_PREFERENCES.md` 模板默认 `brief: false`，旧文件缺该键时按关闭处理） | 用户，或 content_write/preferences；`PROACTIVE_PREFERENCES.md` 的写入只经 `kernel/preferences.update`（主会话 `preferences` 与 Dashboard `PUT /preferences`，`mutations.lock` + revision CAS，保留未知键和正文），`GET /settings` 只读 `kernel/preferences.snapshot`；安装时不覆盖 |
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
| Store v2 / entity / kind / event | 存储 / 一条状态记录 / 记录的类型（第 2.1 节的 28 种）/ 一次状态迁移的日志 | `kernel/store/`、`MACHINES` |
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
| notice key | Notice 的 natural_key：`src:`（强键）、`weak:`（弱键）、`goal:<id>:fade:…`（淡出询问）、`goal:<id>:done:…`（建议完成）、`goal:<id>:maint-complete:…`/`goal:<id>:deadline:…`（夜间维护的目标询问）、`goal:<id>:a:<n>:…`（分派）、`health:…`（health 接手）、`commitment:<id>:<due_at>`（承诺提醒）、`annual_date:<id>:<occurrence_year>:<lead>`（年日提醒）、`brief:<local_day>`（每日简报）、`suggestion:<id>`（软承诺/项目确认）、`research:<slug>:<int(due_at)>`（项目研究简报） | `keys.notice_key` 派生前两种；`goals.fade` 派生淡出询问；维护的 `goals` 区经 `keys.goal_maintenance_notice_key` 派生目标询问（写入方 `kernel/maintenance.ask`、`goals.unflag`；opportunity 提案的写入方是 `opportunities.propose`）；`commitments.due` 派生承诺提醒；`dates.due` 派生年日提醒；`brief.due` 派生每日简报；`suggestions.due` 派生建议确认；`kernel/research.py` 经 `keys.research_notice_key` 派生项目研究简报 |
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
| reminder offer | 主会话轮内对一条听起来要记住某事的用户消息问一次“Want a reminder?”；每条消息只问一次，记在 `meta.reminder_offers` | `companion.reminder_offer`、`[Muse reminder offer]` |
| prepared reminder | 带 `prepare` 的承诺提醒：到点前 20 分钟由 `daily-checkin` 用用户的只读工具准备，答复成为提醒正文；不成时到点照发普通提醒（`prep.why`） | payload `prep`、`commitments.fire/prepared/fallback`、Health `reminder_prep` |
| interactive / prepared notice / setup line | 偏好 `interactive`（默认 true）：到点前由 `daily-checkin` 用一次只读检查补全代码提醒、开放事项和年日通知的文本（失败即原文），并在平台路线上让 Hermes 镜像投递；`[Muse setup]` 行是新 profile 首次对话里的一次性设置提问 | `kernel/checkins.py`（`prep_tick`/`prepared`）、`kernel/notifier.py`（`claim` 持有、`sync_attach`）、`kernel/companion.py`（`setup_line`）、`hooks.setup_hint` |
| open loop | 挂着没了结的事（别人欠的回复、要回头处理的、事件前的准备、让 Muse 跟进的）；只从用户自己的私聊话语捕获，代码提醒一次后被动等待 | kind `open_loop`、`kernel/loops.py` |
| Annual date / lead | 用户在私聊消息里说出的生日、纪念日、续期或截止日（只记月和日）；intake 从 `saved` 消息捕获，代码在提前天数当天提醒，由反馈或遗忘移除 | kind `annual_date`、`kernel/dates.py` |
| Claim / user_stated / source_type | 关于用户或其周围的事实或偏好，按 `(subject, predicate)` 只有一个当前值；`user_stated` 来自用户原话（需引文），`source_read`/`model_inferred` 由 nightly 维护添加，级别低、会过期 | kind `claim`、`kernel/claims.py` |
| Suggestion | 代码从私聊 `saved` 消息捕获的待确认建议（`kind` 为 commitment 或 project）：代码只存 pending、起草一条门控通知并在实时回合询问一次，用户接受后才建承诺或目标，7 天过期 | kind `suggestion`、`kernel/suggestions.py` |
| daily brief / preferences | 默认关闭的每日简报（topic `muse-brief`，每本地日最多一条，免除 ordinary 预算） / `PROACTIVE_PREFERENCES.md` 的 CAS 修订与合并值快照 | `kernel/brief.py`、`kernel/preferences.py`、`surface.PREFERENCES_UI` |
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
- “brief”单独出现时指规则的执行者简报（`rule / thread / brief`）；每日简报写作 **daily brief**（偏好 `brief`、`kernel/brief.py`、notice key `brief:<local_day>`）。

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
- forget 必须删除或清空 payload，并写入 tombstone；同时向用户说明哪些内容仍然存在。由被遗忘对象（commitment、annual_date、suggestion、interest、Feed 文章，以及遗忘 signal 时它们的派生和回看通知）起草的通知，包括已发出的，标题和正文清空（`recheck.forget_notices`，ID、状态和决定保留，未投递的撤回，不再重试投递），列过该承诺或年日的每日简报同样清空；claim 没有由它起草的通知。已送到聊天里的消息和原对话仍在，工具回复的 `remains` 说明这一点。遗忘 claim 清空 `subject`/`predicate`/`value` 并清掉已存 packet 里的副本，原消息仍在；遗忘 detector（含推送事件）清空待处理 fire、patrol packet 里的副本和由它起草的通知正文并撤回未投递的，只留事件哈希使重试不再记录；已发出的消息和 Hermes 自己的记录仍在；遗忘 signal 还清理它说过的 claim。遗忘人物/群组页写入只含路径哈希的 tombstone（`keys.page_key`），非用户本人的轮次不能重建该页。遗忘 commitment 清理 `what`/`quote` 并撤回未投递提醒；遗忘 annual_date 清理 `label`/`quote` 并撤回未投递提醒；遗忘 opportunity 清理 `title`/`suggestion`/`reason`/`evidence` 且不撤回任何通知；遗忘 suggestion 清理 `title`/`what`/`name`/`summary`/`questions`/`quote` 和已存的 `feedback` 标记/备注（置为 None）、dismiss 并撤回未投递通知（已接受的 suggestion 保持 accepted 但内容被清空）；遗忘 signal 还清理并 tombstone 由它派生的 commitment、annual_date、suggestion 和 evidence 含 `review:<signal>` 的 opportunity。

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

**新增 `muse_manage` 动作**：18 个动作是设计契约，动手前先确认设计（见下文“不能碰”）。确认后按顺序改：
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
- 简报在 `kernel/brief.py`（tick 步骤 `brief`，在 `dates` 之后）组装，只读 Store，不调模型、不读宿主或日历；正文确定性、已脱敏、≤`notifier.TEXT_MAX`；先读取偏好，`brief: false` 或无内容时返回 0（无效偏好仅在无内容判断之后、有内容时才抛错）；新代码 topic 加入 `notifier.CODE_TOPICS` 和 `health/invariants.py` 的 `deliver_stalled` topic 元组；不新增 cron job，由 `muse-deliver` 投递。

**新增 Dashboard 写路由**：
1. 写在 `dashboard/plugin_api.py`，只调用 kernel/surface 的公开函数，不直接读写文件或 Store，也不初始化 `state-v2.db`；
2. 写方法先 `_host.require_token(request)`（401）；profile 只用 `home_for(None)` 读 `?profile=`，写请求带 `selected_profile` 时 400；
3. 请求体限 32 KiB（含分块传输）：400 带 `field`、409 `revision_conflict`（含 `current_revision`）/`invalid_metadata`、503 迁移中、404 profile 不可用；实体与学习路由（notice feedback、commitment close/forget、idea dismiss、learning reset）还要求 `state-v2.db` 已存在（否则 404，绝不初始化），并把 DomainError/ValueError/KeyError/OSError 映射为对应状态（409/404/503）；
4. 写响应和错误带 `Cache-Control: no-store`（含 500 包装）；同一套约束适用于 `POST /notices/{id}/feedback`、`POST /commitments/{id}/close`、`POST /commitments/{id}/update`、`POST /commitments/{id}/forget`、`POST /ideas/{id}/dismiss`、`POST /learning/reset`、`POST /notices/{id}/answer`（卡片按钮，另按卡片会话判定 403、过期按钮 409）、`POST /ops/scan`、`POST /ops/topics/allow`、`POST /followups/{ref}`；
5. 补 `tests/management_acceptance.py`（缺 fastapi/starlette/httpx 时 SKIP）、`wp6_acceptance.py` 的允许方法表和 UI 的 node 测试。

**新增 health invariant**：在 `health/invariants.py` 写一个函数并加入 `STORE_CHECKS`；每条 health item 都要给出 `fix`。

**不能碰**：
- Hermes 核心；用户的 SOUL、`memories/` 和用户编辑过的模板；
- `muse/state.db`：迁移后只读，只有 bridge 可写；
- 生成的 `interface.md`；
- 设计契约：18+3 个动作、12 种 submit schema、第 2.1 节的状态机与 TTL、第 2.2 节的授权规则、第 2.3 节的门控规则、`install.JOBS` 的 cron key。要改契约，先提出，由维护者拍板，并同步更新本文件。

### 6.2 评审与验收清单
运行前先设置隔离目录：`export TMPDIR=$(mktemp -d) HERMES_HOME=$(mktemp -d)`。下表中 `<hermes-agent>` 是 Hermes 源码路径，`<py>` 是 Hermes venv 的 python。没有 Hermes 时，store_v2、kernel、surface 三个验收可用系统 python 运行，native 部分为 SKIP；health、wp6 和宿主契约需要 Hermes。CI（`.github/workflows/test.yml`）在无 Hermes 的 Linux/macOS 上跑前者（Windows 上跑 kernel、surface），在钉住的 Hermes 上跑下表全部检查。

| 检查 | 命令 |
|---|---|
| 出站边界、0.3.x 模块不回归 | `python scripts/check_boundaries.py`（输出 `boundaries PASS`） |
| 编译 | `python -m compileall -q hermes_muse dashboard scripts tests` |
| Dashboard 页面（先 `python ui/build.py` 重新生成 `dashboard/dist/index.js` 和 `desktop/plugin.js`） | `node --test tests/page_markdown.test.mjs tests/page_actions.test.mjs` |
| 后台模型（D45：校验、只改 routine job、手设不覆盖、还原、宿主失败、Health、旧偏好文件） | `PYTHONPATH=<hermes-agent> <py> tests/background_model_acceptance.py` |
| Store v2、迁移、回滚（A1/A2/A3/A5/A12） | `python tests/store_v2_acceptance.py`（需要 git tag `v0.3.1`、`v0.3.16`） |
| 内核（A3/A5/A10；各 part 在 `tests/kernel/*.py`，共享辅助在 `tests/kernel/_common.py`，`kernel_acceptance.py` 是入口，可带 part 名只跑一部分，如 `… tests/kernel_acceptance.py fence`；测试入口设 `HERMES_MUSE_TEST_FAST_DB=1`（Store `synchronous=OFF`，只给测试用，生产从不设，设了会记一条 warning；设 `0` 用生产的持久化级别）） | `PYTHONPATH=<hermes-agent> <py> tests/kernel_acceptance.py` |
| Dashboard 构建产物与 `ui/page.js` 一致（CI） | `python ui/build.py && git diff --exit-code dashboard/dist/index.js desktop/plugin.js` |
| 主动通知决定的离线评测（合成场景，无模型，不评判模型措辞与打分） | `PYTHONPATH=<hermes-agent> <py> tests/proactivity_eval.py` |
| 模型面（S1–S11，含“只在 kernel 写入”） | `PYTHONPATH=<hermes-agent> <py> tests/surface_acceptance.py` |
| Health（A3/A4/A7–A10） | `PYTHONPATH=<hermes-agent> <py> tests/health_acceptance.py` |
| 安装、hooks、views、切换与回滚（A11；含路由方法允许表：只读路由 GET/HEAD，另允许 `PUT /preferences` 与 14 个 POST 写路由） | `PYTHONPATH=<hermes-agent> <py> tests/wp6_acceptance.py` |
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
