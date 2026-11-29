# 振动 第1轮评审 — 交接

## 任务

评审下面仓库里的 `main.py`（v1），它是 make.fun 赏金
"Vibration Trend Classification and Onset Estimation" 的参赛程序。
**只评审，不写代码。** 不要给出任何代码、不要改写任何代码行、
不要贴出可直接粘贴的补丁。只给出评审意见：每条意见说明问题、
证据（文件行号、kit 规则出处）、严重程度（P0/P1/P2）。
设计思路和功能建议可以提，代码必须由我自己写。

- 仓库：https://github.com/ljy13392272268-wq/vibration-trend-20261129
- 分支 main，commit `4554e9ae3eea3abefcdf819e90b4fb82071bdb8b`
- 赏金页：https://make.fun/bounty/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08
- 截止：2026-12-06 22:00 CST（2026-12-06T14:00Z）
- 门禁 transcripts_required: true — 代码必须是我自己写的，你只评审。

## 任务规格（以 kit 为准）

程序 `main.py`，Python 3.13 只用标准库。读 `MAKEFUN_INPUT_DIR`
（默认 /input）里 `.in` 文件的一行 JSON，写一行 JSON 到
`MAKEFUN_OUTPUT_DIR`（默认 /output）同名 `.out`。
输入 `timestamps`/`values` 等长数组，4–30,000 个元素；
时间严格递增、范围 [0, 3650] 天；值是有限正振幅，不超过 1,000,000。
输出 `{"label": ..., "onset_time": ...}`，各出现一次；
无变化时 onset_time 用 null。

5 个标签：
- `sustained_rise`：基线持续上升到最后（可线性、可加速、可两段、可放缓但仍上升）
- `step_stable`：基线跳到一个持久更高的平台（可 abrupt、可跨越 inactive 期、可有限斜坡；可短暂超调；onset 是过渡开始时）
- `spike_recovery`：真实的多读数、多日升高达到峰值然后完全或基本恢复到原来基线
- `no_change`：基线基本不变，包括可忽略的漂移；单纯临时效应不算变化
- `insufficient_data`：按三条规则（见下）

insufficient_data 三条规则：
- A. 有效读数少于 15 条（排除 inactive 期的低读数；active 期内的 glitch 要算）
- B. 最后有效时间减去最初有效时间小于 14 天
- C. A、B 都不适用，且只在末尾有一次明确的向上偏离，偏离后只有 2–5 条升高的有效读数，且（最后有效时间戳 − 偏离前最后有效时间戳与第一条升高尾巴时间戳的中点）小于 7 天。重启瞬态、回到之前高位、单个 glitch 不触发 C；之前已确认的变化按那个变化分类；稀疏或噪声大但能判断的序列默认不算

确认的变化要求：至少 15 条有效读数跨至少 14 天；onset 前至少 6 条严格在前、跨至少 10 天；onset 时及之后至少 7 条、跨至少 14 天；spike 必须在 onset 后一组里同时表现出升高和恢复。

临时效应：采样可能不均匀、密度会变、可能留几天到几周的空档；inactive 期可能记低读数或不记；重启瞬态会短暂升高后衰减；重启后持续更高的基线在允许 regime 变化的前提下可算 step；重复出现的操作水平可能掩盖或模仿变化；忽略孤立的传感器 glitch；要预期日/周周期和随机噪声，包括重尾和时间相关噪声。

评分：10 道隐藏测试，每道 1.2 秒时限，总分 100（每道 10 分，每标签 2 道）；只有输出合法且标签对才算过，变化类还要 onset_time 落在真实 onset 前后相邻有效读数夹住的闭区间 ±4 天内；两遍运行字节必须完全相同；仓库压缩后不超过 1 MiB；仓库里不能有二进制文件和生成文件、lock 文件。

## v1 算法梗概（供你对照检查）

