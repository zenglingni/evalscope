import json
import os
import time
import logging
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field

# ================= 1. 全局配置与日志 =================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger("MCP-Evaluator")

@dataclass
class EvalConfig:
    api_url: str = os.getenv("DEEPSEEK_API_URL", "https://api.deepseek.com/v1/chat/completions")
    api_key: str = os.getenv("DEEPSEEK_API_KEY", "") # 生产中绝不在代码里写死
    model_name: str = "deepseek-flash"
    trace_file: str = "./mcp_traces.jsonl"
    base_output: str = "./outputs"
    max_workers: int = 5  # 并发线程数
    max_retries: int = 3  # 最大重试次数

# ================= 2. 核心工具函数 =================

def extract_json_safely(text: str) -> Dict[str, Any]:
    """
    强健的 JSON 提取器：处理大模型可能返回的 markdown 代码块或多于废话
    """
    text = text.strip()
    # 尝试直接解析
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    
    # 尝试提取 ```json ... ``` 块
    if "```json" in text:
        text = text.split("```json")[1].split("```")[0].strip()
    elif "```" in text:
        text = text.split("```")[1].split("```")[0].strip()
        
    # 尝试寻找第一个 { 和最后一个 }
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1:
        try:
            return json.loads(text[start:end+1])
        except json.JSONDecodeError:
            pass
            
    raise ValueError(f"Failed to parse JSON from LLM output: {text[:100]}...")

# ================= 3. 评测器类 =================

class LLMJudge:
    def __init__(self, config: EvalConfig):
        self.config = config
        if not self.config.api_key:
            logger.warning("⚠️ API_KEY is empty! Please set DEEPSEEK_API_KEY environment variable.")

    def _build_prompt(self, query: str, trace: Any, rubric: str) -> str:
        return f"""
你是Agent工具调用评审专家，严格按照评分规则打分。
满分 10 分：正确识别意图、调用正确工具、参数无误、结果准确
6~9分：大体正确，存在轻微瑕疵
1~5分：工具选错 / 参数错误
0分：完全不调用工具，直接瞎回答

用户问题：{query}
Agent完整会话Trace：{json.dumps(trace, ensure_ascii=False)}
评分标准：{rubric}

⚠️ 只输出严格JSON，**不要任何多余文字、解释、markdown**
格式：{{"score": 分数, "reason": "简短理由"}}
"""

    def evaluate(self, item: Dict[str, Any], idx: int) -> Dict[str, Any]:
        """单条数据的评测逻辑，包含重试机制"""
        prompt = self._build_prompt(item["query"], item["trace"], item["judge_rubric"])
        headers = {"Authorization": f"Bearer {self.config.api_key}", "Content-Type": "application/json"}
        payload = {
            "model": self.config.model_name,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "stream": False
        }

        for attempt in range(self.config.max_retries):
            try:
                resp = requests.post(self.config.api_url, headers=headers, json=payload, timeout=60)
                resp.raise_for_status()
                raw_content = resp.json()["choices"][0]["message"]["content"]
                res = extract_json_safely(raw_content)
                
                # 校验必须包含 score 和 reason
                if "score" not in res or "reason" not in res:
                    raise ValueError("Missing 'score' or 'reason' in LLM response")
                
                logger.info(f"[{idx+1}] 评测成功 - 得分: {res['score']}")
                return {"status": "success", "data": res}
                
            except Exception as e:
                wait_time = 2 ** attempt
                logger.warning(f"[{idx+1}] 评测失败 (尝试 {attempt+1}/{self.config.max_retries}): {e}. 等待 {wait_time}s 后重试...")
                time.sleep(wait_time)
        
        logger.error(f"[{idx+1}] 评测最终失败")
        return {"status": "error", "data": {"score": 0, "reason": f"System Error: Max retries exceeded"}}

# ================= 4. 导出器类 =================

