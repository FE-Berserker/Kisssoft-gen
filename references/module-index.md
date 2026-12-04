# 模块 → 脚本 → 落点 索引

金样 / 快照路径均相对 pyffalo checkout 根（由 `scripts/pyffalo_root.py` 解析）。「权威文档」= pyffalo 仓内该模块公式链与机制坑的记录处；本表不复制内容，只给坐标。KISSsoft 官方算例的逐案全量清单（哪个模块有哪些 example 文件）另见 `example-catalog.md`。

| 模块 | 脚本（scripts/） | pyffalo 组件 | 金样 / 快照 | 权威文档 |
| --- | --- | --- | --- | --- |
| Z90 V 带 | gen_v_belt_kdb_kisssoft.py（DinIdK 四标量 COM 扫描）；kisssoft_com_probe / _scan / _catalog.py（探针 / 18 工况扫描 / 目录扫描） | VBeltDrive | `tools/data/kisssoft/v_belt_kdb.csv`、`tools/data/z90_dat/` | docs/specs/vbelt-z90.md、vbelt-z90-m2.md |
| Z91 同步带 | harvest_kisssoft_z91.py（KDB Z091NORM + dat 插值表离线收割） | SynchronousBeltDrive | `tools/data/belt_sync_source.json.gz`、`tests/golden/synchronous_belt/` | docs/specs/synchronous-belt.md、sync-belt-pulley-3d.md |
| Z92 滚子链 | parse_kisssoft_kdb.py（Z092TYP 快照）、gen_roller_chain_power_kisssoft.py（功率断点 COM 扫描，`--dry-run` 离线） | RollerChainDrive | `tools/data/kisssoft/roller_chain_{profiles,power_curve}.csv` | docs/specs/roller-chain.md、roller-chain-m2.md |
| W10 轴强度 | harvest_kisssoft_w10.py（probe / section / scan-shoulder / scan-const / scan-size / scan-surface） | ShaftStrength、ShaftBeam | `tools/data/din743/*`、`tests/golden/shaft_strength/` | docs/specs/shaft-strength-w10.md |
| W50/W51 轴承寿命 | gen_kisssoft_w50.py（金样 + aISO/eC 曲面扫描） | DeepGrooveBallBearing / CylindricalRollerBearing / TaperRollerBearing | `tests/golden/bearing_life/` | docs/specs/bearing-life-w50w51.md |
| W70/W7C 滑动轴承 | gen_plain_journal_kisssoft.py、gen_plain_thrust_kisssoft.py（均带 `--scan` 特性扫描） | PlainJournalBearing、PlainThrustBearing | `tools/data/plain_bearing/*.json.gz`、`tests/golden/plain_bearing/` | docs/specs/plain-bearing.md |
| K14 赫兹接触 | gen_hertz_k14_kisssoft.py（`--scan` δ 扫描存证） | HertzContact | `tools/data/hertz_k14/norden_scan.json`、`tests/golden/hertz/` | docs/specs/k14-hertz.md |
| M40 螺栓 VDI 2230 | gen_bolt_m40_kisssoft.py（金样）、scan_bolt_m40_kisssoft.py（63+ 变体标定扫描） | Bolt、BoltJoint、FlangeBolt | `tools/data/bolt/m40_scan.json.gz`、`tests/golden/bolt/` | docs/specs/bolt-kisssoft-m40.md |
| M60 Hirth 齿盘 | gen_hirth_coupling_kisssoft.py（`--profile` 目录 99 行快照） | HirthCoupling | `tools/data/hirth_coupling/voith_profile.csv`、`tests/golden/hirth_coupling/` | docs/specs/hirth-serration-m60.md |
| M10 圆柱过盈 | gen_interference_fit_kisssoft.py（2026-10-12 新建：官方算例 01/02 两案 206 键，变量名录 = rpt/M010*.RPT 花括号集 227 键；含死键/派生快照四探针甄别） | InterferenceFit | `tests/golden/interference_fit/kisssoft_m10.json` | docs/KISSSOFT.md 单层过盈节 |
| Z11 单圆柱齿轮 | gen_single_gear_kisssoft.py（2026-11-26 新建：官方 25 案，每案 COM GetVar 107 结果键全精度 + 英文公制报告 `rpt/Z011Le0.RPT` 经 `ReportWithParameters(…, 0, 0)` 出 RTF、`rtf2text.py` 转文本并解析为 rows/notes；带算例名前缀参数 = 试跑写 %TEMP%；每案第二个 COM 会话把变体文件的 `ZR[0].KM.k` 置 0 触发自动选跨齿数，KM 族结果落 `auto_k`——文件保存的 KM.k 是沿用值，不是自动规则）；kisssoft_toothform_export.py（2026-11-27 新建：COM `CallFunc("CalculateToothForm")→("ExportToothForm")` 导出齿形坐标点列，`ZF.snTol/dTol` 选公差位；导出随机崩 → 新服务重试；`harvest` 收 01/16 两案过渡曲线点列）；rtf2text.py（KISSsoft RTF 报告 → 纯文本，通用） | SingleGear | `tests/golden/single_gear/kisssoft_z11.json`（标量 25 案）、`tests/golden/single_gear/kisssoft_z11_toothform.json`（齿形点列 2 案）、`tests/golden/single_gear/kisssoft_z11_k_rule.json`（跨齿数自动规则 315 点，COM 扫描固化） | docs/KISSSOFT.md「Z11 单圆柱齿轮金样对账专项」（report-only 键清单、内齿轮符号、两阶段报告取节、齿形导出机制⑧、已知偏差表）；references/com-mechanics.md「跨齿数 KM.k」「齿形导出」节 |
| M1B 圆锥过盈 | gen_conical_fit_kisssoft.py | ConicalInterferenceFit | `tests/golden/conical_fit/` | docs/specs/conical-interference-fit-m1b.md |
| Z012 圆柱齿轮副 | gen_gear_pair_kisssoft.py（2026-11-30 新建：官方 30 案 Tier A 20 / B 10 + 01 的 7 个文件变体 `::hob / ::hob_topping / ::hob_prot / ::shaper / ::k0 / ::iso1995 / ::gear2C`，共 38 案；一案一 COM 子进程（`--worker`），GetVar 全精度白名单 2705 名（含 `KM.*` 等报告外键），每键必存（取不到记 None）；未改动的案原位加载官方存档（06a 依赖 W10 侧车文件），变体写 UTF-16 单 BOM 副本；`_setkey` replace-all（Z12 同键可出现两次）；`--discover`（01 全量发现）/ `--trial N` / `--only` / `--keymap`；全部 Tier A/B 案 CalculateRetVal=True 才一次性写盘；金样只存 JSON，RTF 不入库） | GearPair | `tests/golden/gear_pair/kisssoft_z12.json` | docs/specs/gear-pair-z12-kisssoft.md（worktree gear-pair-z12-kisssoft）、docs/KISSSOFT.md Z12 节；references/com-mechanics.md「YF 公差态」「齿条基本齿廓 DBID」节 |
| Z014 行星轮系 | gen_planetary_gear_kisssoft.py（2026-12-03 新建：官方 4 案 Tier A 1 / B 3（01a 失准 `KHbVariant=3` 入严格集、02 AGMA 与 03 斜齿仅存证）+ 01 的 5 个文件变体 `::sun_hob / ::sun_hob_topping / ::planet_shaper / ::ring_rack / ::iso1995`，共 9 案；复用 gen_gear_pair_kisssoft 的存档 / COM 通用件（`read_z12`/`setkey`/`write_z12`/`kill_com_leftovers`），GetVar 名录 7317 = Z12 目录 `z12_report_vars.json` 索引重映射（`ZR[0]`→`ZR[0..2]`、`ZPP[0]`→`ZPP[0..3]`、`ZP[0]`→`ZP[0..1]`）+ 存档键 + 显式补 `KM.sn/Wk/MdK`（Z12 目录没有）；RPT `Z014L*0.RPT` 花括号变量仅 122 个不够用；索引映射 ZR[0] 太阳轮 / ZR[1] 行星轮 / ZR[2] 内齿圈（z、x 取负）、ZP[0] 太阳-行星副 / ZP[1] 行星-内齿圈副（a 取负）、ZPP[0..3] = 太阳|副 1 / 行星|副 1 / 行星|副 2 / 内齿圈|副 2；行星轮数 `INP04Ein.AnzZwiR`、交替弯曲 YM=`ZR[1].Fuss.Kwb`（`KwbVariant=0` 时内核回算，改文件无效）；布尔键只认小写 `false`；`PinionCutter.dFa0` 是成形圆，名义齿顶圆用 mn·(z0+2(haP0+x0))） | PlanetaryGear | `tests/golden/planetary_gear/kisssoft_z14.json` | docs/KISSSOFT.md Z14 节、docs/specs/planetary-gear-z14-kisssoft.md（worktree planetary-gear-z14-kisssoft） |
| M1C 夹紧连接 | gen_clamp_connection_kisssoft.py（**新收割器标准骨架**） | ClampConnection | `tests/golden/clamp_connection/` | docs/specs/clamp-connection-m1c.md |
| M2A 平键 | gen_key_joint_kisssoft.py（`--scan-klambda` 672×2 曲面、`--profile` DIN 6885 剖面） | KeyJoint | `tools/data/key_joint/`、`tests/golden/key_joint/` | docs/specs/key-joint-m2a.md |
| M2D 多边形轴 | gen_polygon_shaft_kisssoft.py（`--sections` 截面量 + Wp 扫描、`--profile` DAT 剖面） | PolygonShaftJoint | `tools/data/polygon_shaft/`、`tests/golden/polygon_shaft/` | docs/specs/polygon-shaft-m2d.md |
| M2E 半圆键 | gen_woodruff_key_kisssoft.py（`--scan-dt` 288 行、`--profile` DAT 剖面） | WoodruffKeyJoint | `tools/data/woodruff_key/`、`tests/golden/woodruff_key/` | docs/specs/woodruff-key-m2e.md |
| K15 直线驱动 | gen_linear_drive_kisssoft.py（官方算例 07 + 54 文件变体；螺纹行六键成套覆写、Tflag 转矩反推、λ<20 短螺杆分支） | LinearDrive | `tests/golden/linear_drive/` | docs/specs/linear-drive-k15.md |
| K17 塑料件 | gen_plastics_manager_kisssoft.py（官方算例 09 + 45 变体共 46 案；统计三法×dp 矩阵 / 合成案消歧 κ / 试验齿轮几何变体 / 传热矩阵 / 齿面失效；UTF-16 变体 `key=value¶\r\n` 行结构正则锚定替换、单 BOM） | PlasticGearTestSN | `tests/golden/plastic_gear/` | docs/specs/kisssoft-k17.md |
| Z70 锥齿轮 / 准双曲面 | gen_bevel_gear_kisssoft.py、gen_hypoid_gear_kisssoft.py | BevelGearPair、HypoidGearPair | `tests/golden/bevel_gear/`、`tests/golden/hypoid_gear/` | docs/specs/bevel-hypoid-z70.md |
| F20 拉伸弹簧 | gen_extension_spring_kisssoft.py（`--scan-wire` 线材松弛 LSQ、`--golden`） | HelicalTensionSpring | `tools/data/spring_wire/wire_harvest.json`、`tests/golden/extension_spring/` | docs/specs/extension-spring-f20.md |
| F30 腿簧 | gen_leg_spring_kisssoft.py | LegSpring | `tests/golden/leg_spring/` | docs/specs/leg-spring-f30.md |
| F50 扭杆弹簧 | gen_torsion_bar_kisssoft.py | TorsionBarSpring | `tests/golden/torsion_bar_spring/` | docs/specs/torsion-bar-f50.md |
| 例库镜像 | gen_kisssoft_examples.py（官方算例 → `examples/kisssoft/`，`--run` 逐例验证） | — | `examples/kisssoft/**` | docs/specs/kisssoft-examples.md |

