# fissionyield — 235U 裂变产额模拟与衰变演化

基于 Geant4 的 ^235^U 中子诱发裂变产额模拟程序，提供基于 ROOT 的产额分析，以及基于 ENDF/B-VIII.1 和 Bateman 方程的辐照/冷却核素演化与活度-时间绘图后处理。

###########################################################################################################
## 目录结构

```text
fissionyield/
├── fissionyield.cc          # Geant4 主程序入口
├── fissionyield.exe         # Windows 统一启动器（预编译）
├── launcher/                # 启动器源码、配置示例与说明
├── CMakeLists.txt           # 编译配置
├── run.mac                  # Geant4 宏（物理配置、事件数）
├── init_vis.mac             # 交互式可视化宏
├── include/  src/           # Geant4 用户类
├── build/                   # 编译产物与可执行文件 fissionyield
├── runs/                    # 每次模拟的输出目录
│   └── <run_name>/          # 目录名由用户自定（如 my_run）
│       ├── fission_yield.csv / mass_chain_yield.csv / fission_yield.root
│       └── log.out
├── data/endf/decay-version.VIII.1.tar.gz   # ENDF/B-VIII.1 衰变子库
├── dataanalysis/            # ROOT 绘图程序
│   ├── plot_yield.cc        # 单文件产额图
│   └── plot_compare.cc      # 两文件对比图
└── decay_evolution/         # 独立的 ENDF + Bateman 后处理
    ├── decay_evolution.py   # 核素库存演化（辐照 + 冷却）
    ├── chain_activity.py    # 核素原子数/活度-时间曲线
    ├── requirements.txt     # Python 依赖
    └── slayer/              # ENDF 解析与 Bateman 求解
```
###########################################################################################################


###########################################################################################################
## 环境与编译

需要：Geant4 11.5.0（`FTFP_BERT_HP`、`G4ENSDFSTATE`、`RadioactiveDecay`）、CMake ≥ 3.16、ROOT（绘图）、Python 3 + PyTorch + matplotlib（后处理）。

```bash
python3 -m pip install --user torch --index-url https://download.pytorch.org/whl/cpu
python3 -m pip install --user matplotlib

cd /home/cynic/geant4/g4work/fissionyield
cd build && cmake .. && make -j
```

### Windows 统一启动器（`fissionyield.exe`）

项目提供预编译的 Windows 控制台启动器 `fissionyield.exe`（源码在 `launcher/`）。它**不包含 Geant4/Python 运行时**，只负责检测本机已安装的 Geant4 与 Python、设置 Geant4 数据环境变量并分发命令：

```bat
fissionyield.exe sim 1000
fissionyield.exe vis
fissionyield.exe decay --yield-file runs\my_run\fission_yield.csv --cooling-time "10 min" --total-fissions 1e18 --out-dir runs\my_run
fissionyield.exe chain --yield-file runs\my_run\fission_yield.csv --chain Sr-90 --out-dir runs\my_run
fissionyield.exe env
fissionyield.exe help
```

前置条件：Windows 已安装 Geant4（含 `bin/`、`share/Geant4/data/`）、已编译得到 `build\fissionyield.exe`、Python 已安装 torch/matplotlib。路径可通过环境变量（`FISSIONYIELD_HOME`、`GEANT4_PREFIX`、`PYTHON_EXE`、`FISSIONYIELD_GEANT4_EXE`）或复制 `launcher/fissionyield.ini.example` 为 `fissionyield.ini` 配置；详见 `launcher/README.md`。
###########################################################################################################


###########################################################################################################
## 物理模型

整体分为 Geant4 裂变模拟和 ENDF/Bateman 时间演化两段：Geant4 生成裂变碎片的**初始（独立）产额**；时间演化使用独立的 ENDF/B-VIII.1 衰变数据和 Bateman 方程，不复用 Geant4 内部 RDM 的随机衰变历史。

### 1. Geant4 裂变模拟

- **初级中子源**：`PrimaryGeneratorAction` 按麦克斯韦分布 `f(E) ∝ sqrt(E)·exp(-E/kT)` 抽样能量，`kT = 0.0253 eV`，在 1 MeV 处截断；空间上为 `z = -1 mm` 处直径 30 mm（半径 15 mm）的均匀圆形面源，方向固定 `+z`。
- **靶**：`DetectorConstruction` 中为纯 ^235^U 圆柱靶，半径 4.5 mm、厚度 0.1 mm（半厚度 0.05 mm）。
- **物理列表**：`FTFP_BERT_HP`，通过 `/process/had/particle_hp/produce_fission_fragment true` 开启 HP 模型裂变碎片产生。
- **裂变事件计数**：`SteppingAction` 在过程名包含 `Fission` 时调用 `CountFission()`，得到总裂变数 `N_fission`。
- **碎片链统计**：`TrackingAction` 识别初级裂变碎片并跟踪 β/α/IT 等 `RadioactiveDecay` 子核，统计：
  - 初级（独立）碎片计数 `primary_count`
  - 链经过核素的计数 `chain_member_count`
  - 衰变链末端计数 `chain_end_count`（未被 `RadioactiveDecay` 终止的核素）
