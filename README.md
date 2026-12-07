# c4op

个人维护的 comma four（c4）openpilot 分支。

本次改动基于 c4。车主实测车辆为 **2023 年中国版 Tesla Model Y、HW3、已开通 EAP**。OP 和原厂自动泊车已有车主实测反馈，EAP 共存仍待修复。其他车辆与车辆软件版本需要单独验证。

当前仓库已公开，默认分支为 `op`。已在 c4 上完成全新检出、锁定依赖环境的主程序完整编译，编译结果与固件见 artifacts/c4op/b041604。按维护者要求，本次以编译成功为交付标准，进一步安装验证未完成。车内实测结论对应原归档固件。新编译固件恢复了真实 CPU/FPU 自检和启动 RAM 自检，尚未上车验证。原归档固件的历史自检改动及其他已知问题详见验证状态说明。

- [构建与安装验证](docs/c4op/BUILD.md)
- [已知问题与验证状态](docs/c4op/STATUS.md)
- [AI 操作说明](AGENTS.md)
- [源码版本记录](tools/c4op/source_pins.json)
- [原上游说明及作者归属](docs/c4op/UPSTREAM_README.md)

本项目基于 zoompilot / sunnypilot / openpilot。各组件保留原许可证、版权与作者归属。

本次公开采用维护者确认的验收范围，即编译成功、上传完整性和凭据扫描通过。EAP 共存及新固件安装验证的状态保持明确记录。
