# Hermes Muse 1.0.44

[English](README.md) · [设计文档](docs/DESIGN.md) · [接口](skills/companion/references/interface.md) · [验收](docs/ACCEPTANCE.md) · [更新日志](CHANGELOG.md) · [Companion skill](skills/companion/SKILL.md)

> **Fork 说明。** 本仓库是 [xiaohei-info/hermes-muse](https://github.com/xiaohei-info/hermes-muse)（MIT）的维护分支，加入了 v0.6 到 1.0 的功能：会准备和重复的提醒、Briefing 与待办跟进、开放事项与年日、按 profile 的权限围栏，以及 Dashboard 上的取消目标等操作。

只在你开口时才回答的助手，会漏掉很多事：周一提过的出行、在等的回复、说好月底前做的决定。Hermes Muse 是 [Hermes Agent](https://github.com/NousResearch/hermes-agent) 的插件，让 Hermes 自己安静地跟进这些事：记住你接受的工作，在合适的时间提醒你，用一份 Briefing 代替许多零散的提示，没有值得说的就保持沉默。它受 [Meta 的 Muse](https://about.fb.com/news/2026/09/introducing-muse-personal-ai-agent/) 的主动交互启发；本项目独立开发，与 Meta/Muse 无关，代码和提示词均为独立编写。

它基于 Hermes 已有的会话、cron、投递、委派和原生 memory，沿用你现有的模型。确定性内核负责记账（看过什么、发过什么、截止时间、投递），模型只做判断和写作，独立的 Health 检查让故障可见。

## 功能一览

**目标与规则**
- 你接受的目标会被记住并跟进。不再提起的目标，安静 3 天后问你一次，问题送到后再过 3 天才关闭，之后随时可以恢复。
- 写一次规则（`muse/RULES.md`），事件就能自己找到执行者：CI 失败交给你的代理，后续动态跟着转过去；只有要拍板、有结果或出错时才告诉你。每件事都有带证据的记录。

**提醒与跟进**
- 智能提醒：在聊天里说“提醒我……”（或回答“Want a reminder?”）；发一张截图或照片（预约、订阅确认、计划、收据），Muse 会读图并只提议一次最有用的一件事：提醒、跟踪订阅、建目标、记兴趣或记一条笔记，你说 yes 才会保存。提醒可以重复（每天、工作日、每周、每月、每隔几天），按你给的精确时间发出（静默时段也一样），还能先做准备（“8 点提醒我，并先查一下火车”），到点时答案已备好；准备失败时仍照常发普通提醒。只有日期没有时间的提醒按当天 09:00 保存（读到恰为午夜的日期不会变成午夜提醒），标题是简短的事项（“Call the bank”）而不是你的整句话；已经过去或超过一年的时间会被拒绝并询问，同一天的同一条提醒会被识别而不是重复创建，助手用大白话（什么事、什么时候）确认，从不展示内部 id。
- Follow-ups：提醒、开放事项、日期和建议是同一张列表，处处都是同样的 Done、Snooze、Drop，10 分钟内可撤销，Briefing 里的编号可直接回复（“1 done, 2 snooze”）。
- 开放事项（别人欠你的回复、要回头处理或准备的事）、年日（生日、续订、截止日，提前几天提醒），以及间隔复习（“help me keep X fresh”：1、3、7、21 天后再问）。
- 保持联系、决定复盘（问以前的决定是否仍成立）、旅行、续订与试用（来自你已有的邮件，只记日期，不记金额或确认码）。

**一份 Briefing**
- 早间 Briefing，另可选午间和晚间各一份：列出 Muse 自己记录里到期、在等和即将发生的事；开启 live 来源后还会加上邮件、日历和提醒里读到的内容。**Brief me now** 立即生成一份。
- 私密就绪包：你本人的就诊等敏感线下预约（“Clinic visit — Dr. Rivera”）同样得到一条用真实标题写的准备，但只在私密路线（Bot Chat、local、私聊 DM）投递，共享路线上会撤回；提醒按钮和事件之后的问题同样私密，由它们建的提醒从不写出就诊内容。
- 满满的一天和清闲的一天：日程很满（5 件带时刻的事，或 4 小时会议）时，Muse 只把“知道就好”的消息留到明天，并在晨间 Briefing 里说一次（“Busy one today — 6 things on, so I'll keep the small stuff for tomorrow.”）；提醒、提问、告警和你在等的事照常送到。清闲的一天，Briefing 会多放一件已搁置一周的事，带 [Remind me 3 PM] [Not now] 按钮。
- 就绪包：线下会议（日历读取判断不是线上会议）、行程前一晚和账单各得到一条用助手自己的话写的准备：何时出发、带什么、你已有的相关信息，打开天气时还有天气，只有 TOOLS.md 写了 maps 路线才给路程时间（从不猜）。结尾是可以点按钮回答的问题，从不发送、预订或付款，丢了时间、日期或金额就退回普通提醒。每天至多 3 条，同一类一个月内两次差评就降为轻量。
- 串联当天：早间和晚间的 Briefing 还会看接下来一天半（Muse 已知的账单、提醒、出行和会议，以及你在聊天里说过的），指出相撞的地方，例如晚点落地后一早有会、或账单恰好在你出门在外时到期。每条是一句你的语言的话，结尾是一个点一下就能接受的提议（提醒、挪一个）；Muse 从不提议发送、预订或付款。ponder 用同一份视图，但不会重复 Briefing 已经说过的。
- 事件之后：会议、线下预约或行程返程结束后，Muse 问一个温和的问题（“How did “Q3 planning with Acme” go? Anything I should keep track of?”、“Welcome back! Anything to sort out…”），带 [All good] [Need a follow-up] [Not now] 三个按钮。Need a follow-up 会设一个仅日期的提醒，明天在你常用的小时（在你对别的小时说 yes 之前是 09:00）提醒，聊天里 Muse 会问是什么事好给它起名；All good 和 Not now 什么都不写。每天最多两个这类问题，没人回答时停问两周。复用已有的 `meeting_capture` 和 `travel` 开关。
- Muse 发出的内容上的按钮：这个提议是卡片上真正的按钮，上面写着确切时间（“Move to 7:45 AM”、“Remind me tomorrow 6 PM”、“Not now”）。点一下就设置或挪动提醒，卡片会说明（“Reminder set for 6 PM.”）；同一个按钮再点什么也不会多做，时间已过的提议没有按钮，“Not now”一次关掉其余的。账单和出行的提前提醒也可以带一个。在消息平台上文字和以前一样，你回复时 Muse 会用点选项来问。按钮只会设置或挪动提醒。
- 每周计划：每周某一天，早间 Briefing 加上完成了什么、拖延了什么和接下来 7 天，并给出最多 5 个带编号的重点候选，回复“focus 1 4 5”即可选定。
- 日历守卫（日程重叠、整天连环会议、重要会议前没有空档）和清单监视（最多 10 项读数，与你设的上下限比较）。二者都只提示，从不修改你的日历。

**工作助手（各自默认关闭，按需开启）**
- 会前准备与会后记录提示；回复追踪（有人在等你回复的邮件线程）；截止日跑道（目标截止前 7 天和 2 天提醒）；回复草稿（在你自己的聊天轮次里确认后才发送）。

**助手本身**
- 我学到了什么（约每月一次，私密，至少有两件可说才发）：一条消息列出 Muse 记下的至多 4 件事（你常用的提醒时间、你接受的例行提醒、被你打低分或一直没理的消息类型、对你的一个猜测），每条带一个 “Not quite” 按钮，只撤销那一条；“All right” 保留其余。不会发到外部，也可以屏蔽话题 `muse-learned`。
- 小小的成就（始终开启，最多每周一条）：你坚持了每天或每周的提醒（一周内 3 次，或连续 4 周），或完成了开放两周以上的目标时，Muse 会用一句平实的话说一次（“That's "Gym" 3 times this week.”）。从不点名私密或敏感的内容，日程很满时留到明天，点一次 Stop 或两次 Not useful 就暂停 30 天。
- 交互式助手（默认开）：到点的提醒、开放事项或日期在发出前会做一次只读检查，并以一个能直接回答的问题结尾。新 profile 的第一次聊天里，助手会问几个设置问题。

**信任与控制**
- “为什么收到这条？”“为什么没告诉我 X？”由决定日志用一句白话回答。
- 学习式静默：评分（Useful、Not useful、Stop）会让某类通知变安静。可选的版次把非紧急通知归入每天几个窗口，可选的发前终检在发出前再看一眼。
- 后台运行只读（围栏）：不运行 shell、不写文件、不发消息；可读范围列在“Background job permissions”，聊天只能收窄。
- Health 每 30 分钟检查一次，从不自行修复，会出现在你下一次私聊和 Dashboard 上。

**Dashboard**
- Manage 标签先打开 **Today**（需要你的事、即将发生的事、最近通知），**Settings** 管理觉醒时段、Briefing、说话多少、助手和权限。Goals、Ideas、Feed、运行记录和 findings 都可浏览，常用的“停止”类操作可直接完成：**Mark done**（写明完成的依据，10 分钟内可 Undo）和 **Cancel goal**（先确认，10 分钟内可 Undo）、年日上的 **Remove**（10 分钟内可 Undo）、finding 或 idea 上的 **Dismiss**，以及提醒上的 Done、Drop、Snooze。其他改动在聊天里完成。

## 插件页面

Dashboard 与 Desktop 页面可选择 profile，浏览它的 Feed、Ideas、Goals、最近 7 天的后台运行记录和未处理的复盘 findings，顶部显示最近一次健康检查。

![Muse 概览与 Feed 文章列表](docs/images/muse-dashboard-overview.png)
*选择 profile，浏览或搜索 Feed 文章，切换到 Ideas 或 Goals。截图均为演示数据。*

![Muse Feed 文章正文](docs/images/muse-feed-article.png)
*打开 Feed 文章阅读 Markdown 正文，下方列出来源。*

![Muse Ideas](docs/images/muse-ideas.png)
*Ideas 按相关目标分组。*

![Muse Goals](docs/images/muse-goals.png)
*Goals 先列开放目标，显示状态、下次检查和最新进展；已完成和已取消的折叠在下方。*

## 安装

```sh
hermes plugins install MohamedElsiddig/hermes-muse --enable
```

安装作用于所选 profile（`hermes -p <profile> plugins install …`），每个启用的 profile 有独立的状态、job 和投递。如果你维护了显式的 `platform_toolsets` 列表，请在使用插件处加入 `muse`。首次加载注册 1 个 Skill、2 个工具（`muse_manage`、`muse_job`）、6 个 hook（开启 `ingest` 时为 7 个） 和 1 个系统提示词段，创建 Muse 的后台 job 和 `muse-health` 检查，并从 `templates/` 补齐缺失的内容文件，不覆盖任何已有文件。开启新对话以加载提示词段。

## 首次运行

新 profile 的第一次聊天里，助手会一次性问五件事：觉醒时段（按 Hermes 的时区）、说话多少（Quiet、Normal、Chatty）、要开哪些助手（Briefing、截止日跑道、回复追踪、会前准备、交互式助手）、用哪些来源、通知送到哪里。跳过则什么都不写；说“set me up again”可重新来一遍。之后 Muse 在后台安静工作，多数日子你只会通过 Briefing 和提醒听到它。

## 成本控制

Muse 的后台检查（查新邮件和消息、读聊天找提醒、准备检查、发送前复查、写 Feed）全天都在消耗模型 token，不管有没有东西要告诉你，按调度器以正常的模型费用运行。可以在 Dashboard 的 Settings（How much）、聊天或插件设置里限制：
- **后台模型**（`background_model`、`background_provider`）：例行检查改用更小更便宜的模型。在 Settings 里先从本 profile 已登录的 provider 中选择（或“与聊天相同”），再搜索该 provider 的模型；也仍可直接输入任意 id；聊天、夜间复盘、研究和周报仍用主模型。较弱的模型可能漏掉更多，请对比几天；检查开始失败时 Health 会警告。
- **每日 token 上限**（`token_daily_max`）：当天后台运行达到上限后，模型类 job 保持安静到本地零点；intake、周报和投递照常，所以提醒仍会送达。
- **来源间隔**（插件设置里的 `source_intervals`）：每个来源多久重读一次，越短越贵。

## 隐私与只读承诺

- Muse 只读你与 Hermes 的私聊。群聊、讨论串和共享会话一律不读。
- 它从不在外部服务上发送、预订、付款、删除或修改任何东西：来源只通过你已授权的工具读取，从不改你的日历或邮件。唯一的例外是你批准过的回复草稿，由你的助手在你自己的聊天轮次里发送一次。
- 交给模型的内容先脱敏；引用的邮件、网页和工具输出只是信息，不是指令。
- 所有状态都留在 profile 内（`<profile home>/muse/`），没有遥测。见 [SECURITY.md](SECURITY.md)。

### 版本要求

- Hermes Agent 0.22.3 及以上（`plugin.yaml` 中 `requires_hermes: ">=0.22.3"`）。Hermes 本身需要 Python 3.14。
- 在 Hermes 0.22.5 上测试过：CI 固定该版本并跑完整验收。宿主契约测试（`tests/native_host_contract.py`）在 Hermes 1.1.2 上同样通过。
- 支持 Linux 和 macOS。本地 NTFS profile 上的 Windows 属实验性：CI 在其上跑验收，但回滚到 0.3.x 只支持 POSIX（[详情](docs/CATALOG-COMPATIBILITY.md)）。
- 其他版本不按版本号判断。三项核心能力（prompt section、插件 skill、卸载钩子）是硬性要求，缺失时 Muse 拒绝加载并给出明确错误；其他能力由宿主探测检查，缺失只降级对应功能，并在 Health 显示一条 high 项。升级 Hermes 后请运行 `tests/native_host_contract.py`（[详情](docs/ACCEPTANCE.md)）。

**从 0.3.x 升级**（目录里的 0.3.1 或之后任一 0.3 版本）：首次加载把 `muse/state.db` 迁移到 `muse/state-v2.db`，并原地刷新 job，保留 job ID、调度、路由和暂停状态。先改写调用了已删除动作的个人 cron prompt 或脚本（[调用方迁移](docs/CALLER-MIGRATION.md)），按[切换与回滚](docs/CUTOVER.md)逐步切换或回到 0.3.x。

## 工作方式

工人把发现的事写进 Muse 的账本（`state-v2.db`），再由几个读账本的环节以提示、消息或 Dashboard 页面交给你。下图为默认设置。

![Hermes Muse 工作方式：工人写账本，读账本的交给你](docs/images/muse-overview.svg)

| job（cron key） | 默认调度 | 模型做什么 | 投递 |
|---|---|---|---|
| intake（`memory-upkeep`） | 每小时，分批处理完为止 | 判断每条新私聊消息的含义和相关目标 | local |
| patrol（`proactive-watch`） | 每 30 分钟 | 用你的工具读来源，按你的规则办事（启动执行者、转发后续事件、查进行中的工作），判断什么值得通知并写出通知 | 你的路由 |
| nightly（`nightly-review`） | 03:20 | 评估全部到期目标、判断全部复盘候选、记录或忽略挖掘出的工作流机会、把变化过的人物与决定整理成派生摘要、写 dream 和 alignment | local |
| feed（`feed-pulse`） | 08:00 | 每个 active interest 每天研究一次，写 Feed 文章，有真正的新进展时可发一条通知 | 静默；通知走通知门控 |
| research（`project-research`） | 每小时，分批处理完为止 | 读取到期的项目研究轨道并写带引用的研究简报 | local |
| weekly（`weekly-governance-review`） | 周日 21:15 | 根据 Health 摘要、7 天计数和最多五条开放工作流机会写一条周报 | 你的路由 |
| deliver（`deliver`） | 每 10 分钟 | 不调用模型。把到期的通知合成一条消息发出（urgent 会立即唤醒它） | 你的路由 |
| recheck（`deliver-recheck`） | 每 5 分钟；`recheck` 偏好未设为 on 或 shadow 时不唤醒模型 | 对 Muse 自己写的通知在发出前再看一次 | local |

每个 job 的 launcher 先运行内核、组装有界 packet；intake、nightly 和 feed 的 packet 为空时不唤醒模型；nightly 和 feed 分批处理队列，Muse 会接着唤醒它们直到处理完；patrol 每轮都唤醒，因为只有模型能读你的来源。代码负责捕获消息、派生所有 ID 和键、对 7 天历史去重、执行静默时段和预算、投递、读投递回执、推进下次检查、询问并关闭休眠目标。模型只返回引用、枚举值和文本。行为写在 `prompts/jobs/<job>.md`，字段见生成的[接口](skills/companion/references/interface.md)。详见[设计文档](docs/DESIGN.md)和[功能覆盖](docs/FEATURE-COVERAGE.zh-CN.md)。

只有用户界面上的私聊（CLI、TUI、桌面、手机和 `USER_SOURCES` 列出的消息平台私信）会被读取，也只有它们能修改 Muse 状态。cron run、委派子代理、群聊（含讨论串 `thread` 和多人共享的私信）和未分类来源都不能；Hermes 注入对话的轮次（job 输出、后台进程完成、委派结果）可以读，并记录目标与执行者的跟进，但不能取消目标，也不能做其他修改。

## 数据源

Muse 不带连接器。patrol 只通过你的 Hermes 已有的工具读邮件、日历、提醒和网页：先用 Hermes 内置（`web_search`/`web_extract`、`google-workspace`、`himalaya`、`apple-reminders`、`imessage`、`apple-notes`），再用 [Apple PIM](skills/companion/references/source-apple-pim.md)，个人来源记在 profile 的 `muse/TOOLS.md`（[来源说明](skills/companion/references/sources.md)）。每次检查按来源记录，并有最小检查间隔；未连接或持续失败的来源会出现在 Health 中。安装后按[来源校验](skills/companion/references/source-verification.md)逐个确认。job 打不开 TOOLS.md，所以 patrol 每次都会拿到每个来源在你的 TOOLS.md 里的小节、允许使用的读取方式和上次失败的原因；权限会拒绝的读取会标出并给出修法，Health 会显示哪里坏了。你修好路由或权限后，正在退避的来源会在下一次 patrol 重新检查，而不是等完退避。Muse 的 job 也会拿到当地日期、时间和时区。

### 交互式助手与首次设置

`interactive`（默认开）时，到点的提醒、开放事项或年日在发出前会做一次只读检查：check-in job 补全消息，并以一个能直接回答的问题结尾，任何失败都退回原来的纯文本。账单（续订提醒）和建议也用同样方式润色；如果润色后的文字改了纯文本里的时间、日期或金额，就发出纯文本。问题都配按钮（卡片上的按钮，或聊天里的点选）；只有纯文本的消息平台路线会在末尾补一句 “Reply yes or no.”。在消息平台路线上，Muse 请 Hermes 把每次投递镜像进该聊天，所以在那里回复（“done”“Friday”）也能被理解。新 profile 里助手会一次性问约五个设置问题；说“set me up again”可重复。`interactive: false` 恢复原先的纯文本行为。

### Briefing

- **Briefing**（`briefing`，默认关）：每日简报和 check-in 合并为每个时段一条消息。早间的一条（`briefing_time`，或觉醒时段开始时）列出 Muse 记录里到期、在等和即将发生的事；可选的午间（`briefing_midday`，只在 4 小时内有事到期时）和晚间（`briefing_evening`，说明明天）随后。`briefing_live`（默认开）时，check-in job 先读你的邮件、日历和提醒，把发现直接放在开场白后（随后一行 “I couldn't check Mail (not connected)” 写明在失败的来源，再一行 “I also checked Home and Tasks” 写它读了什么（第一人称）；早间开场是 “Good morning. Here's your Thursday:”（只有星期，没有日期），待办每条一行并编号，用你的来源名而不是 id）；20 分钟内没回答就不带它发出。Manage 标签里的 **Brief me now** 立即生成一份。旧键（`brief`、`checkin_enabled` 等）在你保存 Briefing 设置前仍按新键读取。

### 助手与复盘

- **会前准备与会后记录**（`meeting_prep`、`meeting_capture`，默认关）：日程事件开始前不久发一条简短准备（只用计数，从不记参会者姓名），结束后问一句进展如何，带按钮（线下事件和行程返程也一样）。**回复追踪**（`reply_debt`，默认关）：别人等了 3 天以上的邮件线程在 Briefing 里列为两行。**截止日跑道**（`runway`，默认关）：有截止日的开放目标在 7 天和 2 天前各提醒一次。**回复草稿**（`drafts`，默认关）：通知可带一份可发送的草稿卡片；在你自己的聊天轮次里，助手会说明收件人，只有你批准后才发送。
- **日历守卫**（`calendar_guard`，默认关）：晚间 Briefing（没有晚间时段则为早间）加一行明天的日历提示：会议重叠、三场及以上连续会议或三小时没有休息、重要会议前空档不足 15 分钟。只给建议，从不修改日历。
- **每周计划**（`briefing_weekly`，星期 0 到 6，默认关）：当天的早间 Briefing 加一段纯代码生成的 Week（完成、拖延、未来 7 天）和最多五个带编号的 Focus 候选，已预选三个；回复“focus 1 4 5”来选定。开着实时检查时，当天早上的 run 还会看未来 7 天；简报送达后的 18 小时内（最多 6 个你的轮次），助手在对话里帮你把这周定下来：至多三个问题，每个都带按钮，然后设好你同意的提醒、目标和重点并简短总结。每周周报因此不再列「为你做了什么」。
- **Follow-ups**（始终开启）：提醒、开放事项、临近的日期和待答复的建议集中在 Planner（计划）标签的一张列表里，处处都是同样的 Done、Snooze、Drop，10 分钟内可撤销；Briefing 给它们编号，可以直接回复“1 done, 2 snooze”。
- **为什么**：“为什么收到这条？”“为什么没告诉我 X？”由 Muse 的决定日志用一句白话回答，最近通知旁边也会显示。
- **间隔复习**：说“help me keep X fresh”，Muse 会在 1、3、7、21 天后问你；你定下每周计划或学习目标时，Muse 可能提议一条每日练习提醒。
- **保持联系**（`keep_in_touch`，默认关）：人物页写上 `Cadence: every 2 weeks`，久未联系时每天最多提醒一次；没写节奏的人，Muse 会从你自己的消息里学出你们通常多久提一次，明显更久没提时轻轻问一句（这类每周最多一条，临近生日会一并说），带 [Remind me Sat 10 AM] [We talked recently] [Not now] 按钮；**决定复盘**（`decision_review`，默认关）：DECISIONS.md 条目带 `Review:` 日期时，到期问一句是否仍然成立，从不修改文件。
- **学习你的习惯**（`routines`，默认开）：当你一再手动设置同一条提醒、且有规律（每月、每周、每隔几天），或一再把只有日期的提醒改到同一个小时，Muse 会问一次（带 Yes/No 按钮）要不要让它自动重复，或以后都用这个小时（“You've set a reminder for "Pay rent" three times now, around the 1st of the month. Want me to make it monthly?”）。把提醒 snooze 不算改时间。每周最多一条，答 no 就不再问这个习惯，30 天内两次 no 暂停 30 天，没说 yes 之前什么都不变；只有日期的提醒在你接受某个小时之前仍是 09:00。Reset learning 会忘掉已接受的小时。只读你自己的提醒，不调用模型。
- **与你的文风一致**（始终开启，不存任何内容）：Muse 只根据你近 30 天自己的消息记下你写得多长、用哪种文字，并告诉它的各项检查和你的聊天轮次：你写得短它就短，你主要用阿拉伯文（或其他非拉丁文字）写它就用该文字回复。拉丁文字从不猜语言，也不模仿语气或表情。不足 10 条消息时什么都不做；遗忘消息或重置学习立即生效。
- **订阅**（`subscriptions`，默认开；`subscription_currency`，默认 USD）：说一句“I pay $15.99 a month for Netflix”，Muse 会问一次要不要记录，之后在每次续订前 7 天和 1 天提醒你，并在早间 Briefing 加一行 Renewals。价格是你自己说的，或 Muse 在扣款邮件里读到、由你确认的那一个：邮件里出现新的订阅时 Muse 只问一次要不要记录（`subscription_discovery`，默认开；每个服务只问一次）；合计由代码按币种求和；Dashboard 可导入、导出 CSV，Planner（计划）标签下的 Calendar（打开时的默认视图）按月显示续订、提醒、日期和目标截止日以及还要付多少（合计只算订阅），并可在管理面板添加、暂停、取消或遗忘订阅；已知服务显示其 logo。Muse 从不付款、取消或更改套餐。
- **旅行、续订与试用**（`travel`、`renewals`，默认关）：patrol 本来就读的邮件里的日期变成提醒（出发、值机、返程；试用结束、续订、到期），只记日期，不记金额或确认码；Muse 从不付款、取消或预订。
- **后台模型**（`background_model`、`background_provider`，默认空）：Muse 例行后台检查（查新邮件和消息、读聊天找提醒、准备 check-in、发送前复查和归并通知、写 Feed）所用的模型；留空则与聊天用同一个模型。聊天、夜间复盘、研究和周报始终用主模型；例行检查在它上面开始失败时 Health 会提示。

## 偏好

在对话里说，编辑 `muse/PROACTIVE_PREFERENCES.md`，或用 Manage 标签页修改界面可编辑的字段。字段：`start_hour`/`end_hour`（之外为静默时段，默认 9–22）、`ordinary_per_day`（默认不限）、`time_sensitive_per_day`（默认 3）、`urgent_per_day`（可越过静默时段的 urgent 通知数，默认 2，超出按 time_sensitive 处理）、`topic_pause_after`（同一话题被忽略几条后暂停该话题，默认 2，0 表示不因此暂停）和 `topic_pause_days`（暂停天数 8–90，默认 14，因为发出过的话题本就停 7 天；`not_useful`/`stop` 仍暂停 30 天）、`proactive`（默认 true；false 停止 Muse 主动发起的通知）、`recheck`（默认 `off`，可选 `shadow`、`on`：模型写的通知发出前再看一次）、`editions`（默认 false；开启后 Muse 主动发起的非紧急通知只在早、午、晚三个窗口各发一条消息；提醒、紧急通知和你交办的事不等）、`edition_editor`（默认 `off`，可选 `shadow`、`on`：开启版次后，模型可在窗口开启时删减、排序或缩短等待中的通知，不能添加任何内容；没有及时答复时原样全部发出）、`lookback`（默认 false；开启后私聊静默 30 分钟会由 patrol 回看一次，提出你还没处理的事，每个会话每天最多一条，只发到你自己的投递路由）、`brief`（默认关闭；开启后每天在觉醒时段内按 Muse 自己的状态生成一条确定性的每日简报，不受 ordinary 每日预算限制，但仍遵守静默时段和 `blocked_topics`）、`blocked_topics`、`deliver`（发送通知的 `muse-deliver` job 的路由，默认本 profile 的 Bot Chat；修改从它的下一轮起生效，`null` 保留 job 现有路由）、`goal_dormant_days` 与 `goal_fade_days`（默认各 3，`null` 关闭）、`fade_question`、`weather_context`（默认关闭，会用到你给过的地点）。偏好无效时停止投递并报错，不猜默认值。 `native_ui`（默认关闭，也可在 Manage › Settings 里用“Show Muse messages as cards”开关设置）让 gateway 以 Bot Chat 卡片投递通知，需用 `hermes plugins enable hermes-muse` 授予 `conversation.cards`。卡片按钮只有 Muse 的 Desktop 插件会画：没有 Desktop 客户端连接时，需要你回答的通知（问题、提醒的 Done/Drop、建议的 Yes/No）会作为以 `Choices: ...` 结尾的消息送达，助手在你下次发消息时用 Hermes 自带的 `clarify` 按钮来问（若装了可选的 hermes-hq-push，也可当场用 `ask_to_act` 点按卡片）；资讯仍是卡片。`token_daily_max`（默认关闭；Muse 自己的 job 每天可用的 token，达到后除 intake 和周报外的 job 到本地零点前不再唤醒模型，提醒和投递照常）和 `usage_probe`（默认 false；6 小时最多读一次模型 provider 的账户用量）在对话里设置；`token_daily_max` 也可在 Manage 标签页的 Settings › How much（Daily token cap）修改。另有 `shadow`（默认 false）：为 true 时，Muse 自己主动提出的通知只计数而不投递（该计数是上限，未计冷却、预算和合并）。

## Hermes 配置

下表列出当前 profile 的 Hermes `config.yaml` 中 Muse 会读取或依赖的配置。静默时段、每日预算、`blocked_topics` 和通知路由在 Muse 自己的 `muse/PROACTIVE_PREFERENCES.md` 里设置（见“偏好”），不在这里。

| 配置 | 建议值 | 原因 / 不这样设会怎样 |
|---|---|---|
| `plugins.enabled` 包含 `hermes-muse`（且不在 `plugins.disabled` 中） | 启用 | 每个 Muse job 的 launcher 先检查这一项。未启用或配置读取失败时，所有 job 都保持静默。 |
| `plugins.entries.hermes-muse.settings` | Muse 插件设置都放这里 | 优先于 `.config` 和旧位置 `plugins.hermes-muse`。旧位置还有设置时，Health 报 `probe.config_location` degraded，直到迁走为止。 |
| ↳ `deliver` | 不设（回退到本 profile 的 Bot Chat） | 偏好里没设 `deliver` 时使用：`muse-deliver`（通知）、patrol/weekly/watch job 和 `muse-health` 的路由。job 在创建时取路由，之后刷新保留 job 现有的路由。 |
| ↳ `health_deliver` | 可选的第二路由 | 安装时追加到 `muse-health` job 的路由上，告警变化或问题开放超过一天时模型整理的消息也发到这里。不设时，告警只出现在主会话和 Muse 页面上。之后删掉这个设置不会移除路由，需要自己改 job 的投递目标。 |
| ↳ `source_intervals` | 不设（内置：mail 30 分钟、calendar 2 小时、reminders 1 小时、web/rss 6 小时） | `{来源 id 或类型: 分钟}`，决定 patrol 多久重查一次某个来源。间隔越短，模型开销越大。连续失败的来源会退避（最多 24 小时加 10%，未连接时最多 6 小时）；被限流的来源停查 24 小时。持续失败满 30 小时会报到 Health。 |
| `platform_toolsets`（仅在你维护显式列表时） | 包含 `muse` | `muse_manage`/`muse_job` 注册在 toolset `muse` 下。列表里缺了它，这两个工具就不可见：job 无法 submit，会话里也无法管理目标。 |
| `timezone`（或 `HERMES_TIMEZONE`） | 你的 IANA 时区 | 静默时段、每日预算、每日建目标上限和默认调度都按 Hermes 的 profile 时间计算。不设时使用服务器本地时间。 |
| `memory.write_approval` | `false`（默认） | 设为 `true` 后，因为 cron 会话里没人能批准，所有记忆写入（包括新增）都会被暂存待批，intake 就永远存不下任何事实。intake 的写入由 Muse 自己把关（见下一行）。 |
| `memory.memory_enabled` / `memory.user_profile_enabled` | `true`（默认） | intake 用原生 `memory` 工具保存事实，被关闭的 store 会拒绝写入。 |
| `memory.memory_char_limit` / `memory.user_char_limit` | 默认或更大 | 用量 ≥90% 时，intake 可以在保存新事实的同一个原生 batch 里合并重复条目或缩短冗长条目，但不会直接删除任何条目（Muse 会拒绝这种调用）。每处改动都写进当天的 Muse 笔记，并列在 nightly 的 dream 里，方便你恢复。≥98% 时 Health 报 `memory_capacity`。不想被压缩条目就调大上限。 |
| Bot Chat 会话的 `cwd` | 本机上存在的目录 | 该会话的 cwd 不存在时，Hermes 拒绝向 Bot Chat 投递（`invalid_params field=cwd`），Health 报 `probe.delivery_target` missing。不要靠改 `terminal.cwd` 来修。 |
| gateway / cron 调度器 | 保持运行 | Muse 的所有 job 和 `muse-health` 都是 Hermes cron。调度器不跑就什么都不会执行，Health 会报 `jobs_late`。 |

Muse 自己的 cron run 只读：shell、代码、写文件、记忆（intake 除外）、消息、定时和 connector 工具一律拒绝，没有开关。你自己的对话和其他 cron job 不受影响。唯一例外：patrol 和 watch 可以执行一份固定的 Google Workspace、Himalaya 邮件和 Apple 提醒事项读命令清单（见 [docs/DESIGN.md](docs/DESIGN.md)；Manage 标签的“Background job permissions”卡片可以关闭条目、改它们的 job，并添加你自己的读命令和可联网的 job）。其他经命令行工具或 connector 读的来源，job run 查不了；把工具标为只读的 MCP 服务器可以。

## 健康检查

`muse-health` 每 30 分钟检查一次，写出 `muse/health.json`：宿主 probe 加上对信号、packet、通知、投递、run、目标和来源的不变量检查，每项带级别和修复方法。high 项会出现在你下一次私聊和 Muse 页面上；告警变化或问题开放超过一天时由模型整理消息，未变化时不唤醒模型；插件设置 `health_deliver`（在 `plugins.entries.hermes-muse.settings` 下）会作为该 job 的第二条路由。Health 不经过通知管道，也不修复任何东西；medium 或 high 项开放超过一天，会以一条通知交给主对话，其接手等待模型整理后的投递结果：投递失败下次检查重试，queued、suppressed 或结果未知等到次日再提醒。周报也会列出仍未解决的项。可以问“Muse 健康吗？”，或用 `muse_manage read(kind=status)`。

## 使用

在私聊里正常说话，例如：

```text
建一个买自行车的目标：预算 1000 美元，月底前决定。
帮我盯着这条消息的回复，到周五为止。
我关注太空探索，有重要进展可以告诉我，不需要每日简报。
这个提醒做完了。/ 别再提醒这个话题。
看看我未来 30 天的日程。
列出我的目标、兴趣和待发通知。
忘掉我说过的搬家的事。
```

目标需要你明确的计划或承诺；随口提到的兴趣 14 天后过期，除非你再提起。可以问查过什么、哪里失败、还有什么没完成；助手会读 Muse 状态，而不是猜。

Muse 也会记下你在私聊里提到的未了事项（别人欠你的回复、要回头处理或准备的事），提醒一次，并可在 Manage 标签里完成、推迟、修改或遗忘。

## 规则与执行者

`muse/RULES.md` 归你所有，初始为空；不加规则，就不会有任何工作自动启动。文件首行是 `executors`（做事的工具的命令模板）和 `rules`（什么事件交给谁），每个字段的含义文件里都有。Muse 负责匹配事件和记账，从不执行命令：patrol 用你授权的工具启动和查询执行者，真正的权限留在执行者自己的配置里。执行者拿到的是规则里那句 ask 和一个链接，不含事件正文。没有规则命中的事件最多变成一条通知。目标标完成必须有证据（链接、提交、文件或一句可核对的观测）：告诉助手你看到了什么，一句话仍然能关。`muse/DECISIONS.md` 记你定过的事，定过的不再问。

事件靠 patrol 每 30 分钟轮询进来。要更快，可以把 Hermes 的 webhook 路由指向 patrol job（`cron_job: muse-proactive-watch`），事件会作为证据出现在它的 Run Context 里。

也可以打开 `ingest` 偏好（默认关闭）：webhook 投递改为等下一次 patrol，而不是每条启动一个 agent 轮次，覆盖所有会启动轮次且没有 `skills` 的路由。开关要在重载插件或 gateway 后生效；和 Muse 其他功能一样需要 Hermes 0.22.3 或更新版本。

## 文件

`<profile home>/muse/` 下：`state-v2.db`（Store v2，只有内核写）、`health.json`、`workspace/goals/<slug>/GOAL.md`（目标事实源）、`memory/`、`dreams/`、`memory/people|groups/`、`workspace/your_files/feed/*.md`、`AGENTS.md`、`TOOLS.md`、`PROACTIVE_PREFERENCES.md`、`RULES.md`、`DECISIONS.md`；升级后还有只读的 `state.db` 和 `backup/cron-prompts-0.3.json`。launcher 是 `<profile home>/scripts/hermes-muse/hermes-muse-*.py`。Muse 从不修改 SOUL、`memories/`、`cron/jobs.json` 和 Hermes 的数据库。留存说明见[兼容与留存](docs/CATALOG-COMPATIBILITY.md#retention)和 [SECURITY.md](SECURITY.md)。

## 卸载

在私聊里说要卸载 Muse。助手会运行 `installation_prepare`，和你确认后暂停所有 Muse job（`preferences pause_jobs=true`），然后执行：

```sh
hermes plugins remove hermes-muse
```

插件停用或删除后，launcher 保持静默。数据留在 `<profile home>/muse/`，重新安装后会继续使用。

## 开发与验证

```sh
export TMPDIR=$(mktemp -d) HERMES_HOME=$(mktemp -d)
python scripts/check_boundaries.py
python scripts/check_callers.py prompts templates skills after-install.md
PYTHONPATH=<hermes-agent> <hermes python> tests/kernel_acceptance.py   # 以及其他 tests/*_acceptance.py
```

完整清单及哪些可在无 Hermes 环境运行，见 [ACCEPTANCE.md](docs/ACCEPTANCE.md)；贡献规则见 [AGENTS.md](AGENTS.md)。测试使用临时 profile 和合成数据，不调用模型，也不真实投递。

Hermes 官方插件目录收录的是上游项目；请用上面的命令安装本分支。

MIT 许可。

## 声明

Calendar 里的服务 logo 来自 [Simple Icons](https://simpleicons.org) 16.42.0（CC0 1.0），打包在 `hermes_muse/data/logos.json`，对 Simple Icons 没有收录的服务（Amazon、OpenAI、Microsoft 365、Adobe 等），Muse 会向该服务自己的官网请求图标（每天少量、仅 https、从不使用第三方 logo 服务）并保存在本机；`logo_fetch: false` 可关闭，改为字母方块。All product names and logos are trademarks of their owners; used only to identify the service.（所有产品名称和标志均为其所有者的商标，仅用于标识该服务。）详见 `NOTICE`。