## 无常驻收割器的模块（对账经一次性探针，记录在 pyffalo 文档）

| 模块 | 说明 | 金样 | 权威文档 |
| --- | --- | --- | --- |
| Z09A / M02B / M02C 花键 + AGMA 6123 | 对账期探针为 tmp 一次性脚本（`spline_com_dump*.ps1` 等，tmp 不入库，重跑再生） | `tests/golden/spline/kisssoft_spline.json` | docs/KISSSOFT.md「花键专项对账」「AGMA 6123-C16 专项」 |
| M010 多层过盈 | 常驻收割器无（探针在 pyffalo tmp/spline_recon，M010 对账会话）；**主压力/安全系数键已由 M10 收割器顺带钉死**（`m01r.p[0..2]` / `m01r.si[0..2]` 与单层件同键同义，可交叉复核） | `tests/golden/interference_fit_multi/kisssoft_m010_02.json` | docs/specs/multi-interference-fit.md |
| DIN 5466 | step-0 探针走通后**缓建**（无 ground truth） | — | docs/KISSSOFT.md「DIN 5466 路径」 |
| K10 公差/配合 | 2026-10-12 COM 冒烟 + 组件对账完成（探针为 pyffalo tmp 一次性脚本）：模块正常运行（官方算例 CalculateRetVal=True）；**公差带代号不在 COM 侧展开**（哨兵回显 + ObTol<UntTol 自动交换），对账用存档已展开偏差（H7 锚点 pyffalo 逐位一致）；全矩阵对账经 isofits/GB/Δ 表三源完成，pyffalo 侧 p/u/t/m/M/P/T/U 表错误已随 task/tolerance-table-fix 修正入 main（04c044f1） | — | 本仓 com-mechanics.md「GUI 侧输入展开不因 COM 计算触发」 |

后续新模块的收割器**写进本仓 scripts/ 并更新本表**，不再回 pyffalo tools/。
