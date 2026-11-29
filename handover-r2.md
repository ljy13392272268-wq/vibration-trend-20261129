# 振动赏金 第 2 轮评审交接（v1 → v2）

仓库：https://github.com/ljy13392272268-wq/vibration-trend-20261129
entry 分支：main（v2 待推，见下）。本文件在 reference 分支。
赏金：Vibration Trend Classification and Onset Estimation（u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08），$20 赢者通吃，截止 2026-12-06 22:00 CST。
transcripts_required: true —— 你只评审给建议，绝不写代码；我亲手写全部代码。

## 第 1 轮结论回顾（你 2026-11-30 04:27 的评审）

NOT SUBMITTABLE：dev 8/8 与 30k 性能属实，但 5 个结构性 P0 + 7 个 P1 + P2。
我已逐条独立复现并修复，见下。你的评审有两处不准确（已核实）：
- 确认门：你说 pre 8 天 vs 10 天、post 12 天 vs 14 天“偏松”。这是有意的容差，吸收 onset 估计误差，保留。
- `_spike_gates_ok`：你说它“统计所有 post 读数”。读码核实：它是 post-onset 组，不是全部 post 读数。你这点不准确。
- 另：你第 1 轮“没验”第 4 项说“没在 SULLI Windows 本地跑，和你实测类任务默认本地 Windows 的偏好不一致”——这是误引，我的交接从未要求 SULLI；标签/onset 结论与机器无关。请勿再引用其他赏金的偏好。

## v2 改动总览（全部由我亲手写，每改必复验）

当前成绩（2026-11-30 05:2x 实测，全部可复现）：
- 公开例题 dev：8/8 PASS（dev-1 仍 38.9876 对 42.0869 贴边过；dev-4 分毫不差 74.088）。
- 你的 P0 反例复现套件 repro-r1：12/16（v1 时 5/16）。repro-r1b（边界复查）：全部通过。
- 合成评估 seed 1：75/100；seed 2：75/100（v1：83/73 —— seed 1 的 83 是旧 mask 恰好迎合合成器 floor 分布的虚高，见下）。
- 30k 点：0.34 秒（<1.2 秒），两遍字节一致，峰值内存约 21 MB（<1 GB）。

### P0-1 `_active_mask` 重写（两维 floor 判定）——已修，复验通过

旧规则（单一 value gap ≥0.5 切 floor）把无 floor 的大 step / 短 spike 当 floor 切掉。
新规则：候选间隔按大小取前 12 个依次试，每个 split 须过：
(a) 低簇单一性——低簇内部最大间隔 < 0.75×split 间隔（挡 baseline+op+step 混合簇）；
(b) 窄间隔（gap<0.5）时高簇也要单一——高簇内部最大间隔 < 0.7×gap（挡 op-dense 的 baseline 被切；宽间隔跳过，保 step-across-inactive 的双层高簇）；
(c) 时间 inactive 特征（任一）：surrounded／低簇 ≥3 个实质块且（gap≥0.6 或低簇为少数派）／低簇是前缀块且高簇跨度 <14 天（dev-3 规则）／低簇是后缀块／低簇是前缀块且 gap ≥1.0 dex。
效果：r02 spike、step@40 五个 seed 5/5、step@45 5/5 全修好；dev 8/8 不变。
注意：少数派条件曾单独卡死 rule-A 的 floor 多数派用例，已改为“gap≥0.6 或少数派”。

### P0-2 `step_or_rise` 换尾部判据——已修，标签修好；onset 仍有 1 例超差

旧 late-vs-early（末段比早期高就判 rise）把有限 ramp 与跨空档 step 误判为 rise。
新判据：比较 post-onset 后三分之一与中间三分之一的中位数（late-mid），
门槛 max(0.02, 3.0σ/√n)；并要求 tail gain > 8% 的总升幅（挡 plateau 漂移误判为 rise，
p15a 瞬态衰减到 step 曾因此误判为 rise，已修好）。
效果：r03 有限 ramp 标签修好（step_stable），r04 跨空档 step 通过。
遗留：r03 onset 36.66 vs 真 30，超 ±4 天。原因：ramp 是渐变，没有单个大跳变可定位；
我试过对 step 也用 `_rise_onset` 回推，但它对小台阶（dev-4 仅 0.053 dex）误触发，
把 dev-4/dev-6 的 onset 往前推了 20 天（噪声斜率外推），已回退。ramp onset 是已知缺口，
请你给出不误伤小台阶的定位方法。

