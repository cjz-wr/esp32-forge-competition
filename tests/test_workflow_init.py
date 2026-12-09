import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from workflow_init import bootstrap_hardware_project


class TestWorkflowInit(unittest.TestCase):
    def test_bootstrap_creates_standard_workflow_and_spec_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = bootstrap_hardware_project(
                target_dir=Path(tmp) / "demo_board",
                project_name="demo-weather",
                wish="做一个ESP32桌面温湿度小站",
                mode="gated",
                assembly_mode="hybrid",
                init_git=False,
            )
            root = Path(res["project_dir"])
            self.assertTrue((root / ".workflow" / "readme.md").exists())
            self.assertTrue((root / ".workflow" / "plan" / "hardware-session.md").exists())
            self.assertTrue((root / ".workflow" / "AGENTS.md").exists())
            self.assertTrue((root / ".workflow" / "decision.md").exists())
            self.assertTrue((root / "spec").is_dir())
            self.assertTrue((root / "docs").is_dir())


if __name__ == "__main__":
    unittest.main()
