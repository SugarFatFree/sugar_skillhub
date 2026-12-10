"""仓库级脚本的冒烟测试：check_skillhub 退出码 0，pack 产物包含两个 skill。"""

import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


class CheckerTest(unittest.TestCase):
    def test_no_critical(self):
        proc = subprocess.run([sys.executable, str(REPO / "scripts" / "check_skillhub.py")],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)


class PackagingTest(unittest.TestCase):
    def test_expected_skills_present(self):
        skills_dir = REPO / "plugins" / "social-media" / "skills"
        names = sorted(p.name for p in skills_dir.iterdir() if p.is_dir())
        self.assertIn("xiaoheihe", names)
        self.assertIn("xiaohongshu", names)


if __name__ == "__main__":
    unittest.main()
