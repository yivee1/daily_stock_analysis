# 美股量化研究基础

Python 3.11，无额外运行依赖。使用本地或私有云上的已授权输入：

- directory.csv: date,symbol,name。date 是目录快照日期。每日从 Nasdaq Trader 的 nasdaqlisted 和 otherlisted 获取快照，映射到券商代码并排除测试证券，保留原始快照和时间。当前版本要求先由外部供应商或导出流程完成此步骤。
- bars.csv: date,symbol,open,high,low,close,volume,source。仅提供常规时段的完整日线。调用方需要核验交易日、交易币种、复权与行情使用授权。

运行：

```sh
python -m unittest discover -s us_research -v
python us_research/research.py directory.csv bars.csv YYYY-MM-DD /path/to/private/reports
```

生成中文 Markdown、JSON 和 CSV。突破参考取过去 20 个样本日最高价，按相对成交量排列。SPY 演示策略使用次日开盘入场、同日收盘退出和双边费用。该回测与候选筛选规则分开，当前仅以合成样本验证。生产前需检验交易日连续性、历史复权、样本外结果、基准差异和真实费用。

## 后续部署及验收

1. 私有行情服务连接 Tiger 行情权限查询、批量报价、历史行情及只读资产接口。核对账户地区、订阅、数据使用范围和限流。使用交易所目录、供应商证券主档和行情交叉核对。账户文件驻留本地或私有云的密钥管理服务。
2. 以交易日级证券主档保存退市、改名、停牌和分类。行情、事件、信号采用追加写入，存入 SQLite 或 DuckDB，记录来源、发布时间、入库时间、市场时段、延迟及缺失字段。事件先接 SEC、公司 IR 和 FDA，按 1/3/7/14/30 日建立事件视图。
3. 复用 DSA 的候选深度研究、LiteLLM 和通知模块。AlphaSift 用于参考筛选逻辑，DSA 已有相似实现。VectorBT 用独立 Python 环境批量验证日线策略，人工复核成交模型。OpenBB 仅在出现明确的连接器缺口时接入。Qlib 延后，直至具备点时数据和滚动验证基准。
4. 实时服务用 America/New_York 与 XNYS 交易日历。04:05、07:30、08:35、09:15、09:35、09:45、10:30、12:00、15:30、实际收盘后 15 分钟及 20:15 分别执行需求中的任务，提前收盘后跳过已失效的盘中项。周末跑长周期研究，每月底评估成本和绩效。以交易日、任务和策略版本作幂等键。GitHub Actions 跑离线 CI 和可公开输入的非实时研究。
5. 现有 DSA 使用 OPENAI_API_KEY 配合 LITELLM_MODEL，备用可按 workflow 映射配置 GEMINI_API_KEY 或 ANTHROPIC_API_KEY。通知按渠道设置 FEISHU_WEBHOOK_URL，或 TELEGRAM_BOT_TOKEN 与 TELEGRAM_CHAT_ID。研究测试工作流无需任何 Secrets。Tiger 私钥及账户认证文件留在私有环境。按实际订阅报价和模型调用量预算，离线测试本身无 API 支出。
6. 上线检查覆盖真实数据抽检、过去快照回放、无未来数据、模拟次日成交、费用敏感性、交易日和提前收盘、事件发布时间、消息重试去重、报告权限、泄露测试和只读 API 校验。验证通过后再开放真实行情提醒。策略、事件、提醒和账户风险模块当前待验证。
7. 回滚时 revert 研究 PR，删除新建的外部调度项（如已部署），原有 DSA 无数据库迁移依赖。
