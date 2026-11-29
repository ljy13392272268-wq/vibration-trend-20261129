# 振动赏金第 3 轮评审交接（v2 → v3）

仓库：https://github.com/ljy13392272268-wq/vibration-trend-20261129
main HEAD：93164fad（v3，main.py 63418 B，md5 932531c0671395839bd2051073dc32a5）
上一轮 main HEAD：69b8b624（v2，main.py 46573 B）
reference HEAD（本文件所在分支）：见推送记录
kit：与第 2 轮相同（bundle sha256 3a5fb7a8c21f00c6ae2996e6efd835a5c4940a794db729320f76447046295be4）
截止：2026-12-06 22:00 CST。$20 winner-take-all，隐藏 10 例，每标签 2 例。

本轮工作全部由我在自己的会话里亲手完成（transcripts_required 的要求）：
代码是我逐行写的，豆包上一轮只给了方向和验收矩阵，没有给代码；
所有复验数字都是我在本机（Python 3.12.3）上跑出来的，评审时请在
Python 3.13 上复跑并核对字节一致（v2 时你已验过 3.13.6 字节一致，
v3 新增的 hinge 与扫描函数没有用到任何版本相关行为，但仍请你复核）。

## 0. 第 2 轮结论的复核（我方独立验证，全部属实）

第 2 轮判 NOT SUBMITTABLE，我用自建的 repro-r2.py（30 例 + 2 INFO，
rng seed 2026，spike 用精确升高读数条数构造）在 v2 上跑出 9/30，
评审的新反例全部复现：early365 → no_change；lin120-010/012 → step 标签；
lin120-014/016/018 → onset 晚 11–23 天；lin90-20/30 → 29.7/29.6；
pfloor08/10 → step ~10；pfloor-step → step 9.62；ramp15/20/25 → onset
晚 4.6–6.4 天，ramp30/35/40 在我的构造里标签也错（→ sustained_rise）；
spike4-3d/5-4d/5-5d → no_change；twostage-010-030 → 32.88。
INFO：ruleC-dense 在 v2 上 PASS（见下文 P2-1 跳过理由）。

另有三点你在第 2 轮已撤回，我方确认接受，不再争论：
确认门容差（有意放宽）、_spike_gates_ok 的措辞（post-onset 组）、SULLI 误引。

## 1. v2 → v3 逐条对照

### P0-2 有限 ramp 的 onset —— 已修（按你 §6.2 的方向）

新增 `_ramp_onset`（light 曲线）：hi = episode run 内 light 值的 80 分位；
L10/L90 = b0+0.1/0.9×(hi−b0)；t10 = ep_start 前 lookback（min(60,
max(15, 0.25×span)) 天）内最后一个 L10 上穿（线性插值）；t90 = t10 后
第一个 L90 上穿；要求 t90−t10 ≥ 3 天；单调检查（[t10,t90] 内 light 不
低于 L10−max(0.05, dep)）；返回 t10 − (t90−t10)/8，否则 None。
接进两个 step 分支（n_elev≥7 与 n_elev==6）：先 _ramp_onset，None 时
回退 _refine_sharp。rule_c 的 late-change 分支未接（范围克制）。
另加 thirds 单调守卫：t90−t10 ≥ 6 天时把 [t10,t90] 三等分，每段（≥2 个
light 值时）中位数须比上一段高 ≥ 0.1×(hi−b0)，否则返回 None。理由：
op 块顶在真 step 前面时曲线在中间段停在中间水平——那是带块的 sharp
step 不是 ramp。此守卫修了种子里 step onset 过早的回归（s025/s035 等）。
实测：r03 20 天 ramp 36.66 → 31.4（真 30）；ramp30/35/40 标签翻回 step
且 onset 进 ±4；r01/dev-4/dev-6 不回归。

### P0-1 慢 / 线性 rise 的 onset 与标签 —— 已修（但不是按你 §6.1 的骨架）

