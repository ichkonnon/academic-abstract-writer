# -*- coding: utf-8 -*-
"""Tests for scripts/check_abstract.py (standard library only)."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
EXAMPLES = ROOT / "assets" / "examples"
sys.path.insert(0, str(SCRIPTS))

import check_abstract as ca  # noqa: E402


def read_example(name):
    return (EXAMPLES / name).read_text(encoding="utf-8")


def status_map(report):
    return {c["id"]: c["status"] for c in report["checks"]}


class ExampleTests(unittest.TestCase):
    def test_journal_zh_example(self):
        report = ca.check_text(read_example("journal-zh.txt"), "journal", "zh")
        self.assertTrue(report["summary"]["ok"])
        self.assertEqual(report["summary"]["warn"], 0)
        self.assertEqual(report["metrics"]["sentences"], 6)
        self.assertEqual(report["metrics"]["paragraphs"], 1)
        self.assertGreaterEqual(report["metrics"]["cjk_chars"], 250)

    def test_journal_en_example(self):
        report = ca.check_text(read_example("journal-en.txt"), "journal", "en")
        self.assertTrue(report["summary"]["ok"])
        self.assertEqual(report["summary"]["warn"], 0)
        self.assertEqual(report["metrics"]["sentences"], 6)
        self.assertEqual(report["metrics"]["paragraphs"], 1)
        self.assertGreaterEqual(report["metrics"]["en_words"], 150)

    def test_thesis_zh_example(self):
        report = ca.check_text(read_example("thesis-zh.txt"), "thesis", "zh")
        self.assertTrue(report["summary"]["ok"])
        self.assertEqual(report["summary"]["warn"], 0)
        self.assertEqual(report["metrics"]["paragraphs"], 4)
        self.assertEqual(status_map(report)["content_1_opening"], "pass")
        self.assertEqual(status_map(report)["content_1_steps"], "pass")
        self.assertEqual(status_map(report)["content_3_results"], "pass")

    def test_thesis_en_example(self):
        report = ca.check_text(read_example("thesis-en.txt"), "thesis", "en")
        self.assertTrue(report["summary"]["ok"])
        self.assertEqual(report["summary"]["warn"], 0)
        self.assertEqual(report["metrics"]["paragraphs"], 4)
        self.assertEqual(status_map(report)["content_2_steps"], "pass")

    def test_thesis_pair_alignment(self):
        report = ca.check_pair(
            read_example("thesis-zh.txt"), read_example("thesis-en.txt"), "thesis"
        )
        self.assertTrue(report["summary"]["ok"])
        self.assertEqual(report["summary"]["error"], 0)
        self.assertEqual(report["alignment"]["checks"][0]["status"], "pass")


class JournalRuleTests(unittest.TestCase):
    def test_missing_gap_is_error(self):
        text = (
            "随着高端装备向高速化方向发展，旋转机械的服役可靠性受到广泛关注。"
            "滚动轴承作为旋转机械的关键支撑部件，广泛应用于风电和机床等领域，其运行状态直接影响整机性能。"
            "然而，轴承在长期交变载荷下易发生疲劳剥落，一旦失效将导致设备停机，因此实现早期诊断具有重要意义。"
            "基于此，本文提出一种融合注意力机制的诊断方法，实现了强噪声下的故障识别。"
            "实验结果表明，该方法准确率达到99.0%，验证了有效性，为工程应用提供了技术支撑。"
        )
        report = ca.check_text(text, "journal", "zh")
        self.assertEqual(status_map(report)["gap"], "error")
        self.assertFalse(report["summary"]["ok"])

    def test_placeholder_is_error(self):
        text = (
            "随着高端装备发展，旋转机械的可靠性受到广泛关注。"
            "滚动轴承作为关键支撑部件，广泛应用于风电领域。"
            "然而，轴承易发生疲劳剥落，导致设备停机，因此早期诊断具有重要意义。"
            "当前研究仍存在特征提取困难、准确率低等问题。"
            "基于此，本文提出一种[待补充：方法名]，实现了故障识别。"
            "结果表明，该方法准确率达到[XX]%，为工程应用提供了技术支撑。"
        )
        report = ca.check_text(text, "journal", "zh")
        self.assertEqual(status_map(report)["placeholders"], "error")
        self.assertFalse(report["summary"]["ok"])

    def test_two_paragraphs_is_error(self):
        text = read_example("journal-zh.txt") + "\n\n" + "基于此，本文进一步讨论了工程应用。"
        report = ca.check_text(text, "journal", "zh")
        self.assertEqual(status_map(report)["paragraphs"], "error")

    def test_first_sentence_method_warning(self):
        text = (
            "随着高端装备发展，本文提出一种轴承诊断方法并实现了故障识别。"
            "滚动轴承作为关键支撑部件，广泛应用于风电领域。"
            "然而，轴承易发生疲劳剥落，导致设备停机，因此早期诊断具有重要意义。"
            "当前研究仍存在特征提取困难、准确率低等问题。"
            "基于此，本文提出一种融合注意力机制的方法，实现了强噪声下的故障识别。"
            "结果表明，该方法准确率达到99.0%，为工程应用提供了技术支撑。"
        )
        report = ca.check_text(text, "journal", "zh")
        self.assertEqual(status_map(report)["first_sentence"], "warn")


class ThesisRuleTests(unittest.TestCase):
    def _background(self):
        return (
            "随着风电装机容量的持续增长，风电机组的运行可靠性受到广泛关注。"
            "齿轮箱作为风电机组传动系统的核心部件，承担着增速传动的关键功能，其成本约占整机成本的20%。"
            "然而，齿轮箱长期工作在变载荷工况下，易发生齿面磨损和断齿故障，一旦失效将导致长时间停机和高额维修成本。"
            "因此，实现早期故障的准确诊断，对于降低运维成本、保障机组安全稳定运行具有重要意义。"
            "近年来，基于振动信号的智能诊断已成为研究热点，现有研究通常通过信号处理提取特征，分析特征与故障状态的映射关系，进而识别故障类型。"
            "然而，当前研究在变转速工况下仍存在特征判别性不足、诊断准确率低等问题，严重制约了现场应用。"
            "基于此，本文为解决上述问题，围绕齿轮箱故障诊断开展研究，主要研究内容如下。"
        )

    def test_single_paragraph_is_error(self):
        report = ca.check_text(self._background(), "thesis", "zh")
        self.assertEqual(status_map(report)["paragraphs"], "error")
        self.assertFalse(report["summary"]["ok"])

    def test_missing_result_is_error(self):
        content = (
            "（1）为了提取变转速工况下的微弱故障特征，本文提出一种阶次跟踪诊断方法。"
            "首先，构建转速同步采样模型，完成信号平稳化；然后，设计自适应时频分析模块，实现特征增强；"
            "最后，采用敏感特征选择策略，完成故障识别。该方法在变转速工况下具有较好的特征提取能力，"
            "可为后续故障诊断提供数据基础。"
        )
        report = ca.check_text(self._background() + "\n\n" + content, "thesis", "zh")
        self.assertEqual(status_map(report)["content_1_results"], "error")
        self.assertFalse(report["summary"]["ok"])

    def test_step_order_is_error(self):
        content = (
            "（1）针对强噪声下特征提取困难的问题，本文提出一种多尺度注意力诊断方法。"
            "首先，设计多尺度卷积模块，完成多尺度特征表示；最后，输入分类器完成故障识别；"
            "然后，引入通道注意力模块，增强敏感特征并抑制噪声。"
            "结果表明，该方法在含噪数据集上的准确率优于对比方法，为现场诊断提供了可行方案。"
        )
        report = ca.check_text(self._background() + "\n\n" + content, "thesis", "zh")
        self.assertEqual(status_map(report)["content_1_steps"], "error")

    def test_mixed_opening_is_warning(self):
        content = (
            "（1）为了在强噪声下识别故障，针对现有模型泛化能力弱的问题，本文提出一种注意力诊断方法。"
            "首先，设计多尺度卷积模块，完成特征表示；然后，引入通道注意力模块，增强敏感特征；"
            "最后，采用标签平滑策略，提升泛化能力。"
            "结果表明，该方法在含噪数据集上的准确率优于对比方法，为现场诊断提供了可行方案。"
        )
        report = ca.check_text(self._background() + "\n\n" + content, "thesis", "zh")
        self.assertEqual(status_map(report)["content_1_opening"], "warn")

    def test_optional_closing_is_not_content(self):
        content = (
            "（1）针对强噪声下特征提取困难的问题，本文提出一种多尺度注意力诊断方法。"
            "首先，设计多尺度卷积模块，完成多尺度特征表示；然后，引入通道注意力模块，增强敏感特征并抑制噪声；"
            "最后，采用标签平滑策略，提升泛化能力。"
            "结果表明，该方法在含噪数据集上的准确率优于对比方法，为现场诊断提供了可行方案。"
        )
        closing = "本文研究成果可为风电机组齿轮箱的智能运维提供理论依据和技术支撑。"
        report = ca.check_text(
            self._background() + "\n\n" + content + "\n\n" + closing, "thesis", "zh"
        )
        self.assertEqual(status_map(report)["closing"], "info")
        self.assertEqual(status_map(report)["content_count"], "warn")  # only one content paragraph
        self.assertTrue(report["summary"]["ok"])


class NumberAndCliTests(unittest.TestCase):
    def test_extract_numbers_units_and_thousands(self):
        tokens = ca.extract_numbers("准确率 97.8%，提升 8.5 个百分点，成本 20%，样本 1,200 个，温度 25℃。")
        self.assertIn(("97.8", "%"), tokens)
        self.assertIn(("8.5", ""), tokens)
        self.assertIn(("20", "%"), tokens)
        self.assertIn(("1200", ""), tokens)
        self.assertIn(("25", "°C"), tokens)

    def test_percent_vs_percentage_points_mismatch(self):
        zh = (
            "随着风电装机容量的持续增长，风电机组的运行可靠性受到广泛关注。"
            "齿轮箱作为风电机组传动系统的核心部件，承担着增速传动的关键功能。"
            "然而，齿轮箱长期工作在变载荷工况下，易发生齿面磨损和断齿故障，一旦失效将导致长时间停机。"
            "因此，实现早期故障的准确诊断，对于降低运维成本、保障机组安全稳定运行具有重要意义。"
            "近年来，智能诊断已成为研究热点，现有研究通常通过信号处理提取特征，分析特征与故障状态的映射关系。"
            "然而，当前研究在变转速工况下仍存在特征判别性不足、诊断准确率低等问题，严重制约了现场应用。"
            "基于此，本文为解决上述问题，围绕齿轮箱故障诊断开展研究，主要研究内容如下。\n\n"
            "（1）针对强噪声下特征提取困难的问题，本文提出一种多尺度注意力诊断方法。"
            "首先，设计多尺度卷积模块，完成多尺度特征表示；然后，引入通道注意力模块，增强敏感特征；"
            "最后，采用标签平滑策略，提升泛化能力。"
            "结果表明，该方法将准确率提升了8.5%，为现场诊断提供了可行方案。"
        )
        en = (
            "With the continuous growth of installed wind power capacity, the operational reliability of wind turbines has attracted widespread attention. "
            "As the core component of the wind turbine drivetrain, the gearbox performs the key function of speed increase. "
            "However, the gearbox operates under variable loads for long periods and is prone to wear and tooth breakage, which can cause prolonged downtime. "
            "Therefore, accurate early fault diagnosis is of great significance for reducing maintenance costs and ensuring safe operation. "
            "In recent years, intelligent diagnosis has become a research hotspot; existing studies typically extract features through signal processing and analyze the mapping between features and fault states. "
            "However, current studies still suffer from insufficient feature discriminability and low accuracy under variable-speed conditions, which seriously restricts field application. "
            "To address these problems, this thesis investigates gearbox fault diagnosis. The main research contents are as follows.\n\n"
            "(1) To address the difficulty of feature extraction under strong noise, this thesis proposes a multi-scale attention diagnosis method. "
            "First, a multi-scale convolution module is designed to obtain a multi-scale feature representation; then, a channel attention module is introduced to enhance sensitive features; finally, label smoothing is adopted to improve generalization. "
            "The results show that the proposed method improves accuracy by 8.5 percentage points and provides a feasible solution for field diagnosis."
        )
        report = ca.check_pair(zh, en, "thesis")
        self.assertEqual(report["alignment"]["checks"][0]["status"], "error")
        self.assertFalse(report["summary"]["ok"])

    def test_cli_json_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "abstract.txt"
            path.write_text(read_example("journal-zh.txt"), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "check_abstract.py"),
                 "--mode", "journal", "--lang", "zh", "--json", str(path)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertTrue(data["summary"]["ok"])
            self.assertEqual(data["mode"], "journal")
            self.assertEqual(data["lang"], "zh")


class SkillPackageTests(unittest.TestCase):
    def test_skill_frontmatter_and_resources(self):
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill.startswith("---\n"))
        self.assertIn("name: academic-abstract-writer", skill)
        self.assertIn("description:", skill)
        self.assertNotIn("TODO", skill)

        expected = [
            "README.md",
            "LICENSE",
            "references/journal-abstract.md",
            "references/thesis-abstract.md",
            "references/bilingual-writing.md",
            "references/quality-gates.md",
            "assets/templates/journal-zh.md",
            "assets/templates/journal-en.md",
            "assets/templates/thesis-zh.md",
            "assets/templates/thesis-en.md",
            "assets/examples/journal-zh.txt",
            "assets/examples/journal-en.txt",
            "assets/examples/thesis-zh.txt",
            "assets/examples/thesis-en.txt",
            "scripts/check_abstract.py",
        ]
        for rel in expected:
            self.assertTrue((ROOT / rel).is_file(), f"missing resource: {rel}")

    def test_original_template_is_preserved(self):
        journal_ref = (ROOT / "references" / "journal-abstract.md").read_text(encoding="utf-8")
        thesis_ref = (ROOT / "references" / "thesis-abstract.md").read_text(encoding="utf-8")
        self.assertIn("背景意义一句话", journal_ref)
        self.assertIn("基于此，本文提出….方法", journal_ref)
        self.assertIn("写法○1", thesis_ref)
        self.assertIn("写法○2", thesis_ref)
        self.assertIn("研究内容如下", thesis_ref)


if __name__ == "__main__":
    unittest.main()
