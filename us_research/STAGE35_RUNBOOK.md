# Phase 3.5 私有日线运行手册

保留 [第三阶段记录](STAGE3_STATUS.md)。本轮真实导入 497 条历史行情，使用最近完整交易日扫描 4 只证券，扫描分母保留原 11,739 条，250 个连续完整交易日的覆盖为 0。四笔证券级样本都经过最近 21 日连续性门槛。本轮没有早期动量候选或可执行信号。仅有样本质量验收，尚未生产验收。

## 私有环境

使用已有 DSA 的 Python 环境和 exchange-calendars。把数据目录放在公开 Git 工作树之外，限制目录访问权限。Massive 使用独立市场数据密钥 MASSIVE_API_KEY，经 Authorization header 发送。初次验证使用 1 次请求，确认 Basic 套餐后再扩展至 250 个最近交易日。连接器不操作经纪账户。没有密钥时不会发请求。

```sh
python us_research/universe.py /private/research/universe.sqlite /private/research/directory.csv
python us_research/massive_daily.py /private/research/bars.sqlite 2025-11-01 --max-requests 1
python us_research/scan_daily.py /private/research/bars.sqlite /private/research/directory.csv /private/research/runs/RUN_ID
```

- Massive Basic 数据按官方发布安排等到纽约 20:15，且必须是 XNYS 交易日。时间与收盘时间并存。当前默认不发布分钟级信号。
- 批量下载按最近日期优先，每次最多 250 请求，间隔 13 秒。在 401、403、429 和传输异常后停止，已完成的数据库检查点保留。排错后可用相同命令恢复，避免启动多个采集进程。当前没有后台自动重试或共享账户级限频器。
- 保留来源、供应商时间、采集时间、复权口径、缺口。成交金额仅在存在 VWAP 时由 VWAP × 成交量计算。只有复权约定一致且连续的日线能进入扫描。含公司行动或停牌的大规模验证仍待完成。
- 不跨过交易日缺失造出下一日成交。内部买持、现金和 SMA20 基线采用同一可用连续窗口。未核实分红影响，不作为投资业绩。
- 每次扫描写独立目录，候选为历史日线观察。生成 coverage.json、Markdown、JSON、CSV，目录和报告数据只存私有文件。目录超期、数据为空等情况会显式失败或标记缺失。
- PR CI 只使用合成样本和既有公开证券目录，无券商口令与付费 API。纽约时区、提前收盘和 DST 经过本地测试。launchd、重启恢复、实时订阅和飞书尚未部署。
- 回滚时停止外部调度，回退本阶段提交。保留私有数据库，避免覆盖历史阶段证据。