- **多线程合并**：worker 线程局部统计由 `RunAction::EndOfRunAction` 合并到主线程后统一写出 CSV/ROOT。

产额定义（均为每次裂变的归一化产额）：

```text
独立产额   Y_ind(Z,A)  = primary_count(Z,A)      / N_fission
累积产额   Y_cum(Z,A)  = chain_member_count(Z,A) / N_fission
链末端产额 Y_end(Z,A)  = chain_end_count(Z,A)     / N_fission
质量链产额 Y_mass(A)   = Σ_Z Y_ind(Z,A)
```

质量链产额利用 β/IT 衰变不改变质量数 `A` 的性质，按 `A` 汇总初级碎片。

### 2. ENDF/B-VIII.1 + Bateman 时间演化

`decay_evolution/decay_evolution.py` 的流程：

1. 读取 `fission_yield.csv` 的 `independent_yield` 作为每次裂变的独立产额 `Y_i`；
2. 解析 ENDF/B-VIII.1 得到半衰期 `T_1/2`、衰变常数 `λ_i = ln(2)/T_1/2` 和衰变分支比 `b_{j→i}`；
3. 求解 Bateman 方程：

```text
dN_i/dt = R·Y_i - λ_i·N_i + Σ_{j→i} b_{j→i}·λ_j·N_j
```

其中 `N_i` 为核素原子数、`R` 为恒定裂变率（fissions/s）、`Y_i` 为独立产额、`λ_i` 为衰变常数、`b_{j→i}` 为母核 `j` 到子核 `i` 的分支比。

4. **辐照阶段**（`0 → t_irr`）：恒定裂变率 `R` 产生核素并同时衰变，得到 `N(t_irr)`；若 `t_irr = 0`，直接取 `N_i = Y_i × N_fission_total`；
5. **冷却阶段**（`t_irr → t_irr + t_cool`）：关闭产生项 `R = 0`，解析演化到 `N(t_cool)`，活度 `A_i = λ_i·N_i`。

求解器 `ExactBatemanSolver` 沿衰变 DAG 拓扑排序并解析递推 Bateman 解，对长/短寿命混合网络保持数值稳定和原子数守恒；与高精度矩阵指数对比在核对链上相对误差约 `1e-13`。ENDF 缺少数据的个别产额核素按稳定核素保留并警告；默认亚稳态合并到基态，`--include-isomers` 时按 `(Z,A,state)` 分开解析；放出的 n/p/α 不单独作为核素统计。
###########################################################################################################


###########################################################################################################
## Geant4 模拟

输出文件写入**当前工作目录**，建议每次运行使用独立的 `runs/<run_name>/` 目录（目录名可自定，如 `my_run`、`maxwell_1e8`）：

```bash
cd /home/cynic/geant4/g4work/fissionyield
mkdir -p runs/my_run && cd runs/my_run

../../build/fissionyield              # 默认 100000 个中子
../../build/fissionyield 1            # 指定事件数
../../build/fissionyield ../../run.mac  # 按宏中的 /run/beamOn
```

`run.mac` 关键设置：`produce_fission_fragment true` 开启 HP 裂变碎片产生；`thresholdForVeryLongDecayTime 1.0e+60 year` 保证碎片完成衰变链；`/run/beamOn` 控制事件数。

### 裂变详细日志

由环境变量控制（只影响自定义 `[FISSION]`/`[CHAIN]` 日志）：

```bash
FISSION_LOG=1 ../../build/fissionyield 10          # 默认记录前 10 个事件
FISSION_LOG=1 FISSION_LOG_EVENT=3 ../../build/fissionyield 10
FISSION_LOG=1 FISSION_LOG_MAX_EVENTS=100 ../../build/fissionyield 100
```

### 交互式可视化

需要图形界面；使用 `--vis` 启动并自动加载 `init_vis.mac`：

```bash
./build/fissionyield --vis                     # 项目根目录运行
../../build/fissionyield --vis                 # 运行目录运行
./build/fissionyield --vis /path/to/vis.mac    # 自定义可视化宏
```

界面中可输入 `/run/beamOn 10` 显示径迹，`/vis/viewer/clear` 清空，`/exit` 退出。未加 `--vis` 时仍为原批处理模式。
###########################################################################################################




###########################################################################################################
## 输出文件

### `fission_yield.csv`

每个核素一行。产额均按总裂变数 `N_fission` 归一化。

