# 美股研究项目状态

## P0 仓库与运行环境

已检查 README、配置示例、依赖、行情路由、模型和新闻配置、回测、组合、通知、SQLite、日志及现有工作流。DSA 已有多市场个股分析、Brave/Tavily/SerpAPI 新闻入口、LiteLLM、持仓和多渠道通知。仓库仍是公开的。当前 Mac 主要 Python 为 3.15，另有 3.14，CI 使用 3.11。在检查范围内未发现 gh、Docker、Tiger SDK 或 Tiger 标准配置。未读取认证文件内容。GitHub 连接器可读写 PR 分支。本机完整 DSA 运行尚未验证。

## P1 动态证券目录

Nasdaq Trader 两份公开目录按纽约发布时间解析。2026-12-07 的真实目录导入 11,739 个标的，其中 5,856 个 ETF、299 个名称可识别 ADR 和 5,584 个股票候选。目录分类有启发式边界，不能据此认定所有候选都是普通股或当前可交易。首次每日快照保存在 SQLite，重跑不会改写。无市值过滤。行业、市值、点时退市及停牌需要补充独立数据源。来源、发布时间和采集时间已保留。联网目录测试曾遇到截断，程序拒绝不完整输入。

```sh
mkdir -p /path/to/private/research
python us_research/universe.py /path/to/private/research/listings.db /path/to/private/research/directory.csv
python -m unittest discover -s us_research -v
```

可选安装 yfinance 后使用 yahoo_daily.py 下载限量历史样本。此备用入口按日线记录来源、采集时间和未知延迟，排除当天未确认完成的日线。它默认只读取目录中 25 个代码，包含 SPY 时优先采样 SPY。完整选股需要同日证券目录和一份覆盖充分的授权行情输入。研究报告使用 dsa_candidates.py 生成最多五只候选的 DSA CLI 调用，默认只预览调用，执行时仍默认 dry-run。显式使用 --analyze 才开启可能付费的 AI 调用。真实行情和 DSA 联机链路未验证。

## 自动化与成本

目录工作流在 PR 变更时运行，合并后才可由默认分支按纽约时间工作日调度。公开 Artifact 只有目录健康统计，不含证券账户或授权行情。Mac 常驻服务、交易日历任务、飞书测试提醒尚未部署。目录与离线测试不需要付费 API。月预算参考 50 美元，尚无运行时配额与计费器。回滚可撤销 PR 提交并移除本地研究数据库路径中的新增文件（按保留策略备份）。

## 数据源及后续验收

- [Tiger SDK](https://github.com/tigerfintech/openapi-python-sdk) 是首选券商连接，需先核验本人账户地区、授权行情、限频和只读能力。认证应由本人在 [Tiger 开放平台](https://quant.itigerup.com/) 本地配置。公开仓库不保存券商密钥或私人持仓。
- [AlphaSift](https://github.com/ZhuLinsen/alphasift) 有多市场 YAML 筛选与跟踪。其公开跟踪和美国市场规则值得评估，P1 没有部署其服务或复制其策略。当前目录刷新独立运行。
- [DSA](https://github.com/ZhuLinsen/daily_stock_analysis) 保留分析与消息入口。[VectorBT](https://github.com/polakowo/vectorbt) 留作批量回测比较，[OpenBB](https://github.com/OpenBB-finance/OpenBB) 留作连接器扩展，[Qlib](https://github.com/microsoft/qlib) 待点时数据和样本外基线稳定后评估。
- OpenAI 的 [API Key](https://platform.openai.com/api-keys) 对应私有运行环境的 OPENAI_API_KEY，或仅在运行现有 DSA 时填写 GitHub Actions 同名 Secret。飞书群机器人地址使用 FEISHU_WEBHOOK_URL，公开健康工作流不使用这两个 Secret。OpenAI 按[模型计价](https://platform.openai.com/pricing/)。未增加订阅、付费 API 请求或服务器。
- 当前可运行的是目录和批量 CSV 研究入口。正式上线前需验证真实行情、未来事件、参考交易计划的历史表现、账户读取、飞书、节假日提前收盘、预算约束与私有输出边界。没有自动交易接口。

## P1 运行记录

- 本机联网端到端导入 11,739 个证券。不完整下载被拒绝，完整下载成功入库。
- [目录工作流](https://github.com/yivee1/daily_stock_analysis/actions/runs/47829736998) 通过并上传目录覆盖统计。[离线工作流](https://github.com/yivee1/daily_stock_analysis/actions/runs/47829736401) 通过。上述记录对应加入 Tiger 探针前的提交。
- Tiger 权限探针只调用 SDK 的 get_quote_permission，初始化时关闭设备占用。仅打印已识别权限是否出现在响应中，出现并不表示权限仍有效。探针可运行命令为 `python us_research/tiger_permissions.py /private/path/tiger_openapi_config.properties`。只读接口的合成测试已通过。缺少本地 SDK 与认证文件，真实权限尚未验证。
- 已在项目虚拟环境安装并导入 Tiger SDK 3.9.5，确认探针构造参数匹配。仍缺少本地账户配置文件。已安装 yfinance 1.8.0，真实小批量请求返回限流，本次未生成行情 CSV。