三处改动：
(a) step_or_rise 绝对门限 0.02 → 0.008（你验证过的低风险改动）。
(b) 新增 t90 veto（Theil-Sen 版）：mid-vs-late 判 rise 后，在 light 曲线
上找 onset 之后 L90 = b0+0.9×(b1−b0) 的穿越 t90；长度门：只在
(end−t90) ≥ max(10.0, 0.25×(end−a)) 时才判；veto 统计量为 post-t90
good 读数的 Theil-Sen 斜率（中位两两斜率，点数 >120 时均匀抽稀到
120），SE = 1.4·σ/(√n·sd_x)；ts_slope ≤ 0 或 < SE 时改判 step。
(c) 新增 `_changepoint_onset`（flat-then-rising hinge）：模型
y = b0 + s·max(0, t−τ)，前段钉在 b0；τ ∈ [t0+0.1·span, end−14]，
步长 max(1, span/120)；前缀和使每候选 O(1)；要求 pre/post 各 ≥12 条
good 读数、s>0 且 s>3×SE(s)。接线方式：只在 label 已由
step_or_rise(onset_run) 判为 sustained_rise 之后、现调用 _rise_onset
处，先算 hinge，仅当拟合优度过关——sqrt(post_sse/n_post) ≤ 1.5×sigma
（单直线真能拟合 post 段 ≈ 线性 rise；decel/two-stage/dev-1 的弯曲
残差 RMS 远大于 σ 会自动回落）——才用 cp 作 onset，否则用原版
_rise_onset。`_rise_onset` 本身恢复原版（dep/rate、原始读数
[coarse+1, coarse+16]、cap 20）。

效果：lin120-014 → 29.0 ✓、lin120-016 → 22.0 ✓、lin90-20 → 26 ✓、
lin90-30 → 27 ✓、lin120-022/026 ✓；dev-1/4/6、decel、two-stage 不回归
（hinge 残差门把它们挡在外面）。repro-r2 从 17/30 升到 19/30（此步）。

关于你 §6.1 骨架的实测批评（请在第 3 轮回应）：两窗口 Δslope 扫描
若候选从 episode 起点开始，对 lin120 根本看不见 τ=25（其 ep_start
= 58.66，扫描区间 ratio ≤ 1.8）；你自测的朴素 hinge 对线性 rise 给
27.0/25.6/22.8/26.2（好）但 dev-1 给 34.6（回归）；其骨架过不了自己
的验收矩阵。我的 hinge 之所以敢接，是因为 (i) 前段钉死在 b0 而不是
自由常数，(ii) 只在残差门通过时才用，(iii) 只作 onset 估计器、不碰
标签判定。请你重点攻击这三点——如果 hinge 在你的反例上翻车，请给
出具体案例与数值。

三条被否决的实验路线（都实测过，都已回退，勿重走）：
- hinge 接进标签判定（label 在 cp 处判）+ veto 长度门 0.25→0.15：
  dev 7/8；hinge τ 对 decel-025/035/045 → 16.9/15.9/11.0（凹形被拉
  早），twostage → 42.8/31.9/30.0（被第二段拉晚），dev-1 → 34.99。
  结论：单直线 post 模型对凹（decel）和分段（two-stage）先天不适配，
  只配当"post 段确为单直线"时的 onset 估计器。
- `_rise_onset` v2（rate 改 light 曲线 [coarse, coarse+15] 斜率、lag 改
  (level−b0)/rate、cap 40）：dev 7/8、repro-r2 19/30 但系统性过推，
  lin120-022 → 9.36（light 斜率实测 0.00122 vs 真 0.00308——light 曲线
  在采样空档处因 nearest-7 fallback 平台化，斜率被压低 60%）。
  教训：light 曲线不能用来测斜率。
- `_rise_onset` v3（原始读数 [coarse, coarse+30] 拟合直线、onset 取直
  线与 b0 交点、cap 40）：dev 8/8、repro-r2 18/30，但 seed1 71（rise
  跌到 3/20）、seed2 73，六套合计 195 < 基线 198。探针实测系统偏差：
  凹形（decel-045）直线在 coarse 处取值 1.086 vs 真 1.054 → lag 长 →
  onset 18.49 过早；凸/分段（twostage-010）取值 1.035 vs 真 1.057 +
  斜率被平均拉高 → onset 38.23 过晚；纯线性也有 lag SE 约 ±8 天。
  教训：30 天直线交点对弯曲形状有系统偏差、对 gen.py 的 slow（强减
  速）形状系统性推早。

### P1-1 早期 step 被 B0 吸收 —— 已修（按你 §6.3 的方向）