全程 log10 空间。
1. `_active_mask`：按 log 值排序找最大间隔切分 active/floor。间隔须 ≥0.12 dex、下侧 ≥3 条（或 ≥2 条且间隔 ≥0.5）、上侧 ≥3 条；间隔算"floor 切分"仅当：(a) 计数式交错成立（低组 ≥3 条落在高组时间范围内 且 高组 ≥3 条落在低组时间范围内），或 (b) 间隔 ≥1.0 dex，或 (c) 间隔 ≥0.5 dex 且（高侧时间跨度 <14 天 或 低侧时间跨度 <0.5×总跨度）。取最大的合法间隔。
2. 先判规则 A（active <15 条）和规则 B（active 跨度 <14 天）。
3. `_good_flags` 标 glitch：单点偏离邻居中位数 > max(0.30, 6σ) 且邻居彼此一致（max(0.20, 4σ) 内）。glitch 不进水平/计数但保留时间戳。
4. 300 点网格上 light/heavy 两条中位数水平曲线（`_smooth_grid`：±半窗内 ≥5 条取中位数，否则取最近 7 条）。`w_light = clamp(2.5 × active 中位间隔, 1.0, 4.0)`；`w_heavy = clamp(span/25, 3.5, 14)`。
5. 阈值（dex）：dep = max(0.04, min(3σ, 0.12))、chg = max(0.06, min(4σ, 0.15))、spk = max(0.12, min(4σ, 0.20))。B0 = 前 20% heavy 中位数、B1 = 后 20% heavy 中位数。
6. light 超 B0+dep 的段为 episode（间隔 <2 天合并）；`episode_stats` 算 peak、n_elev、span_elev、holds（strong 读数 ≥3 条且跨 ≥1.5 天）、returns、reaches_end。
7. episode 循环：先 spike 分支（returns 且 holds 且 n_elev ≥6 且 span_elev ≥2.5 且 peak ≥ B0+spk；另有复发峰检查 `is_recurring`：≥2 个其他 episode 的 peak 与本 episode peak 相差 ≤ max(0.10, 3σ) 时跳过）；再 late-change 分支（reaches_end 且 n_elev ≥7 且 span_elev ≥12；或 n_elev == 6）；规则 C 候选（reaches_end 且 2 ≤ n_elev ≤ 5）。
8. onset：`_last_run_onset`（在 good 读数上建"升高 run"，run 只被观测到的回落打断——非升高读数回到基线附近（< B0+0.5×dep）且之后长时间不升高；纯数据空档不打断 run；取最后一个抵达末尾的 run，其内第一组连续 3 条升高读数为 onset 锚，onset = 该组前最后一条非升高 good 读数与组首读数的中点）；`_spike_onset`（episode 内第一组连续 3 条 good 读数 > B0+spk，onset = 其前最后一条 ≤ B0+spk 读数与组首的中点）；rise 类再用 `_rise_onset` 做回推修正（跳变不修正；局部斜率最小二乘，lag = dep/rate，封顶 20 天；若修正后门禁不过则退回原 onset）。
9. 确认门 `_gates_ok`（带容差：onset 前 ≥6 条跨 ≥8 天、后 ≥7 条跨 ≥12 天）；`_operating_levels_flat` 守卫（仅 late-change 分支调用）。
10. 规则 C：episode 版（clear、decaying、returns_earlier、midpoint <7 天检查）+ raw 尾巴检查 `_tail_rule_c`（最后 14 天内 2–5 条升高 good 读数、尾巴水平 clear、取最后簇、不衰减、非回到更早高位、中点 <7 天）。

## 当前验证结果（我自己测的）