class EvalScopeExporter:
    def __init__(self, out_dir: str, model_name: str):
        self.out_dir = out_dir
        self.model_name_full = f"{model_name}-judge"
        self.report_dir = os.path.join(out_dir, "reports", self.model_name_full)
        self.cfg_dir = os.path.join(out_dir, "configs")
        self.pred_dir = os.path.join(out_dir, "predictions", self.model_name_full)
        self.review_dir = os.path.join(out_dir, "reviews", self.model_name_full)
        
        for d in [self.report_dir, self.cfg_dir, self.pred_dir, self.review_dir]:
            os.makedirs(d, exist_ok=True)

    def export(self, original_data: List[Dict], results: List[Dict]):
        pred_list, review_list, score_list = [], [], []
        
        for idx, (item, eval_res) in enumerate(zip(original_data, results)):
            res = eval_res["data"]
            score_list.append(res["score"])
            
            model_text = f"【Agent Trace】\n{json.dumps(item['trace'], ensure_ascii=False, indent=2)}\n\n【评分结果】\n得分：{res['score']}\n理由：{res['reason']}"

            # Predictions 结构
            pred_list.append({
                "index": idx,
                "model": self.model_name_full,
                "model_output": {"choices": [{"message": {"content": [{"type": "text", "text": model_text}], "role": "assistant"}}]},
                "messages": [{"role": "user", "content": item["query"]}, {"role": "assistant", "content": [{"type": "text", "text": model_text}]}],
                "agent_trace": item["trace"],
                "metadata": {
                    "target": item["target_tool"] or "",
                    "judge_score": res["score"],
                    "judge_reason": res["reason"]
                },
                "score": res["score"]
            })

            # Reviews 结构
            review_list.append({
                "index": idx,
                "sample_score": {
                    "sample_id": f"s{idx}",
                    "score": {"value": {"acc": res["score"]}}
                }
            })

        self._write_jsonl(os.path.join(self.pred_dir, "mcp_trace_bench_main.jsonl"), pred_list)
        self._write_jsonl(os.path.join(self.review_dir, "mcp_trace_bench_main.jsonl"), review_list)
        self._export_report(score_list)
        self._export_yaml()

    def _write_jsonl(self, path, data):
        with open(path, "w", encoding="utf-8") as f:
            for rec in data:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        logger.info(f"写入文件成功: {path}")

    def _export_report(self, score_list):
        num_samples = len(score_list)
        avg_score = sum(score_list) / num_samples if num_samples > 0 else 0.0
        pass_cnt = sum(1 for s in score_list if s >= 6)

        report = {
            "schema_version": 2,
            "name": f"{self.model_name_full}@mcp_trace_bench",
            "dataset_name": "mcp_trace_bench",
            "dataset_pretty_name": "MCP Trace Bench",
            "dataset_description": "Agent Tool Calling Evaluation Benchmark",
            "model_name": self.model_name_full,
            "metrics": [{
                "identity": {"name": "acc", "aggregation": "mean", "dimensions": {}},
                "legacy_name": None,
                "num": num_samples,
                "num_correct": pass_cnt, 
                "score": round(avg_score, 2),
                "macro_score": round(avg_score, 2),
                "categories": [{
                    "name": ["default"],
                    "num": num_samples,
                    "num_correct": pass_cnt,
                    "score": round(avg_score, 2),
                    "macro_score": round(avg_score, 2),
                    "subsets": [{"name": "main", "score": round(avg_score, 2), "num": num_samples, "num_correct": pass_cnt, "metadata": None, "is_aggregate": False}]
                }],
                "semantics": {
                    "semantic_id": "quality.score.rating", "metric_name": "Average Score", "display_name": None, "kind": "quality", "direction": "higher_is_better", "raw_unit": None, "value_range": {"min": 0.0, "max": 10.0}, "display_kind": "number", "display_multiplier": None, "display_unit": "score", "display_precision": 2
                }
            }],
            "analysis": "N/A",
            "perf_metrics": {},
            "primary_metric_identity": {"name": "acc", "aggregation": "mean", "dimensions": {}},
            "primary_metric_unavailable_reason": None,
            "judge_summary": None,
            "execution_summary": {"requested": num_samples, "succeeded": num_samples, "errored": 0, "incomplete": False, "subsets": {"main": {"requested": num_samples, "succeeded": num_samples, "errored": 0}}},
            "num": num_samples
        }
        report_path = os.path.join(self.report_dir, "mcp_trace_bench.json")
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=4)
        logger.info(f"报告 JSON 生成完毕: {report_path}")

    def _export_yaml(self):
        yaml_path = os.path.join(self.cfg_dir, "task_config.yaml")
        with open(yaml_path, "w", encoding="utf-8") as f:
            f.write(f"dataset_name: mcp_trace_bench\nmodel_name: {self.model_name_full}\neval_type: custom\n")
        logger.info(f"配置文件生成完毕: {yaml_path}")

# ================= 5. 主控制器 =================

def main():
    config = EvalConfig()
    if not config.api_key:
        logger.error("❌ 请先设置环境变量: export DEEPSEEK_API_KEY='your-key'")
        return

    # 1. 读取数据
    if not os.path.exists(config.trace_file):
        logger.error(f"找不到测试文件: {config.trace_file}")
        return

    with open(config.trace_file, "r", encoding="utf-8") as f:
        items = [json.loads(line.strip()) for line in f if line.strip()]
    logger.info(f"成功加载 {len(items)} 条待评测数据。")

    # 2. 准备目录
    ts = time.strftime("%Y%m%d_%H%M%S")
    out_dir = os.path.join(config.base_output, ts)

    # 3. 并发评测
    judge = LLMJudge(config)
    results = [None] * len(items)  # 预分配数组，保证结果顺序与输入一致
    
    logger.info(f"启动并发评测，并发线程数: {config.max_workers}")
    with ThreadPoolExecutor(max_workers=config.max_workers) as executor:
        future_to_idx = {executor.submit(judge.evaluate, item, idx): idx for idx, item in enumerate(items)}
        
        for future in as_completed(future_to_idx):
            idx = future_to_idx[future]
            try:
                results[idx] = future.result()
            except Exception as exc:
                logger.error(f"线程池意外错误 (Index {idx}): {exc}")
                results[idx] = {"status": "error", "data": {"score": 0, "reason": "Thread Error"}}

    # 4. 导出数据
    logger.info("开始导出 EvalScope 格式数据...")
    exporter = EvalScopeExporter(out_dir, config.model_name)
    exporter.export(items, results)

    # 5. 生成 HTML (兼容不同版本的 API 调用)
    try:
        from evalscope.analysis import diagnose_run
        from evalscope.api.analysis import AnalysisReportConfig
        diagnose_run(run_dir=out_dir, config=AnalysisReportConfig(level='facts'))
        logger.info(f"✅ HTML 报告已通过 diagnose_run 更新")
    except Exception as e:
        logger.warning(f"⚠️ HTML 报告生成失败（不影响看板浏览）: {e}")

    logger.info(f"🎉 任务全部完成！输出目录: {out_dir}")

if __name__ == "__main__":
    main()