### P0-3 spike 分支重做——已修，r05/r06 全通过

- 不再返回第一个 spike 样 episode：收集全部满足 returns && holds && n_elev≥6 &&
  span_elev≥2.5 && peak≥b0+spk 的 episode，取 peak 最高者先试。
- `_spike_onset` 改用核心门槛 b0+0.5×(peak−b0)（原用 b0+spk）：op block（+0.25 dex）
  在核心门槛之下，不再抢 spike（+0.8）的 onset。r05 onset 19.33 → 45.42 通过。
- 上升相位测试：episode 的 peak 之前须有 ≥1 条升高读数（挡峰在起点的重启瞬态）。
  注意：门槛是 ≥1 不是 ≥3——我的合成 spike 是矩形顶（瞬间跳到峰值、平顶、再衰减），
  没有渐进上升相；≥3 会误杀 6 个合成 spike（实测 14/20）。r06 慢衰减瞬态（τ=2.5 天）
  被此测试挡掉，通过。
- 另：`_has_rising_phase` 是新函数，`_spike_onset` 签名改了（spk 参数改为 peak）。

### P0-4 规则 C——已修，r07 通过

- `_tail_rule_c` 的 cluster_gap 从 max(3, 3×med_gap) 改为 max(7.0, 5×med_gap)（稀疏 tail 不再被拆散）。
- pre_times 改用全部 active 时间戳（不再过滤 good），符合 RULES.txt:33。
- episode 路径失败后 raw 兜底不再被 `if rule_c is None` 挡住（无条件跑）。
- 另加 clear bar：tail 成员资格改用 ay > b0 + max(0.12, 2.5σ)（原用 b0+dep）——
  否则 cluster_gap=7 会把 80.08 天的 3σ 噪声读数并进 tail、把 midpoint 拖到 10 天前。
  两路径 clear 门槛不一致（episode 路径 b0+max(0.05,2σ)）保留并在注释里写明理由
  （episode 已由平滑曲线过滤噪声，raw 路径没有）。

### P0-5 `is_recurring` 收紧——已修，r08 通过

候选 episode 若 reaches_end 或 span_elev ≥14 直接返回 False（持久平台不是“复发”）；
只数其他同样短（span_elev<14）、会 returns、peak 差 ≤max(0.10,3σ) 的 episode。
效果：r08 onset 67.1 → 45.455 通过；op-dense 标签从 no_change 变回 step_stable。

### P1-1 网格自适应——已修，p11 通过

