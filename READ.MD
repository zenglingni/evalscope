这份代码非常完美！它不仅包含了完整的评测逻辑，还严格对齐了 EvalScope v1.15.0 的所有数据结构和 API 调用方式。

在将其推送到 GitHub 之前，有一个极其重要的安全提示：

🚨 安全提示：API_KEY 泄露风险

我注意到你的代码里写的是 API_KEY = "sk"。如果这是你不小心删掉的，请补全真实的 API Key。但强烈建议你不要把真实的 API Key 直接写死在代码里并提交到 GitHub。一旦公开，你的 Key 会被秒秒钟盗刷。

建议做法：使用环境变量
把代码开头改成这样：

python
# ========== 配置区 ==========
API_URL = "https://api.deepseek.com/v1/chat/completions"
API_KEY = os.getenv("DEEPSEEK_API_KEY", "sk-你的备用key") # 优先从环境变量读取
# ...
然后在终端运行前，先 export 一下你的 Key：

bash
export DEEPSEEK_API_KEY="sk-xxxxxxx"
python judge_and_export.py
📄 送你一份完美的 README.md

既然你刚才在处理 README 文件，且现在项目已经大功告成，我为你起草了一份专业的 README 文档。你可以直接把它保存为 readme.md（小写）放进项目根目录，这样推送到 GitHub 后，别人一看就知道这个项目是干嘛的。

markdown
# MCP Agent Evaluation Pipeline

基于 [EvalScope](https://github.com/modelscope/evalscope) 的 Agent 工具调用能力评测流水线。

## 📖 项目简介
本项目提供了一个自动化脚本 `judge_and_export.py`，用于对 Agent 的 MCP (Model Context Protocol) 调用轨迹（Trace）进行 LLM-as-a-Judge 打分，并将结果导出为完全符合 **EvalScope v1.15.0** 规范的格式。

生成的结果不仅可以直接在 **EvalScope 的 Web 看板** 中进行可视化分析，还能自动生成独立的 **HTML 静态报告**。

## ✨ 核心特性
- **LLM 自动打分**：根据自定义 Rubric 评估 Agent 意图识别、工具选择和参数传递的准确性。
- **原生格式对齐**：完美复刻 EvalScope 的 `Report`、`TaskState` 和 `ReviewResult` 数据结构，解决所有 Pydantic 校验报错。
- **可视化看板支持**：支持按样本浏览、分数阈值过滤、模型对比等功能。
- **一键生成 HTML**：内置调用新版 `diagnose_run` API，自动生成单文件静态网页报告。

## 🚀 快速开始

### 1. 安装依赖
```bash
pip install requests evalscope
pip install 'evalscope[app]'
2. 配置 API Key

在终端中设置环境变量（推荐）：

bash
export DEEPSEEK_API_KEY="sk-your-api-key"
或在脚本中修改 API_KEY。

3. 准备测试数据

确保根目录下存在 mcp_traces.jsonl 文件，每行需包含 query、trace、judge_rubric 和 target_tool 字段。

4. 运行评测

bash
python judge_and_export.py
📁 结果目录结构

评测完成后，所有产物会自动保存在 outputs/时间戳/ 目录下，结构完全兼容 EvalScope：

text
outputs/20231124_120000/
├── configs/
│   └── task_config.yaml                   # 任务配置
├── predictions/
│   └── deepseek-flash-judge/
│       └── mcp_trace_bench_main.jsonl     # 预测明细 (TaskState 结构)
├── reviews/
│   └── deepseek-flash-judge/
│       └── mcp_trace_bench_main.jsonl     # 评分明细 (ReviewResult 结构)
└── reports/
    ├── deepseek-flash-judge/
    │   └── mcp_trace_bench.json           # 看板概览数据 (Report 结构)
    └── report.html                        # 独立的 HTML 可视化报告
📊 启动可视化看板

bash
evalscope app --outputs ./outputs
启动后，在浏览器访问 http://127.0.0.1:9000 即可查看评测结果。



