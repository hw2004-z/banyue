"""Agent 离线测试：模型与 EDA 均使用可控替身，不访问网络。"""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from banyue.agent import (
    AgentError,
    BoardAgent,
    ModelResponse,
    extract_design_json,
)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "vest_mb.design.json"
EXAMPLE_V02 = ROOT / "examples" / "vest_mb_v02.design.json"


class FakeModel:
    def __init__(self, text: str) -> None:
        self.text = text
        self.prompt = ""

    def complete(self, system: str, prompt: str) -> ModelResponse:
        self.prompt = prompt
        return ModelResponse(
            text=self.text,
            model="fake/test-model",
            response_id="resp-test",
            usage={"total_tokens": 42},
        )


class FakeFlow:
    result = {"ok": True, "stages": {}}
    instances = []

    def __init__(self, design, out, **kwargs) -> None:
        self.design = design
        self.out = Path(out)
        self.kwargs = kwargs
        type(self).instances.append(self)

    def build(self):
        return copy.deepcopy(type(self).result)


class ExtractDesignTest(unittest.TestCase):
    def test_accepts_fenced_json(self) -> None:
        design = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        text = "分析结果如下\n```json\n" + json.dumps(design, ensure_ascii=False) + "\n```"
        self.assertEqual(extract_design_json(text)["name"], "VEST-MB")

    def test_rejects_non_design_json(self) -> None:
        with self.assertRaises(AgentError):
            extract_design_json('{"ok": true}')


class BoardAgentTest(unittest.TestCase):
    def setUp(self) -> None:
        FakeFlow.result = {"ok": True, "stages": {}}
        FakeFlow.instances = []
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_provided_design_runs_offline_without_model(self) -> None:
        report = BoardAgent().run("", self.out, design_path=EXAMPLE)
        self.assertTrue(report["ok"])
        self.assertEqual(report["status"], "planned")
        self.assertEqual(report["model"]["mode"], "provided")
        self.assertTrue((self.out / "design.json").is_file())
        self.assertTrue((self.out / "agent_report.json").is_file())

    def test_model_design_is_saved_and_auditable(self) -> None:
        raw = EXAMPLE.read_text(encoding="utf-8")
        model = FakeModel("```json\n" + raw + "\n```")
        report = BoardAgent(model).run("做一块 VEST-MB", self.out)
        self.assertTrue(report["ok"])
        self.assertEqual(report["model"]["model"], "fake/test-model")
        self.assertIn("VEST-MB", model.prompt)
        self.assertTrue((self.out / "brief.txt").is_file())
        self.assertTrue((self.out / "model_response.txt").is_file())

    def test_invalid_model_design_never_reaches_flow(self) -> None:
        model = FakeModel('{"name":"BAD","components":[],"nets":[]}')
        report = BoardAgent(model, flow_factory=FakeFlow).run(
            "无效设计", self.out, execute=True
        )
        self.assertFalse(report["ok"])
        self.assertEqual(report["error"]["code"], "DESIGN_INVALID")
        self.assertEqual(FakeFlow.instances, [])

    def test_missing_model_is_reported(self) -> None:
        report = BoardAgent().run("一块新板", self.out)
        self.assertFalse(report["ok"])
        self.assertEqual(report["error"]["code"], "MODEL_NOT_CONFIGURED")
        self.assertTrue((self.out / "agent_report.json").is_file())

    def test_revision_diff_and_flow_execution(self) -> None:
        model = FakeModel(EXAMPLE_V02.read_text(encoding="utf-8"))
        report = BoardAgent(model, flow_factory=FakeFlow).revise(
            EXAMPLE,
            "去掉外部 ADS1115，呼吸带直连 GPIO0",
            self.out,
            execute=True,
            flow_options={"mode": "new"},
        )
        self.assertTrue(report["ok"])
        self.assertEqual(report["diff"]["components"]["removed"], ["U3"])
        self.assertEqual(report["diff"]["locked_broken"], [])
        self.assertEqual(len(FakeFlow.instances), 1)
        self.assertEqual(len(FakeFlow.instances[0].design.components), 19)

    def test_locked_revision_is_rejected_before_flow(self) -> None:
        changed = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        changed["board_size_mm"] = [46, 35]
        changed["locked"]["board_size_mm"] = [46, 35]
        model = FakeModel(json.dumps(changed, ensure_ascii=False))
        report = BoardAgent(model, flow_factory=FakeFlow).revise(
            EXAMPLE, "板框改成 46×35", self.out, execute=True
        )
        self.assertFalse(report["ok"])
        self.assertEqual(report["error"]["code"], "LOCKED_CONSTRAINT_BROKEN")
        self.assertEqual(FakeFlow.instances, [])
        self.assertTrue((self.out / "design_diff.json").is_file())

    def test_flow_failure_is_not_reported_as_success(self) -> None:
        FakeFlow.result = {"ok": False, "failed_stages": ["verify"]}
        report = BoardAgent(flow_factory=FakeFlow).run(
            "", self.out, design_path=EXAMPLE, execute=True
        )
        self.assertFalse(report["ok"])
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["flow"]["failed_stages"], ["verify"])


if __name__ == "__main__":
    unittest.main()
