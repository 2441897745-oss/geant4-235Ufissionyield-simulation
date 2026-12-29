# fissionyield Windows 启动器

`fissionyield.exe` 是 Windows 统一入口启动器。它**不包含 Geant4 和 Python 运行时**，只负责：

1. 自动探测/读取配置（Geant4 安装路径、Python 路径、项目目录、Geant4 可执行文件）；
2. 设置 Geant4 数据环境变量（`G4NEUTRONHPDATA`、`G4RADIOACTIVEDATA` 等）以及 `PATH`；
3. 分发子命令到本机已安装的 Geant4 可执行文件和 Python 脚本。

## 前置条件（Windows）

- 已安装 Geant4（建议 11.5.0），且包含 `bin/`、`lib/`、`share/Geant4/data/`；
- 已在本项目 Windows 环境下编译出 `build\fissionyield.exe`（Linux 的 `build/fissionyield` 不能用于 Windows）；
- 已安装 Python 3，并安装项目 Python 依赖：
  ```bat
  python -m pip install torch matplotlib
  ```
- 项目目录包含 `decay_evolution\`、`data\endf\decay-version.VIII.1.tar.gz` 等文件。

## 使用方法

把 `fissionyield.exe` 放在项目根目录（与 `fissionyield.cc`、`decay_evolution\` 同级），在 cmd 或 PowerShell 中运行：

```bat
fissionyield.exe sim 1000
fissionyield.exe vis
fissionyield.exe decay --yield-file runs\my_run\fission_yield.csv --cooling-time "10 min" --total-fissions 1e18 --out-dir runs\my_run
fissionyield.exe chain --yield-file runs\my_run\fission_yield.csv --chain Sr-90 --out-dir runs\my_run
fissionyield.exe env
fissionyield.exe help
```

- `sim`：转发参数给 `build\fissionyield.exe`，输出文件写入**当前工作目录**；
- `vis`：自动加上 `--vis` 启动交互式可视化；
- `decay`：运行 `decay_evolution\decay_evolution.py`，若未传 `--endf` 自动使用项目内的 ENDF/B-VIII.1；
- `chain`：运行 `decay_evolution\chain_activity.py`，同样自动补全 `--endf`；
- `env`：显示当前探测到的路径，排查配置问题。

## 配置路径（可选）

优先级：**环境变量 > `fissionyield.ini` > 自动探测**。

环境变量：

| 变量 | 说明 |
|---|---|
| `FISSIONYIELD_HOME` | 项目根目录 |
| `GEANT4_PREFIX`（或 `G4INSTALL`） | Geant4 安装前缀，如 `C:\Program Files\Geant4 11.5.0` |
| `PYTHON_EXE` | Python 可执行文件，如 `C:\Python311\python.exe` |
| `FISSIONYIELD_GEANT4_EXE` | 编译好的 `fissionyield.exe` 完整路径 |

也可以把 `fissionyield.ini.example` 复制为 `fissionyield.ini`（放在 `fissionyield.exe` 同目录）并按需修改。

## 重新编译启动器

在 Windows 上使用 MSVC 或 MinGW：

```bat
:: MinGW
g++ -O2 -std=c++17 -static -o fissionyield.exe launcher\fissionyield_launcher.cpp
```

```bat
:: MSVC x64 Native Tools Command Prompt
cl /std:c++17 /EHsc /O2 /Fe:fissionyield.exe launcher\fissionyield_launcher.cpp
```

在 Linux 上交叉编译：

```bash
x86_64-w64-mingw32-g++ -O2 -std=c++17 -static -o fissionyield.exe launcher/fissionyield_launcher.cpp
```