| 列名 | 含义 |
|---|---|
| `Z`, `A` | 质子数、质量数 |
| `primary_count` | 初级（独立）碎片计数：裂变过程直接产生的该核素碎片数 |
| `independent_yield` | 独立产额 = `primary_count / N_fission`：每次裂变直接产生该核素的产额 |
| `chain_member_count` | 链经过该核素的链数：至少有一条裂变链经过该核素 |
| `cumulative_yield` | 累积产额 = `chain_member_count / N_fission`：包含母核衰变链喂给后的产额 |
| `chain_end_count` | 链终止于该核素的链数：衰变到该核素后不再发生 `RadioactiveDecay` 的链数 |
| `chain_end_yield` | 链末端产额 = `chain_end_count / N_fission`：每次裂变最终停在该核素的产额 |

### `mass_chain_yield.csv`

每个质量数 `A` 一行。

| 列名 | 含义 |
|---|---|
| `A` | 质量数 |
| `mass_chain_count` | 该质量链的初级碎片计数（β/IT 衰变不改变 A，按 A 汇总初级碎片） |
| `mass_chain_yield` | 质量链产额 = `mass_chain_count / N_fission`：每次裂变属于该质量链的产额 |

注：一次裂变通常产生两个碎片，故 `Σ independent_yield ≈ 2`、`Σ mass_chain_yield ≈ 2`。

### `fission_yield.root`

由 `G4AnalysisManager` 写入，包含 TTree：`nuclides`、`mass_chain`、`summary`（`N_neutron_events`、`N_fission`）。运行日志也会打印 `N_neutron_events` 和 `N_fission`。
###########################################################################################################


###########################################################################################################
## 数据分析

### ROOT 产额图

在 `runs/` 目录下运行，输出图片写入指定目录：

```bash
cd /home/cynic/geant4/g4work/fissionyield/runs

# plot_yield(rootFile, outDir)
root -l -b -q '../dataanalysis/plot_yield.cc("my_run/fission_yield.root", "my_run")'

# plot_compare(rootFile1, label1, rootFile2, label2, outDir)
root -l -b -q '../dataanalysis/plot_compare.cc("run_a/fission_yield.root", "Run A", "run_b/fission_yield.root", "Run B", ".")'
```

生成：`mass_chain_yield.png`、`element_yield.png`、`cumulative_yield_peakA.png` 及 `*_compare.png`。

### 衰变演化（`decay_evolution.py`）

读取 Geant4 独立产额 + ENDF/B-VIII.1，按恒定裂变率辐照、再按冷却时间演化，输出核素原子数与活度：

```bash
cd /home/cynic/geant4/g4work/fissionyield

python3 decay_evolution/decay_evolution.py \
    --yield-file runs/my_run/fission_yield.csv \
    --endf data/endf/decay-version.VIII.1.tar.gz \
    --irradiation-time "1 y" \
    --cooling-time "7 d" \
    --fission-rate 1e10 \
    --out-dir runs/my_run
```

只算瞬时产生后冷却（已知总裂变数）：用 `--total-fissions N` 代替 `--irradiation-time/--fission-rate`。

| 参数 | 说明 |
|---|---|
| `--yield-file` | Geant4 的 `fission_yield.csv` |
| `--endf` | ENDF-6 衰变库：`.tar.gz`、目录或 `.endf` 文件 |
| `--irradiation-time` / `--cooling-time` | 辐照/冷却时长，支持 `s, min, h, d, y`；冷却必填，辐照默认 0 |
| `--fission-rate` / `--total-fissions` | 恒定裂变率（fissions/s）/ 总裂变数（二者按场景选其一） |
| `--min-atoms` | 只输出冷却后原子数大于该值的核素 |
| `--top` | 终端打印最丰富核素数量（默认 15） |
| `--include-isomers` | 保留 ENDF 的 m1/m2 异构体状态（见下） |
| `--out` / `--out-dir` | 输出 CSV 路径 / 输出目录（默认 `./nuclide_inventory.csv`） |

默认输出 `nuclide_inventory.csv`：

| 列名 | 含义 |
|---|---|
| `Z`, `A`, `nuclide` | 质子数、质量数、核素名（异构体如 `Xe-135m1`） |
| `state` | 仅 `--include-isomers`：0=基态，1=m1，2=m2，... |
| `half_life_s` / `decay_constant_s-1` | 半衰期（秒）/ 衰变常数（1/s） |
| `initial_yield_per_fission` | 每次裂变的独立产额 |
| `primary_atoms_produced` | 裂变直接产生的初始原子数 |
| `atoms_after_irradiation` / `atoms_after_cooling` | 辐照结束时 / 冷却结束后的原子数 |
| `activity_Bq` | 冷却后活度 = λ × 原子数 |