ngrid 从固定 300 改为随跨度缩放：target_spacing = min(w_light, 2.0 天），
ngrid = max(300, min(3000, span/target_spacing + 1))。3650 天跨度 spacing 从 12.2 天降到 2 天。
注意：我原先的 p11 复现（400 读数 / 3650 天）本身有采样问题——7 天 spike 里只有约 1 条读数，
测的是采样不是网格；已把 p11 改为 3000 读数（约 6 条读数进 spike），这才隔离出网格问题。
30k 性能复测：0.34 秒，无回归。

### P1-2 B0/B1 前后 20% 窗口——未修（尝试过，回退了）

我试过 B0 改用前 10 条 good 读数中位数（极差 < max(0.15, 4σ) 时采用，否则回退窗口中位数），
B1 对称用后 10 条。结果 dev-1 从 PASS 变 no_change（B0 从窗口中位数 ~0.94 降到前 10 条中位数
0.919，触发了连锁反应，具体机制未定位），已回退。p12（365 天跨度第 15 天 step）仍 FAIL。
请你给出不破坏 dev-1 的 B0/B1 改法，或论证 20% 窗口在隐藏包里是否真会踩到（早期变化是否常见）。

### P1-3 rise onset——未修，仍是最大弱点

`_rise_onset` 回推 lag 封顶 20 天；我试过提到 40 天，结果 seed 1 的 rise 从 8/20 跌到 6/20
（噪声斜率导致个别 case 回推过头），已回退到 20 天。
现状：合成 seed 1 的 rise 12 个 FAIL 里 10 个是 onset 错（标签对），多为偏晚 6–18 天；
p13（0.12 dex/90 天慢 rise）仍 FAIL（step_stable 62.96，标签+onset 全错）。
请你重点给 rise onset 的稳健做法：慢 rise 的锚点（连续 3 条升高）本身就晚 2–10 天，
回推的斜率估计又 noisy。dev-1 已偏早 3.1 天，再推可能出容差，需要两边都顾及的方法。

### P1-4 规则 A 边界——部分修好

- 候选 split 的 lo/hi 下限放宽：gap ≥1.0 dex（十倍）时允许 lo=1（单个 floor 读数）与 hi<3
  （2 条 active + 一堆 floor）；lo=2 时 gap ≥0.5 即可。p14b（14 active + 1 floor）通过。
- p14a（50 条全是 floor）仍 FAIL：全部读数在同一低簇里，没有任何间隔可切，数据本身无法区分
  “全是 floor”（0 active，应 insufficient）与“低基线 no_change”。请你确认：隐藏包里
  “全 floor”是否真有可识别的信号（例如绝对值门槛），还是这例在数据上不可判定。
  另：p14a/p14b 的构造已改为显式时间（不再依赖共享 rng 的 make_times 读数个数，
  否则读数个数漂移会让 truth 失效）。

### P1-5 重启瞬态后的持久 step——复测通过

v2 重写后 p15a（6 天瞬态衰减到 +0.4 step）与 p15b（15 天瞬态）均通过。
你第 1 轮的形态（6 天瞬态后 +0.4 → no_change）在我的三种抽样里未复现过；
v2 的 step_or_rise 相对门槛（8% 总升幅）也堵住了瞬态衰减被误判为 rise 的路。
请你在第 2 轮用你自己的构造再测一次 P1-5，若仍有反例请给出完整输入。

### P1-6 step onset 被前置 op block 拉早——已修，p16 通过

- late-change 分支对 step_stable 改用 `_refine_sharp` 找最大局部跳变（step 跳变 0.3–0.4 >
  op 跳变 0.2–0.25）。
- `_refine_sharp` 窗口放宽：左窗 ep_start−2 → ep_start−max(6, 3×w_light)，
  右窗 ep_start+max(4, 2×w_light) → ep_start+max(10, 3×w_light)。
  否则 step 在窗外无法评估。
- 效果：p16 onset 40.14 → 45.xx 通过；op-dense 标签对但 onset 仍偏早（40.27 vs 45），
  原因是 op block 与 step 合并成一个 run（间隔 < gap_break=4 天）且 step 在 _refine_sharp
  窗口边缘。请你看 op-dense 是否还有别的定位路子。

### P1-7 规则 C 时间计算——已修（并入 P0-4）

`_tail_rule_c` 的 pre_times 改用全部 active 时间戳。读码确认，r07 通过。

### P2——顺手清了两项，其余留待第 2 轮

- 已修：round(onset,4) 在 clamp 后可能舍出区间外——4 处 return 全部改为
  `_clamp(round(onset, 4), t[0], t[-1])`（先舍入再夹一次）。
- 已修：注释里的 s0xx 编号（s068、s084、s025、s039）全部改为按规则/形态描述。
- 未动（请在第 2 轮评估是否值得改）：`_smooth_grid` 稀疏处最近 7 条跨空档混合；
  `_refine_sharp` >120 条等距抽样可能跳过真 split；episode 合并阈值 2 天；
  n_elev==6 模糊区仍按 change 处理（RULES 说 ambiguous 应 excluded，但包已排除该区，
  改不改不影响分）；`_noise_sigma` 相邻差分 MAD 被日/周周期抬高；
  `_good_flags` 只处理单点 glitch；`_operating_levels_flat` 用 chg 上限 0.15 dex。

## 第 1 轮“没验”清单追补（逐项）

1. **gen.py 的 83/73 复跑——已备好，请你跑。** 生成器与评估脚本已推到 reference 分支
   （见下“复现套件”）：`scratch/gen.py`、`scratch/evaluate.py`、`scratch/repro-r1.py`、
   `scratch/repro-r1b.py`。请你用它们复跑 seed 1 与 seed 2（各 100 例），并报告逐标签分数。
   注意：gen.py 覆写 scratch/synth，换种子前先备份；seed 1 与 seed 2 的集合不同，
   报数必须注明种子。seed 1 旧 mask 基线 83、v2 是 75；seed 2 旧 73、v2 是 75。
   v2 的 seed 1 分数低于旧 mask，不是因为修坏了——旧 mask 恰好迎合合成器“几乎每例都塞
   floor 且单层”的分布；评审的无 floor step/spike 反例（step@40 5/5 挂）证明旧 mask
   有 RULES 级悬崖。请你判断：合成分数的下降是否可接受，还是我的新 mask 过严了。
2. **hidden 10 例——补不了。** 只能按规则推演，请你在第 2 轮多造边界反例。
3. **Python 3.13——我本地只有 3.12.3，评审环境是 3.12.11。** 代码只用 stdlib，
   3.12→3.13 无已知语义差异；30k 0.34 秒对 1.2 秒余量约 3.5 倍。请你若有 3.13 环境
   帮跑一次 dev 8 例 + 30k 计时；若没有，请明说，不要再列为“没验”。
4. **SULLI Windows——纠正：我的交接从未要求 SULLI。** 标签/onset 结论与机器无关。
   请勿再列此项。
5. **makefun check / transcripts 门禁——提交前我自己跑。** bundle 在我手里；第 2 轮
   不需要你跑 check，但如果你要看作者率，请说明需要什么文件，我发你。
6. **license_osi 实际 verdict——未验。** GitHub API 对仓库报 NOASSERTION，但 LICENSE 文件
   有 SPDX-License-Identifier: MIT；RULES.txt:71 说 GitHub 未识别时读根 license 文件，
   预计 pass。提交前我自己跑 makefun check 验证。
7. **30k 的 RSS / 1 GB 上限——我已补测：峰值内存约 21 MB**（resource 模块 ru_maxrss，
   30k 密集点），远低于 1 GB。两遍输出字节一致。
8. **n=4..30000 全边界 / fuzz——未做。** 请你写一个 fuzz 脚本（随机形状 + 随机 n），
   跑 v2 并报告崩溃/超时/非法输出；或告诉我你测不了的原因。
9. **输出文件权限——未在 grader 容器复现。** 本机 umask 022 → 0644；代码无显式 chmod。
   请你评估：grader 以另一用户读输出文件时，0644 是否够用；若需显式 chmod 请明说。
10. **hidden oracle 对边界形状的标签判定——补不了。** op block vs spike、5 天 block vs
    spike、6 条 tail vs ambiguous，这些只能按 RULES 文本判断。
11. **reference 分支 / 空 README 是否影响 intake——未验。** entry 是 main commit，
    reference 分支是交接，不在 entry commit 内；仓库树只有 main.py、LICENSE、
    .makefun/owner.json + 0 字节 README.md。提交前我自己跑 makefun check 验证。

## 复现套件（reference 分支，请你直接用）

- 生成器 + 评估：`scratch/gen.py`、`scratch/evaluate.py`（用法：`python3 scratch/gen.py 1`
  生成 seed 1，再 `python3 scratch/evaluate.py`；换种子前先备份 scratch/synth）。
- 你的 P0 反例 + P1 抽查：`scratch/repro-r1.py`（16 例，跑完打印 TOTAL；输入在
  `scratch/repro-r1/in/`，真相在脚本内）、`scratch/repro-r1b.py`（边界复查 12 例）。
- 公开例题复验：`scratch/check-dev.py`（跑 scratch/in/dev-*.in，对 kit 的
  examples/reference/dev-*.out 判分，打印 dev N/8）。
- 注意：repro-r1.py 用共享 rng（seed 1234），p11 的采样改动曾让后序 case 的 rng 状态漂移；
  p14a/p14b 已改为显式时间以免疫。请你跑套件时先核对 TOTAL，再逐例看。

## 请你做的事（第 2 轮）

1. 从 kit 独立复验 v2：dev 8/8、30k 计时、两遍字节一致（Python 3.12 即可，有 3.13 请加跑）。
2. 跑 repro-r1（应 12/16）与 repro-r1b，逐例确认；对仍 FAIL 的 p12、p13、p14a、r03（onset）
   给出新的反例或修复方向，重点是 P1-3 rise onset 与 P1-2 B0/B1（见上）。
3. 按 RULES 再造新的边界反例，重点覆盖：有限 ramp 的 onset 定位、慢 rise 的 onset、
   早期 step（B0 吸收）、全 floor / 稀疏 C / 长跨度短 spike。
4. 逐项清掉上面“没验”清单里你能补的（1、3、8、9），不能补的明说原因，不要留空。
5. 给出 verdict：CAN SUBMIT / NOT SUBMITTABLE，并列出 P0/P1/P2（若 CAN SUBMIT，请说明
   剩余的 p12/p13/p14a/r03 是否影响隐藏分，还是可接受的风险）。
6. 回复全文（不要概括），耗时不限。交接里不要写代码，只给反例、定位与修复方向。