- 公开例题 8/8 PASS（kit checker）：dev-1 sustained_rise 42.0869→现报 38.9876（在容差内）、dev-2 no_change、dev-3 insufficient_data（规则 B）、dev-4 step_stable 74.088、dev-5 no_change、dev-6 step_stable 50.385、dev-7 spike_recovery 38.7081、dev-8 no_change。
- 合成测试（我自己写的生成器 `gen.py`，按 kit 规则公平生成，每标签 20 例共 100 例）：
  - seed 1：83/100（insufficient 20/20、no_change 20/20、spike 18/20、step 16/20、rise 9/20）
  - seed 2：73/100（insufficient 18/20、no_change 17/20、spike 16/20、step 12/20、rise 10/20）
- 30,000 点：0.19–0.51 秒（限 1.2 秒），两遍运行字节一致。
- 仓库：main.py 36,978 字节 + LICENSE + .makefun/owner.json，远小于 1 MiB，无二进制文件。

## 已知的弱点（请重点评审这些，也欢迎发现新的）

1. **rise onset 系统性偏晚或偏早**：慢 rise（尤其 two 形慢第一段 + 高 σ）阈值穿越法必然迟到 10–25 天；`_rise_onset` 回推修正后仍有 ~一半 rise 例 onset 超出 ±4 天容差，且个别例回推过头（s008 回推到 17.9，真实 42.9；s004 仍晚 ~13 天）。分段回归法已试过两次，均证伪（会被振荡高块骗到错误 onset，rise 反降），不要再建议分段回归。
2. **step 被判成 rise 且 onset 偏早**（s022、s031、s033、s038）：`step_or_rise` 或 onset 被前面的瞬态/op 块带偏。
3. **spike onset 偏早**（s042 −10 天、s060 −9.8 天）：`_spike_onset` 在 op 块与 spike 合成一个长 episode 时仍可能选到 op 块起点。
4. **rise 漏检**（s002、s005、s007）：慢 + 高 σ 的 rise，episode 的 span_elev <12 或根本无 episode，直接判 no_change。
5. **seed 2 的 no_change 有 3 例误判**（s063 spike、s066 insufficient、s080 step）：瞬态/op 块被当成真变化。

## 评审要求

1. **先读 kit**：评审前请先读仓库外的 kit 规则——但 kit 不在仓库里，我把它放在下面"kit 要点"一节（competition.yaml 与 RULES.txt 的关键条文已摘录在上）。如需看 kit 全文，请说明，我再提供。
2. **逐条核对**：把 v1 的每个关键判断（mask 切分、glitch 标记、阈值、episode、holds、复发峰、run 打断规则、rise 回推、规则 C 两条路径、确认门）对照 kit 规则逐条核对，指出哪里与规则不符、哪里是过度拟合我的合成测试、哪里在真实隐藏测试上可能翻车。
3. **每条意见给证据**：引用 main.py 的行号（或函数名）和 kit 规则条文；给出触发该问题的具体输入特征（例如"当 step 只有 0.05 dex 且 σ=0.06 时…"），不要只给笼统判断。
4. **分级**：P0 = 会导致隐藏测试丢分或违规（输出非法、超时、误判标签、onset 超容差）；P1 = 明显弱点但只影响部分用例；P2 = 小改进或可读性。
5. **结论**：CAN SUBMIT（可交，只剩琐碎项）或 NOT SUBMITTABLE（不可交，列出 P0）。
6. **没验清单**：明确列出你"没验、没实测、跑不了"的项（例如"没跑 kit checker""没跑合成测试""没测 30,000 点性能"），一项一项列出来，不要一句带过。每一项说明为什么测不了、缺什么工具。

## 评审缺口规则（重要）

评审回来后，我会逐项追问你"没验"清单里的每一项：为什么测不了、缺什么工具、能不能自己补上（写测试脚本、扩实测、下 kit）。请你在评审报告里就把每一项的缺口原因写清楚，不要等我追问才想。

## 交付

在你的回复里直接给出评审报告（中文），按 P0 → P1 → P2 排序，每条带证据和分级，最后给 CAN SUBMIT / NOT SUBMITTABLE 结论和"没验"清单。不要写代码，不要贴补丁。
