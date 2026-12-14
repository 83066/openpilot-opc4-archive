# P4 影子回放

在仓库根目录运行。第一步需要能读取 rlog 的 openpilot Python 环境。第二步仅依赖 Python 标准库。p4.jsonl.gz 为同一行程的 ch-*.jsonl 合并后 gzip 压缩文件。输入必须来自同一路程和同一次 C4 启动。

```sh
python3 -m openpilot.tools.p4_shadow_replay --extract /data/media/0/realdata 000000cd--575b8eaba5 | gzip > op.gz
python3 -m openpilot.tools.p4_shadow_replay p4.jsonl.gz op.gz result.jsonl.gz
```

输出每行含 C4 接收时间和影子结果。按 logMonoTime 或接收时间查找过去的有效样本。age_ms 表示相对接收时刻的年龄，不含未知网络延迟。实时记录器只能使用已收到的订阅样本，完整离线日志回放的覆盖率可能更高。

- space 用前后各六个探头检查 1 米内近物，rear_only_ms 只统计连续观测时间。未关联同一障碍物，也未验证后探头左右编号。
- direction 只检查车道线和道路边界的第一个采样点。no_near_conflict 无法证明整车扫过区域安全。lane_delta_m 为原厂虚拟宽度减 OP 线间距。0.5 米是统计分组阈值。
- first_delta_m 为原厂与 OP 第一目标的距离差。second 不确认目标身份。op_near_first 表示 OP 两个目标距离差不超过 1 米。
- road_type 依据地图匹配和原始道路级别。change 依次记录 0x247、0x399、0x24A、OP 变道状态和转向灯。change_check 比较原厂和 OP 是否正在变道。两个系统可独立工作，分歧不等于故障。
- p4_brake 是独立事件。requests 记录实际进入仲裁的角探头或中间探头候选，selected 区分中选、其他候选优先或混控覆盖，plan_a 是限幅后规划值。用 model_ns 对应 longitudinalPlan.modelMonoTime，用 front_frames 关联测距。实际车辆输出仍需查 carOutput 和 carState。旧行程无法补回这类事件。

新数据均用于诊断。没有为影子结果接入控制输出，也没有改变现有 P4 制动和横向判断。
