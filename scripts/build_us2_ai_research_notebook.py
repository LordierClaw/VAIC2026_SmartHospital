from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.ai_us2.research import run_research_pack


def build_notebook(run_dir: Path, output_path: Path) -> Path:
    manifest = _read_json(run_dir / "manifest.json")
    summary = _read_json(run_dir / "metrics/summary.json")
    prediction = _read_json(run_dir / "metrics/prediction_metrics.json")
    policy = _read_json(run_dir / "metrics/policy_metrics.json")
    ovs = _read_json(run_dir / "metrics/us2_ovs.json")
    hard_failures = manifest.get("hard_gates", {}).get("failures", [])
    cells = [
        _md("# US2 AI Research Evaluation\n\n`synthetic_demo_only=true`; notebook này đánh giá offline synthetic research pipeline, không phải bằng chứng clinical hoặc vận hành bệnh viện thật.\n\n## Cách đọc notebook này\n\nNotebook đi theo luồng nghiên cứu thay vì demo màn hình: bắt đầu từ dữ liệu mô phỏng, kiểm split và leakage, huấn luyện baseline/model, hiệu chỉnh uncertainty, sau đó mới xem optimizer có đáng được promote hay không. Mỗi bảng có một đoạn diễn giải ngắn: số nào tốt, số nào đang cảnh báo, và quyết định cuối cùng là gì."),
        _md("## Related Work And Research Standards\n\nCách đánh giá được chọn vì các nghiên cứu wait-time trong bệnh viện thường cần queue-related features, so sánh baseline, feature importance và phân tích theo từng task/scenario. Với uncertainty, raw quantile regression dễ under-cover, nên notebook dùng calibration split theo tinh thần conformalized quantile regression. Với xác suất readiness, notebook đọc Brier skill cùng reliability bins vì Brier một mình không đủ tách calibration khỏi discrimination.\n\nReferences used for this notebook:\n\n- TRIPOD+AI: transparent reporting for prediction model development/validation.\n- DECIDE-AI: early-stage evaluation of AI decision-support systems in healthcare.\n- NIST AI RMF: govern/map/measure/manage risk framing for trustworthy AI.\n- Romano, Patterson, Candes, Conformalized Quantile Regression, NeurIPS 2019.\n- Outpatient and ED wait-time prediction studies emphasizing queue/load features, interpretable feature importance, and subgroup/fairness checks.\n\nSource links: https://www.tripod-statement.org/ | https://www.nature.com/articles/s41591-022-01772-9 | https://www.nist.gov/itl/ai-risk-management-framework | https://proceedings.neurips.cc/paper/2019/hash/5103c3584b063c431bd1268e9b5e76fb-Abstract.html | https://pmc.ncbi.nlm.nih.gov/articles/PMC10730972/ | https://pmc.ncbi.nlm.nih.gov/articles/PMC11917090/"),
        _md("## Dataset Card\n\nBảng này trả lời câu hỏi đầu tiên của một reviewer: dữ liệu đến từ đâu, version nào, có bao nhiêu row, và model family nào đang được đánh giá. Vì đây là synthetic simulator, mọi kết luận chỉ có giá trị cho demo/research.\n\n" + _kv_table({
            "run_id": manifest.get("run_id"),
            "model_family": manifest.get("model_family"),
            "event_schema_version": manifest.get("event_schema_version"),
            "feature_view_version": manifest.get("feature_view_version"),
            "label_version": manifest.get("label_version"),
            "event_rows": summary.get("event_rows"),
            "snapshot_rows": summary.get("snapshot_rows"),
            "label_rows": summary.get("label_rows"),
        })),
        _md("## Temporal Split And Locked Test Guard\n\nTrain/calibration/validation được tách theo thời gian để giảm leakage qua tương lai. Locked test vẫn đóng trong run này; notebook không dùng test split để tuning. Đây là guard quan trọng hơn việc metric nhìn đẹp.\n\n" + _kv_table({
            "final_evaluation_split": manifest.get("final_evaluation_split"),
            "locked_test_opened": manifest.get("locked_test_opened"),
            "locked_test_used_for_tuning": manifest.get("locked_test_used_for_tuning"),
            "config_sha256": manifest.get("config_sha256"),
            "git_commit": manifest.get("git_commit"),
        }) + "\n\n" + _table(pd.DataFrame(manifest.get("split_rows", {})).T.reset_index().rename(columns={"index": "split"}))),
        _md("## Feature And Label Construction\n\nReviewer cần biết model có học từ tín hiệu hợp lệ hay vô tình nhìn thấy label/future. `future_leakage_violations=0` là yêu cầu cứng; `unknown_gap_ratio` cho biết label decomposition có còn khoảng thời gian không giải thích được không.\n\n" + _kv_table({
            "future_leakage_violations": summary.get("future_leakage_violations"),
            "unknown_gap_ratio": summary.get("unknown_gap_ratio"),
            "critical_scenario_failures": summary.get("critical_scenario_failures"),
        })),
        _md("## Baseline Vs Model Metrics\n\nĐiều kết quả này nói với mình: `wait_mae_skill` dương nghĩa là model dự báo wait tốt hơn baseline; `p90_coverage` phải nằm trong gate 0.85-0.95 để interval đủ tin cậy nhưng không quá rộng; `wis` phạt cả sai median lẫn interval quá rộng.\n\n" + _kv_table(prediction)),
        _md("## Calibration And Brier Skill\n\nBảng reliability chia xác suất readiness thành các bin. Nếu `mean_predicted_ready` gần `observed_ready_rate`, xác suất có thể đọc như confidence. Brier skill dương là tốt, nhưng notebook vẫn xem bins vì calibration curve mới cho thấy model tự tin lệch ở đâu.\n\n" + _table(_read_csv(run_dir / "metrics/calibration_bins.csv")) + f"\n\n![calibration]({_image_path(run_dir, 'wait_calibration.png')})"),
        _md("## Policy And Optimizer Metrics\n\nĐây không phải clinical outcome; nó là synthetic operational proxy. `completion_reduction` và `hospital_wait_reduction` cho biết route policy có giảm thời gian không; `missed_call_reduction` âm là cảnh báo readiness policy đang gọi hơi sớm hoặc xác suất chưa calibrated đủ cho hành vi vắng mặt.\n\n" + _kv_table(policy) + f"\n\n![policy]({_image_path(run_dir, 'outcome_comparison.png')})"),
        _md("## Scenario And Subgroup Failure Analysis\n\nMột model tốt trung bình vẫn có thể tệ trên incident hoặc nhóm mobility chậm. Phần này là nơi tìm failure mode thay vì chỉ khoe metric tổng.\n\n### Scenario\n\n" + _table(_read_csv(run_dir / "metrics/scenario_metrics.csv")) + "\n\n### Subgroup\n\n" + _table(_read_csv(run_dir / "metrics/subgroup_metrics.csv")) + f"\n\n![subgroup]({_image_path(run_dir, 'workload_balance.png')})"),
        _md("## Ablation Study\n\nAblation trả lời câu hỏi: model tốt vì nhóm feature nào. Nếu bỏ projected load mà metric tụt mạnh, queue/load đang là signal thật; nếu bỏ behavior mà readiness tệ đi, patient behavior đang có giá trị.\n\n" + _table(_read_csv(run_dir / "metrics/ablation_metrics.csv"))),
        _md("## Feature Importance\n\nFeature importance giúp reviewer kiểm tra model có dựa vào tín hiệu hợp lý như workload/queue, mobility, scenario hay đang vô tình bám vào biến không nên dùng. Identifiers và latent synthetic profile đã bị block khỏi feature set.\n\n" + _table(_read_csv(run_dir / "metrics/feature_importance.csv"))),
        _md("## Champion And Gates\n\nGate là phần chống tự khen. Model chỉ được promote nếu vừa có skill, vừa có interval coverage, vừa không vi phạm hard constraints. Nếu status bị rejected, notebook phải giải thích lý do và coi đó là việc cần cải thiện tiếp.\n\n" + _kv_table({
            "champion": manifest.get("champion"),
            "champion_reason": manifest.get("champion_reason"),
            "final_status": manifest.get("final_status"),
            "us2_ovs_score": ovs.get("score"),
            "hard_gate_failures": ", ".join(hard_failures),
        })),
        _md("## Conclusion\n\nAI đang học từ synthetic simulator; deployed UI có thể dùng artifact accepted cho next-room recommendation nhưng vẫn là mock/synthetic demo. Kết luận cần đọc theo gate: nếu `final_status=ACCEPTED/PASSED`, model đủ tốt cho demo offline/champion artifact; nếu `REJECTED`, notebook đã chỉ ra metric fail và runtime phải dùng fallback. Bước nghiêm túc tiếp theo là thay synthetic split bằng real audited operational episodes trước mọi tuyên bố real-world."),
    ]
    notebook = {
        "cells": cells,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "pygments_lexer": "ipython3"},
            "run_dir": str(run_dir),
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(notebook, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path


def _md(text: str) -> dict[str, Any]:
    return {"cell_type": "markdown", "metadata": {}, "source": text.splitlines(keepends=True)}


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path)