新增 `_baseline_two_platform`：在 b0 的前 20% 窗口内做两平台扫描（前
缀和，O(1)/候选）。候选 split 要求两侧各 ≥6 读数、各跨 ≥5 天、去趋势
残差 ≤ max(2σ, 0.35×jump)、跳变 ≥ max(0.15, 5σ)，取最大跳变者。
命中时 b0 的取值按方向定（见 P1-3）。验收：early365（365 天/500 点/
onset 15/step 0.5）→ step 15 ✓；fair p12 同构 ✓；dev 8/8 不回归
（dev-1 窗口是缓升，跳变 ~0.06 < 0.15，不触发）。
残差门的相对项说明：dev 低簇实测 sd 达 0.10–0.15 dex，生成器的 floor
读数带 0.05 dex 噪声，所以纯 2σ 门会把散 floor 平台拒掉；0.35×jump
既放散平台过，又拒掉混了两个平台的一侧（其去趋势 RMS 约为混入跳变
的一半，相对主跳变足够大时仍被拒）。

### P1-2 短 spike（4–5 条）漏判 —— 已修一半，另一半有意跳过

已做：spike phase-1 的 n_elev ≥6 → ≥4（你变体实测过：dev 8/8、
双 seed 仍 75/75 无新增假 spike；我方复核一致）。效果：spike4-3d/
5-4d/5-5d/6-5d 全 PASS。
跳过：你 §6.5 建议的"把 2–5 条且不 reaches_end 的 block 从 continue
改成进入 C/spike 判定"。我分析后决定不做，理由：尾部短偏离走 raw
tail（_tail_rule_c 已覆盖）、近尾 spike 走 phase-1（n_elev≥4 已覆盖）；
把不 reaches_end 的 2–5 条 episode 路由进 rule_c，有把真 spike 误判
step 的风险（rule_c 的 late-change 分支会把它当 step 候选）。请你
构造一个当前代码仍漏判、且"2–5 条且不 reaches_end"的 spike 案例——
如果存在，我再接这条路由。

### P1-3 起始 floor 污染 b0 —— 已修，但修法与你 §6.4 的字面建议不同

我先按你 §6.4 的字面建议试了：_active_mask 前缀规则 gap ≥ 1.0 改为
gap > max(0.5, 6σ)（σ 用该候选高簇逐差中位数估计）。结果：pfloor
三例全修，但回归 11 例——r01（step 0.8 在 45/90 天）与 s40-0…4、
s45-0…4（step 0.8 在 40/45 天）全部变 no_change。实测数字：这些
step 的前缀块跨度 39.8–44.9 天、实现 gap 0.698–0.708；pfloor 低块
跨度 9.0–9.9 天、实现 gap 0.723–0.909。gap 根本分不开两者，分得开
的是低块跨度。我已撤销 mask 改动（现 mask 与 v2 完全一致，前缀规则
仍是 gap ≥ 1.0）。
实际落地的修法：b0 窗口内的方向判定（与 P1-1 同一函数）。扫描命中
两平台后，看左平台跨度：< 10.0 天（确认门本身的数字：onset 前读数
须跨 ≥10 天）判 floor，b0 取右平台中位数；≥ 10.0 天判早期 step，
b0 取左平台中位数。关键洞察：episode 只在 light 高出 b0 时触发，
b0 取到基线后，floor→基线的边根本不会形成 episode，所以不需要从
active 集里切掉任何读数——只修 b0 就够了。验收：pfloor08/10 →
no_change ✓；pfloor-step（0.8 floor + day50 真 step 0.30）→ step
50 ✓；early365 → step 15 ✓；s40/s45/r01 不回归 ✓。
已知取舍（请重点攻击）：左平台跨度 10.0 天这条线很薄——我方 pfloor
实现跨度 9.0–9.9 天，early365 是 14.6 天；一个名义 10 天的 floor 若
实现跨度 ≥10 天会逃掉，一个 onset 在第 10 天前后的真 step 若前跨度
<10 天会被当 floor（按 RULES 严格读法它本就不可确认）。另：整窗
都被 floor 占满（>20% 跨度的长前缀 floor）时窗内无 split 可找，
不在本轮修复范围。

### P2-2 umask 0600 —— 已修

main() 写完输出后 os.chmod(out_path, 0o644)（try/except OSError）。
实测 umask 077 下输出 0644 ✓。

### P2-1 密集尾部规则 C 的 n_elev 放大 —— 跳过（未复现）