异构体说明：`--include-isomers` 按 `(Z,A,state)` 分开解析 ENDF 的基态与 `m1/m2`，但 Geant4 HP 裂变碎片源只产生基态初级碎片，因此初始产额全部赋给基态，异构体来自衰变链喂给（β/IT）。

### 原子数/活度-时间曲线（`chain_activity.py`）

以辐照结束为 `t = 0`，绘制选中核素的原子数（默认）或活度随 `冷却 + 测量` 时间的变化，输出宽表 CSV 和 PNG：

```bash
python3 decay_evolution/chain_activity.py \
    --yield-file runs/my_run/fission_yield.csv \
    --endf data/endf/decay-version.VIII.1.tar.gz \
    --irradiation-time "1.5 h" \
    --cooling-time "10 min" \
    --measurement-time "20 min" \
    --fission-rate 520 \
    --nuclides Xe-133 Xe-135 Xe-136 \
    --out-dir runs/my_run
```

三种选择方式（三选一）：

| 参数 | 说明 |
|---|---|
| `--chain NUCLIDE` | 指定母核（如 `Sr-90`），沿 ENDF 分支查找所有可达子核 |
| `--mass A` | 选择质量数 A 的活性质量链 |
| `--nuclides N1 N2 ...` | 任意核素列表，空格或逗号分隔 |

其余参数：

| 参数 | 说明 |
|---|---|
| `--yield-file` / `--endf` | 同 `decay_evolution.py` |
| `--irradiation-time` / `--cooling-time` / `--measurement-time` | 辐照 / 冷却 / 测量时长；总绘图时长 = 冷却 + 测量 |
| `--fission-rate` / `--total-fissions` | 同 `decay_evolution.py` |
| `--quantity` | `atoms`（默认，原子数）或 `activity`（活度 Bq） |
| `--include-isomers` | 区分 ENDF 异构体（如 `--nuclides Xe-135 Xe-135m1`） |
| `--time-points` / `--linear-time` / `--time-min` | 时间网格点数 / 线性网格 / 对数轴最小正时间 |
| `--xlim` / `--ylim` | XY 轴范围（`--xlim 1s 30min`；对数轴要求 `> 0`） |
| `--xticks` / `--yticks` | 手动指定 XY 轴主刻度 |
| `--dpi` | PNG 分辨率（默认 150） |
| `--out` / `--out-dir` | 输出 CSV 路径 / 目录（PNG 与 CSV 同名前缀） |

输出：

- `chain_activity_<label>.csv`：固定列 `time_s, time, phase`，随后每核素一列 `<nuclide>_atoms`（或 `<nuclide>_activity_Bq`）。
- `chain_activity_<label>.png`：双对数坐标；`--measurement-time > 0` 时用竖线标出测量开始/结束。

说明：演化始终使用完整裂变产额 + ENDF 网络，包含其他母核对所选链的喂给，支持子核半衰期比母核长的链；`--include-isomers` 的初始产额限制同 `decay_evolution.py`。
##########################################################################################################


##########################################################################################################
## 典型完整流程

```bash
cd /home/cynic/geant4/g4work/fissionyield
cd build && cmake .. && make -j && cd ..

mkdir -p runs/my_run && cd runs/my_run
../../build/fissionyield ../../run.mac
cd ../..

cd runs
root -l -b -q '../dataanalysis/plot_yield.cc("my_run/fission_yield.root", "my_run")'
cd ..

python3 decay_evolution/decay_evolution.py \
    --yield-file runs/my_run/fission_yield.csv \
    --endf data/endf/decay-version.VIII.1.tar.gz \
    --irradiation-time "1 y" --cooling-time "7 d" \
    --fission-rate 1e10 --out-dir runs/my_run

python3 decay_evolution/chain_activity.py \
    --yield-file runs/my_run/fission_yield.csv \
    --endf data/endf/decay-version.VIII.1.tar.gz \
    --irradiation-time "1 y" --cooling-time "10 min" \
    --measurement-time "20 min" --fission-rate 1e10 \
    --chain Sr-90 --out-dir runs/my_run

head -20 runs/my_run/nuclide_inventory.csv
grep -E "Sr-90|Cs-137|I-131" runs/my_run/nuclide_inventory.csv
```
###########################################################################################################


###########################################################################################################
## 常见问题

- **编译找不到 Geant4**：确认已加载 Geant4 环境（`geant4-config --version` 可用）。
- **缺 torch / matplotlib**：按“环境与编译”一节安装。
- **原子数极小（如 1e-100）**：短寿命核素充分衰变后的数值，可用 `--min-atoms` 过滤。
- **子核初始产额为 0 但冷却后有原子**：来自母核衰变喂给。
- **仿真与 ENDF 的衰变链差异**：Geant4 模拟用于统计独立产额；时间演化用独立 ENDF 网络求解，不复用 Geant4 RDM 随机历史。
###########################################################################################################
