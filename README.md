# c4op

个人维护的 comma four（c4）openpilot 预编译定制分支（基于 zoompilot / sunnypilot / openpilot）。

实车验证环境：**2023 年中国版 Tesla Model Y（HW3 + EAP，Double Pull Autosteer 开启，Vehicle CAN bus 1）**。其他车型或车机软件版本请谨慎实测验证。

---

## 一、如何安装到 comma four（c4）

本仓库默认分支 `op` 为 **预编译分支（含 `prebuilt` 标记及配套 Panda H7 安全固件）**，无需在车机上重新编译，下载完即可直接启动使用。

### 方式 A：c4 屏幕一键安装（推荐）
1. 在 c4 恢复出厂设置 / 卸载当前分支后，进入 **自定义软件（Custom Software）** 安装界面。
2. 输入以下安装地址并确认：
   ```
   https://installer.comma.ai/83066/op
   ```
3. 等待下载完成并自动重启（首次连接车辆时会自动刷入配套 Panda H7 安全固件）。

### 方式 B：SSH 手动安装 / 切换分支
```bash
# 在 c4 上执行（请先确认处于驻车 Offroad 状态）
rm -rf /data/openpilot
git clone --single-branch --branch op --depth 1 https://github.com/83066/c4op.git /data/openpilot
sudo reboot
```

### 首次使用建议设置（c4 屏幕）
- **设置 → 语言**：选择 **简体中文（zh-CHS）**
- **设置 → 特斯拉定制**：可按个人习惯随时热切换各项功能与 3 档力度（1 秒内生效，无需重启）：
  - **EAP/OP 共存模式**（默认开启）：原厂 EAP/NOA、自动泊车、召唤与 OP 无缝共存；单拨退出、双拨进入 OP，轻掰方向盘不误进 TACC
  - **红绿灯刹停（TLSSC）**（默认开启，配合 P4CAN 解锁 `0x25D` 信号；无 P4CAN 时自动静默不误触发）：红灯提前柔滑刹停、近距离头车盲区锁存、绿灯干脆起步，以及基于 `0x238` 道路属性的高速/封闭道路三层自动拦截
  - **红绿灯起步力度**：`柔和 / 标准 / 积极`
  - **红绿灯刹停力度**：`柔和 / 标准 / 积极`
  - **低速跟车紧凑度**：`柔和 / 标准 / 积极`（优化市区堵车与路口起步防加塞）
  - **松油门滑行力度**：`柔和 / 标准 / 积极`（仿原厂 EAP 柔滑回落设定速度，保持车机表显与 c4 巡航速度完全一致）
- **弯道减速**：推荐在 sunnypilot 设置中开启 **SCC-V（视觉弯道减速）** 与 **SCC-M（离线地图弯道减速）**。

---

## 二、核心更新摘要

- **EAP / OP 共存与原厂交互优化**：支持原厂 EAP、自动泊车、召唤与 OP 共存；原地/低速可激活 OP；修复速度跳变与退出逻辑；Panda H7 安全固件同步更新并通过 `test_tesla.py` 418/418 安全校验。
- **方案 B 松油门柔滑滑行**：踩油门超速后松脚平滑滑行回设定速度，零点头、表显速度 100% 同步。
- **Tesla `0x25D` 红绿灯刹停 + 绿灯起步辅助 + `0x238` 高速拦截**：130 m 提前柔滑减速停在停止线前 2.5 m，`<20 m` 头车盲区锁存防冲出，绿灯自动线性起步，高架/高速封闭道路自动让行。
- **低速跟车防加塞（E2E Set Speed）**：支持 3 档低速提拉区间，保留完整 MPC 前车防撞与 E2E 急刹边界。
- **c4 中文「特斯拉定制」UI + 完整 NotoSansSC 中文字体子集**：所有中文界面与 3 档配置清晰渲染无乱码，实时热重载。
- **Jetlink v0.10.x 适配**：支持通过 USB 连接 Mac / PC GPU 运行驾驶大模型。

---

## 三、更多文档与开源声明

- [构建与安装验证](docs/c4op/BUILD.md)
- [已知问题与验证状态](docs/c4op/STATUS.md)
- [源码版本记录](tools/c4op/source_pins.json)
- [原上游说明及作者归属](docs/c4op/UPSTREAM_README.md)

本项目基于 zoompilot / sunnypilot / openpilot 及 jetlink。各组件保留原许可证、版权与作者归属。