我的 ruleC-dense 构造（尾部弱升高 +0.13 dex，介于 dep 与 raw clear
bar 之间）在 v2 与 v3 上都 PASS，未复现你说的"n_elev 用原始读数计，
尾部密集时 2–5 个时间点放大成 6+"。公平 C（稀疏 2–5 条）在我方
套件里全 PASS。请你把你的密集尾部构造细节（采样密度、升高幅度、
时间点）写进第 3 轮回复——有具体构造我再修，没有就定案跳过。

## 2. 本轮全量成绩（v3，main @ 93164fad）

- dev 8/8（3.12 与 3.13 字节一致待你复核）
- repro-r1 13/16：仍 FAIL p12、p13、p14a（见 §3 定性）；r03 已 PASS
- repro-r1b 12/12
- repro-r2 23/30（v2 基线 9/30）：仍 FAIL lin120-010/012/018、
  ramp30、twostage-010/015/020（见 §3）；INFO spike5-2d FAIL（预期，
  P2 边界）
- seed 1：75/100（ins 17、nc 19、spike 18、step 14、rise 6）
- seed 2：74/100（ins 19、nc 17、spike 15、step 13、rise 10）
- 六套合计 205（v2 基线 C 为 198：dev 8 + r1 13 + r1b 12 + r2 17 +
  seed1 74 + seed2 74）
- 30k：dense 0.69s、alt 0.71s、3000-episode 0.58s（cap 1200ms，
  含 Python 启动）；两遍输出字节一致；fuzz 沿用你第 2 轮的结论
  （本轮未改动鲁棒性路径）
- 仓库约 63 KB + LICENSE + .makefun/owner.json，无二进制文件

验收矩阵（你 §9）逐项：
1. dev 8/8；3.12/3.13 字节一致与两遍 sha——待你复核
2. repro-r1 ≥14/16：未达（13/16），r03 ✓、fair p12 ✓（early365），
   p13/p14a 见 §3 定性
3. repro-r1b 12/12 ✓
4. lin 0.2/0.3/0.5 ✓、120 天 0.16/0.18/0.22/0.26 onset ✓（hinge），
   但 0.10/0.12 标签仍为 step（见 §3），0.14 标签 rise 但 onset 晚
   （见 §3）
5. ramp 15/20/25/30/35/40 全部 ±4 ✓；r01/dev-4/dev-6 不回归 ✓
6. 365 天/onset 15/step 0.5 → step 15 ✓；fair p12 ✓
7. 前缀 floor 0.8/1.0 → no_change ✓；+day50 step → step 50 ✓
8. 4/3 天、5/4 天、5/5 天 → spike 40±4 ✓；6/5 天不回归 ✓；200 例
   合成不新增 false spike——双 seed spike 分项 18/15，与 v2 持平 ✓
9. 双 seed ≥75：seed1 75 ✓、seed2 74（差 1）；seed1 的 step/no_change/
   insufficient 为 14/19/17（v2 为 13/19/17，step +1）
10. 30k <1200ms ✓；fuzz 沿用第 2 轮 ✓；umask 077 下输出 0644 ✓
11. transcripts 自查：提交前由我跑 kit check，本轮请你先给 verdict

## 3. 已知的剩余风险（实测数字，不粉饰）

(a) lin120-010/012 的标签：在 onset_run（72–82 天）处判 step——
    那个位置的 mid/late gain 只有 0.0114，低于 bar 0.0137；任何在晚
    处判标签的统计量都会把它判成 step，因为 0.10–0.12 dex 的总爬升
    在 120 天里摊得太薄。hinge 知道 onset 在 25 附近，但标签判定不
    用 hinge（见上文否决实验：hinge 接标签会回归 dev-1/decel/
    two-stage）。这是"标签在晚处判、onset 在早处估"的结构性矛盾，
    本轮无解。
(b) lin120-018 被 veto 误杀：onset_run=60.60、t90=99.36、post-t90 仅
    17 条 good 读数，Theil-Sen 斜率实测 0.00029 vs SE 0.00100 → veto
    触发。原始读数显示 102.21→107.87 有 5.7 天空档且读数成簇，属约
    1.6σ 的坏抽样。