def _kv_table(values: dict[str, Any]) -> str:
    rows = [{"metric": key, "value": _format(value)} for key, value in values.items()]
    return _table(pd.DataFrame(rows))


def _table(frame: pd.DataFrame, max_rows: int = 12) -> str:
    if frame.empty:
        return "_No rows._"
    view = frame.head(max_rows).copy()
    columns = [str(column) for column in view.columns]
    lines = ["| " + " | ".join(columns) + " |", "| " + " | ".join(["---"] * len(columns)) + " |"]
    for _, row in view.iterrows():
        lines.append("| " + " | ".join(_format(row[column]) for column in view.columns) + " |")
    if len(frame) > max_rows:
        lines.append(f"\n_Showing {max_rows} of {len(frame)} rows._")
    return "\n".join(lines)


def _format(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:.4f}"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return "" if value is None else str(value).replace("|", "\\|")


def _image_path(run_dir: Path, name: str) -> str:
    return str((run_dir / "reports" / name).resolve()).replace("\\", "/")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--artifact-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args(argv)
    run_dir = run_research_pack(args.config, artifact_root=args.artifact_root, reduced=args.reduced)
    build_notebook(run_dir, args.output)
    print(f"NOTEBOOK_WRITTEN {args.output}")
    print(f"RUN_DIR {run_dir}")


if __name__ == "__main__":
    main()