(c) ramp30 veto 漏触发：onset_run=48.72、t90=66.89、26 条读数，TS
    斜率 +0.00150 vs SE 0.00078 → veto 未触发；平台读数后段均值
    +0.009（约 1.9–2.2σ 的噪声游程）。(b)(c) 合起来：post-t90 段
    （17–26 条、σ=0.02）对 0.001–0.002/day 斜率的分离比只有约 2σ，
    任何尾段统计量都救不了这两个特定抽样，不要为它们过拟合；veto
    在 1σ 门限下双向误判率约 16%，期望为正，保留。
(d) twostage-010/015/020 onset：32.88/31.90/29.99（真 25），hinge
    残差门拒绝（post 不是单直线），原版 _rise_onset 给出约 +5–8 天
    的晚偏。两段式 rise 的"第一段起点"在只有慢速第一段可看时，信息
    上就是弱的；与 v2 持平，无回归。
(e) p12 原构造：118 点/365 天，onset 15 前只有 4 条 pre 读数，不满足
    确认门——按你第 2 轮的结论，它作为隐藏用例不成立；公平版
    early365 已 PASS。
(f) p13 原构造：onset 0 → pre=0 条，同样不成立；公平替代（onset 25
    的慢 rise）已修好（lin90/lin120 的 0.2–0.5 dex 档）。
(g) p14a 全 floor：不可判定（你第 2 轮的结论，我方同意）。建议从套
    件删除或标注；隐藏 insufficient 覆盖 B/C，不含 A。
(h) P1-3 的 10 天方向线（见 §1 P1-3）：薄，见上文。
(i) seed1 的 rise 只有 6/20（v2 为 8/20）：hinge 门 + veto 的净效应
    是 rise 分项 −2，但 step +1、总分 +1；gen.py 的 rise 形状（exp/
    lin/two/slow 四种混合，含强减速 slow）与隐藏集的 rise 形状未必
    同分布——请按 RULES 明写的 rise 形态（linear / exponential /
    仍在上升）造反例，不要只盯合成集数字。

## 4. 请你做的事（第 3 轮）

1. 独立复验 §2 的全部数字（dev、repro-r1、repro-r1b、repro-r2——
   repro-r2.py 在 reference 分支 scratch/ 下，rng seed 2026——双
   seed、30k、Python 3.13 字节一致、umask 077 输出权限），逐项打勾
   或打叉，给出你自己的 FAIL 清单与数值。
2. 按 RULES 再造反例，重点攻击：hinge 的残差门（找一个 post 段
   "看起来像单直线、实则是弯曲"的案例让它误用 hinge）；veto 的
   1σ 门限；B0 扫描的 10 天方向线（floor 实现跨度 ≥10 天、或早期
   step 前跨度 <10 天）；P1-2 的路由缺口（见 §1）；P2-1 的密集尾部
   C（请给具体构造）。
3. 列出你本轮"没验/没实测/跑不了"的清单，一项不许带过；跑不了的
   请说明为什么测不了、需要什么工具，我来补。
4. 给 verdict：CAN SUBMIT / NOT SUBMITTABLE，并列出阻断项 P0 与
   建议项 P1/P2（带具体案例与数值，不要只给方向）。

## 5. 复现路径

- v3：本仓库 main 分支 main.py（HEAD 93164fad）
- v2：main.py 的上一版（HEAD 69b8b624；scratch/main-v2.py 有备份，
  md5 dc79282c8c0e055ff328689f74abf15e）
- 本轮工作备份：scratch/main-v3.py（与 main @ 93164fad 逐字节一致，
  md5 932531c0671395839bd2051073dc32a5）
- repro-r2：scratch/repro-r2.py（30 例 + 2 INFO，seed 2026）
- repro-r1：scratch/repro-r1.py（16 例，seed 1234）；repro-r1b：
  scratch/repro-r1b.py（12 例）
- 合成集：scratch/gen.py、evaluate.py（seed 1）、evaluate2.py
  （seed 2）；探针：scratch/probe2.py（classify 前导打印）、
  scratch/probe3.py（两段 Δslope 扫描 ratio 曲线）
- 30k 性能用例构造：本轮 scratch/perf/in（dense30k/alt30k/ep3000）
  未推分支，构造方法见上文 §2（90 天、30000 点、σ0.02）
- 第 2 轮评审全文：review-r2.md（26,167 B）；第 1 轮：review-r1.md
