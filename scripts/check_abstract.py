#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Heuristic structure checker for Chinese/English academic abstracts.

This script checks form, coverage cues, length, placeholders, and cross-language
number consistency. It does NOT understand semantics: always review the logic
yourself. Standard library only (Python 3.8+).

Usage:
    python check_abstract.py --mode journal --lang zh abstract_zh.txt
    python check_abstract.py --mode thesis --lang en abstract_en.txt
    python check_abstract.py --mode journal --pair abstract_zh.txt abstract_en.txt
    python check_abstract.py --mode thesis --pair abstract_zh.txt abstract_en.txt --json
"""

import argparse
import json
import re
import sys
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

VERSION = "1.0.0"

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
EN_WORD_RE = re.compile(r"[A-Za-z]+(?:['\-][A-Za-z]+)*")
FULLWIDTH_TRANS = str.maketrans("０１２３４５６７８９．％", "0123456789.%")

# ---------------------------------------------------------------------------
# Cue sets (deliberately generous: this is a heuristic linter, not a judge)
# ---------------------------------------------------------------------------

ZH_BACKGROUND = [
    r"随着", r"在.{0,20}(?:领域|背景|趋势|战略|推动|需求|形势)", r"日益", r"广泛关注",
    r"备受关注", r"不断提高", r"持续增长", r"快速发展", r"重要作用", r"重要地位", r"关键作用",
]
ZH_ROLE = [
    r"作为", r"广泛应用于", r"广泛用于", r"承担", r"发挥.{0,8}作用", r"直接影响",
    r"是.{0,15}(?:核心|关键|重要)", r"占.{0,12}(?:比重|比例|成本|停机)", r"关键(?:部件|结构|设备|技术|环节)",
]
ZH_THREAT = [
    r"故障", r"失效", r"老化", r"退化", r"磨损", r"断裂", r"异常", r"缺陷", r"损坏",
    r"威胁", r"导致", r"停机", r"事故", r"安全", r"可靠性", r"稳定性", r"风险", r"后果", r"制约",
]
ZH_GAP = [
    r"仍存在", r"仍(?:较少|不足|缺乏|难以|有待|面临)", r"仍面临",
    r"存在.{0,15}(?:问题|不足|挑战|瓶颈)", r"缺乏", r"难以", r"不足", r"受限", r"准确率低", r"精度低",
    r"效率低", r"泛化能力(?:弱|差|有限)", r"鲁棒性差", r"尚未", r"瓶颈", r"严重制约", r"有待",
    r"相关研究.{0,8}(?:较少|不足)", r"研究.{0,10}(?:较少|不足|薄弱)", r"关注.{0,6}(?:较少|不足|不够)",
    r"亟需", r"亟待", r"不够", r"忽略", r"鲜有", r"性能.{0,8}(?:下降|退化|受限)", r"无法满足",
    r"难以满足", r"面临.{0,10}(?:挑战|瓶颈|困难)",
]
ZH_ACTOR = [r"本文", r"本研究", r"本工作", r"笔者"]
ZH_METHOD = [
    r"提出", r"设计", r"构建", r"建立", r"开发", r"引入", r"融合", r"结合", r"改进",
    r"采用", r"利用", r"方法", r"框架", r"模型", r"算法", r"策略", r"机制", r"网络", r"系统",
]
ZH_RESULTS = [
    r"结果表明", r"结果验证", r"实验(?:结果)?(?:表明|验证|显示)", r"仿真(?:结果)?(?:表明|验证|显示)",
    r"验证了", r"证明了", r"表明", r"显示", r"准确率达到", r"准确率(?:为|达)", r"提升了", r"降低了",
    r"优于", r"误差", r"精度",
]
ZH_VALUE = [
    r"为[^。；]{0,40}(?:提供了?|奠定了?|提供.{0,8}(?:支撑|支持|参考|依据))", r"有效(?:提升|解决|降低|保障|缓解|增强)",
    r"解决了", r"提升了", r"降低了", r"保障了", r"具有重要意义", r"具有重要价值", r"应用前景",
    r"技术支撑", r"技术手段", r"理论基础", r"可行方案",
]
ZH_BG_SIGNIFICANCE = [
    r"重要意义", r"重要价值", r"至关重要", r"能够降低", r"降低.{0,12}(?:成本|风险)", r"减少",
    r"保障.{0,18}(?:安全|可靠|稳定)", r"提高.{0,12}(?:可靠性|安全性|效率)", r"具有重要",
]
ZH_BG_STATUS = [
    r"近年来", r"研究热点", r"主流", r"有效途径", r"研究路线", r"通常通过",
    r"通过.{0,30}(?:分析|提取|建立|构建|获取)", r"已成为", r"现有研究(?:通常|多|主要)",
]
ZH_TRANSITION = [
    r"基于此", r"为此", r"针对上述", r"为解决上述", r"本文.{0,45}(?:研究|开展)",
    r"研究内容如下", r"主要研究内容", r"主要内容如下", r"开展研究",
]
ZH_PURPOSE = [r"为了", r"为实现", r"以提高", r"旨在", r"以.{0,12}为目标"]
ZH_PROBLEM = [r"针对", r"面向", r"为解决", r"鉴于", r"考虑到", r"围绕.{0,20}问题"]
ZH_CLOSING = [r"^综上", r"^总体", r"^本文(?:研究)?成果", r"^研究成果", r"^本研究", r"^本文研究"]
ZH_STEPS = [
    ("first", [r"首先", r"第一(?:，|,|步)", r"率先"]),
    ("then", [r"然后", r"随后", r"接着", r"其次", r"在此基础上", r"之后"]),
    ("finally", [r"最后", r"最终"]),
]

EN_BACKGROUND = [
    r"\bwith the\b", r"\bas .{0,50}\b(?:develop|advance|grow|increase|deploy|expand|rise)\w*\b",
    r"\bin recent years\b", r"\bhas (?:attracted|become|drawn)\b", r"\bincreasingly\b",
    r"\bwidely used\b", r"\bplays? (?:a|an) (?:key|critical|important|vital)\b",
    r"\brapid (?:development|growth|deployment|expansion)\b",
]
EN_ROLE = [
    r"\bas (?:a|an|the) .{0,70}\b(?:component|part|technology|technique|unit|device|module|element|step|tool|method|structure|equipment)\b",
    r"\bwidely used\b", r"\bplays? (?:a|an) .{0,30}\brole\b", r"\bserves? as\b",
    r"\b(?:is|are) (?:a|an|the) .{0,45}\b(?:component|part|core|key|unit|element)\b",
    r"\bdirectly determines?\b", r"\baccounts? for\b", r"\bkey (?:component|part|technology|element|structure|equipment)\b",
]
EN_THREAT = [
    r"\bfault", r"\bfail", r"\bdegrad", r"\baging\b", r"\bageing\b", r"\bwear\b", r"\bdamage",
    r"\bdefect", r"\banomal", r"\bthreat", r"\bcompromis", r"\bdowntime", r"\baccident", r"\bsafety\b",
    r"\breliab", r"\bstabil", r"\brisk", r"\bconsequence", r"\berror", r"\bovercharg", r"\bthermal runaway\b",
    r"\bbreakage\b", r"\bpitting\b",
]
EN_GAP = [
    r"\bremain", r"\black\b", r"\blimited\b", r"\binsufficient\b", r"\bstruggle", r"\bfail to\b",
    r"\bchalleng", r"\blow (?:diagnostic )?accuracy\b", r"\bpoor generalization\b", r"\bgeneralize poorly\b",
    r"\bnot yet\b", r"\bgap\b", r"\bbottleneck\b", r"\bsuffer from\b", r"\bscarcity\b", r"\bdifficulty\b",
    r"\bhardly\b", r"\bunable to\b", r"\boverlook", r"\bignore", r"\bneglect", r"\brarely\b",
    r"\bunderexplored\b", r"\bperformance (?:degrades?|deteriorates?|is limited)\b",
]
EN_ACTOR = [
    r"\bthis (?:paper|study|work|article|thesis|dissertation)\b", r"\bwe\b", r"\bherein\b",
    r"\bin this (?:paper|study|work)\b",
    r"\b(?:is|are|was|were)\s+(?:proposed|presented|developed|designed|introduced)\b",
]
EN_METHOD = [
    r"\bpropos", r"\bpresent", r"\bdevelop", r"\bdesign", r"\bconstruct", r"\bintroduc", r"\bformulat",
    r"\bframework\b", r"\bmethod\b", r"\bmodel\b", r"\balgorithm\b", r"\bapproach\b", r"\bstrategy\b",
    r"\bmechanism\b", r"\bnetwork\b", r"\barchitecture\b", r"\bmodule\b", r"\bemploy", r"\badopt",
]
EN_RESULTS = [
    r"\bresults?\b.{0,80}\b(?:show|demonstrate|indicate|confirm|reveal|verify|suggest)\b",
    r"\bexperiments?\b.{0,80}\b(?:show|demonstrate|confirm|verify|indicate)\b",
    r"\bexperimental results\b", r"\bvalidat", r"\bconfirm", r"\bdemonstrat", r"\bachiev",
    r"\boutperform", r"\bimprov", r"\breduc", r"\baccuracy\b", r"\berror\b",
    r"\bpercentage points?\b", r"\bhigher than\b",
]
EN_VALUE = [
    r"\bprovid", r"\bsupport", r"\bfoundation\b", r"\bfacilitat", r"\benhanc", r"\bimprov", r"\breduc",
    r"\bensur", r"\bsignifican", r"\bpractical\b", r"\bapplication", r"\bpotential\b", r"\breference\b",
    r"\bguidance\b", r"\btechnical (?:support|approach)\b", r"\bfeasible\b", r"\bbenefit",
]
EN_BG_SIGNIFICANCE = [
    r"\bsignifican", r"\bessential\b", r"\bcritical\b", r"\bimportant (?:for|to)\b", r"\breduc",
    r"\bensur", r"\bguarantee", r"\bimprove\b", r"\bmitigat",
]
EN_BG_STATUS = [
    r"\bin recent years\b", r"\bhotspot\b", r"\bhot topic\b", r"\bmainstream\b",
    r"\bresearch (?:route|direction|focus)\b", r"\btypically\b", r"\busually\b",
    r"\bexisting studies\b", r"\bhas become\b", r"\bcommonly\b", r"\bprevailing\b",
]
EN_TRANSITION = [
    r"\bto address (?:these|the above|the aforementioned)?\s*(?:problems|issues|challenges|limitations)\b",
    r"\bto solve (?:these|the above)?\s*(?:problems|issues)\b", r"\bthis thesis\b",
    r"\bthis dissertation\b", r"\bmain research contents?\b", r"\bmain contents?\b",
    r"\binvestigates?\b", r"\bthis (?:paper|study)\b",
]
EN_CLOSING = [
    r"^\s*(?:in summary|overall|taken together|collectively|this thesis|the findings|these findings|the results of this thesis)\b",
]
EN_PURPOSE = [
    r"^\s*(?:\(\d+\)\s*)?to\s+(?!address\b|tackle\b|overcome\b|solve\b|mitigate\b|alleviate\b|reduce the (?:problem|issue|impact|effect) of\b)\w+",
    r"^\s*(?:\(\d+\)\s*)?in order to\b", r"\bfor the purpose of\b", r"\baiming to\b", r"\bwith the aim of\b",
]
EN_PROBLEM = [
    r"\bto address\b", r"\bto tackle\b", r"\bto overcome\b", r"\bto solve\b", r"\bto mitigate\b",
    r"\bto alleviate\b", r"\baiming at\b", r"\bmotivated by\b", r"\bin response to\b", r"\bgiven the\b",
    r"\bconsidering the\b",
]
EN_STEPS = [
    ("first", [r"\bfirst\b", r"\binitially\b", r"\bto begin with\b"]),
    ("then", [r"\bthen\b", r"\bnext\b", r"\bsubsequently\b", r"\bsecond\b", r"\bafter that\b"]),
    ("finally", [r"\bfinally\b", r"\blastly\b", r"\bultimately\b", r"\bas a final step\b"]),
]

PLACEHOLDER_PATTERNS = [
    r"\[[^\]]+\]", r"【[^】]*(?:待补充|待填写|待定|TBD|TODO|占位|槽位)[^】]*】",
    r"(?:待补充|待填写|待定|请填写|请补充)", r"TBD|TODO|XXX|X{2,}",
    r"…", r"\.{3,}", r"_{3,}",
]
CITATION_PATTERNS = [
    r"\[\d+(?:\s*[-,–]\s*\d+)*\]", r"(?<![\w])(?:图|表|式)\s*\d+",
    r"\b(?:Fig(?:ure)?\.?|Table|Eq\.?|Equation)\s*\(?\d+",
]
OVERCLAIM_PATTERNS_ZH = [
    r"首次", r"填补空白", r"国际领先", r"国内外首创", r"完全解决", r"彻底解决", r"完美", r"100%",
    r"必然", r"毫无疑问", r"极大地",
]
OVERCLAIM_PATTERNS_EN = [
    r"\bfor the first time\b", r"\bfirst-ever\b", r"\bfill(?:s)? the gap\b", r"\bworld-leading\b",
    r"\bcompletely (?:solve|eliminate|address)\b", r"\bfully (?:solve|eliminate)\b", r"\b100%\b",
    r"\bperfect(?:ly)?\b", r"\bundoubtedly\b", r"\brevolutionary\b", r"\bbreakthrough\b",
]
VAGUE_RESULT_PATTERNS_ZH = [
    r"效果良好", r"效果显著", r"取得了良好效果", r"性能优良", r"具有重要应用价值", r"取得了一些成果",
]
VAGUE_RESULT_PATTERNS_EN = [
    r"\bgood (?:performance|results?|effect)\b", r"\bexcellent (?:performance|results?)\b",
    r"\bhas (?:a )?good effect\b",
]

LENGTH_TARGETS = {
    "journal": {"zh": (200, 380), "en": (140, 280)},
    "thesis": {"zh": (800, 1700), "en": (500, 1000)},
}

ABBREVIATIONS = ["e.g.", "i.e.", "et al.", "vs.", "Fig.", "Eq.", "No.", "cf.", "approx."]


# ---------------------------------------------------------------------------
# Basic helpers
# ---------------------------------------------------------------------------

def normalize_text(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u3000", " ").replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text.strip()
    # Strip a single leading label such as "摘要：" or "Abstract:".
    text = re.sub(r"^(?:摘\s*要|Abstract)\s*[:：]?\s*\n?", "", text, count=1, flags=re.I)
    return text.strip()


def split_paragraphs(text):
    return [p.strip() for p in re.split(r"\n\s*\n+", text) if p.strip()]


def count_cjk(text):
    return len(CJK_RE.findall(text))


def count_en_words(text):
    return len(EN_WORD_RE.findall(text))


def detect_lang(text):
    cjk = count_cjk(text)
    en = count_en_words(text)
    if cjk == 0 and en == 0:
        return "en"
    if cjk >= 80 and en >= 80:
        return "mixed"
    if cjk >= 30 and cjk >= en * 0.8:
        return "zh"
    if en >= 30:
        return "en"
    return "zh" if cjk >= en else "en"


def split_sentences(text, lang):
    if lang == "zh":
        chunks = re.findall(r"[^。！？!?]+[。！？!?]?", text)
        return [c.strip() for c in chunks if c.strip()]
    protected = text
    for abbr in ABBREVIATIONS:
        protected = protected.replace(abbr, abbr.replace(".", "§"))
    parts = re.split(r"(?<=[.!?])\s+", protected)
    return [p.replace("§", ".").strip() for p in parts if p.strip()]


def find_cues(text, patterns, flags=0):
    hits = []
    for pattern in patterns:
        match = re.search(pattern, text, flags)
        if match:
            hit = match.group(0).strip()
            if hit and hit not in hits:
                hits.append(hit)
    return hits


def add(checks, check_id, label, status, message):
    checks.append({"id": check_id, "label": label, "status": status, "message": message})


def finalize(report, strict=False):
    counts = Counter(c["status"] for c in report["checks"])
    errors = counts.get("error", 0)
    warnings = counts.get("warn", 0)
    report["summary"] = {
        "pass": counts.get("pass", 0),
        "warn": warnings,
        "error": errors,
        "info": counts.get("info", 0),
        "ok": errors == 0 and (not strict or warnings == 0),
    }
    return report


def read_text_file(path):
    path = Path(path)
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise UnicodeDecodeError("utf-8", data, 0, 1, "无法解码文件，请转换为 UTF-8")


# ---------------------------------------------------------------------------
# Journal checks
# ---------------------------------------------------------------------------

def detect_structured(text):
    return bool(re.search(
        r"(?im)^\s*(?:background|objectives?|methods?|results?|conclusions?|significance)\s*[:：]?",
        text,
    ))


def check_length(checks, text, mode, lang):
    if lang == "zh":
        amount = count_cjk(text)
        unit = "汉字"
    else:
        amount = count_en_words(text)
        unit = "words"
    low, high = LENGTH_TARGETS[mode][lang]
    if amount < low:
        add(checks, "length", "篇幅", "warn",
            f"{amount} {unit}，低于参考下限 {low}；如非目标期刊/学校要求，建议补充关键环节。")
    elif amount > high:
        add(checks, "length", "篇幅", "warn",
            f"{amount} {unit}，高于参考上限 {high}；建议压缩背景与修饰语，保留缺口、方法、结果。")
    else:
        add(checks, "length", "篇幅", "pass", f"{amount} {unit}，在参考范围 {low}–{high} 内。")


def check_long_sentences(checks, sentences, lang):
    long_ones = []
    for i, sentence in enumerate(sentences, 1):
        if lang == "zh":
            n = count_cjk(sentence)
            limit = 120
            unit = "汉字"
        else:
            n = count_en_words(sentence)
            limit = 55
            unit = "words"
        if n > limit:
            long_ones.append((i, n, unit))
    if long_ones:
        detail = "、".join(f"第 {i} 句 {n} {unit}" for i, n, unit in long_ones)
        add(checks, "sentence_length", "长句", "warn",
            f"存在偏长句（{detail}），建议拆分为每句一个核心意思。")
    else:
        add(checks, "sentence_length", "长句", "pass", "未发现明显过长句。")


def check_common_form(checks, text, lang):
    placeholder_hits = find_cues(text, PLACEHOLDER_PATTERNS)
    if placeholder_hits:
        add(checks, "placeholders", "占位符", "error",
            f"发现占位符/模板痕迹：{placeholder_hits}；最终摘要中不得保留。")
    else:
        add(checks, "placeholders", "占位符", "pass", "未发现占位符或模板槽位。")

    citation_hits = find_cues(text, CITATION_PATTERNS)
    if citation_hits:
        add(checks, "citations", "引用与图表", "warn",
            f"发现疑似文献引用/图表/公式编号：{citation_hits}；摘要通常不出现这些内容（除非目标期刊要求）。")
    else:
        add(checks, "citations", "引用与图表", "pass", "未发现文献引用、图表或公式编号。")

    overclaim_patterns = OVERCLAIM_PATTERNS_ZH if lang == "zh" else OVERCLAIM_PATTERNS_EN
    flags = 0 if lang == "zh" else re.I
    overclaim_hits = find_cues(text, overclaim_patterns, flags)
    if overclaim_hits:
        add(checks, "overclaim", "结论强度", "warn",
            f"发现需强证据支撑的表述：{overclaim_hits}；无依据时请删除或降调。")
    else:
        add(checks, "overclaim", "结论强度", "pass", "未发现明显的绝对化/无依据拔高表述。")

    vague_patterns = VAGUE_RESULT_PATTERNS_ZH if lang == "zh" else VAGUE_RESULT_PATTERNS_EN
    vague_hits = find_cues(text, vague_patterns, flags)
    if vague_hits:
        add(checks, "vague_results", "结果具体度", "warn",
            f"发现空泛结果表述：{vague_hits}；请替换为验证方式、指标或对比结论。")
    else:
        add(checks, "vague_results", "结果具体度", "pass", "未发现典型空泛结果表述。")


def check_journal(text, lang, checks):
    paragraphs = split_paragraphs(text)
    structured = detect_structured(text)

    if structured:
        add(checks, "paragraphs", "分段", "info", "检测到结构式摘要小标题，跳过“单段”检查。")
    elif len(paragraphs) == 1:
        add(checks, "paragraphs", "分段", "pass", "期刊摘要为单段。")
    else:
        add(checks, "paragraphs", "分段", "error",
            f"检测到 {len(paragraphs)} 段；期刊摘要默认应为 1 段（结构式摘要或期刊另有要求除外）。")

    sets = {
        "background": ("背景意义", ZH_BACKGROUND if lang == "zh" else EN_BACKGROUND, "error"),
        "role": ("对象 A 及其作用", ZH_ROLE if lang == "zh" else EN_ROLE, "warn"),
        "threat": ("故障/失效威胁", ZH_THREAT if lang == "zh" else EN_THREAT, "error"),
        "gap": ("研究缺口", ZH_GAP if lang == "zh" else EN_GAP, "error"),
        "actor": ("研究主体（本文/this paper 等）", ZH_ACTOR if lang == "zh" else EN_ACTOR, "error"),
        "method": ("方法", ZH_METHOD if lang == "zh" else EN_METHOD, "error"),
        "results": ("结果与验证", ZH_RESULTS if lang == "zh" else EN_RESULTS, "error"),
        "value": ("价值/意义", ZH_VALUE if lang == "zh" else EN_VALUE, "warn"),
    }
    flags = 0 if lang == "zh" else re.I
    for check_id, (label, patterns, missing_status) in sets.items():
        hits = find_cues(text, patterns, flags)
        if hits:
            add(checks, check_id, label, "pass", f"已检测到相关表述（如：{'、'.join(hits[:4])}）。")
        else:
            add(checks, check_id, label, missing_status,
                f"未检测到“{label}”的典型表述（启发式检查）；请确认该环节是否存在。")

    sentences = split_sentences(text, lang)
    if not structured:
        if 5 <= len(sentences) <= 8:
            add(checks, "sentence_count", "句数", "pass", f"共 {len(sentences)} 句，符合 5–7 句的参考形态。")
        else:
            add(checks, "sentence_count", "句数", "warn",
                f"共 {len(sentences)} 句，偏离 5–7 句的参考形态；建议合并或拆分。")
        if sentences:
            first = sentences[0]
            early = find_cues(first, ZH_METHOD + ZH_ACTOR + ZH_RESULTS if lang == "zh" else EN_METHOD + EN_ACTOR + EN_RESULTS, flags)
            if early:
                add(checks, "first_sentence", "首句", "warn",
                    f"首句疑似提前出现方法/结果表述（{early[:3]}）；第 1 句应只承担背景。")
            else:
                add(checks, "first_sentence", "首句", "pass", "首句未提前堆叠方法或结果。")

    check_length(checks, text, "journal", lang)
    check_long_sentences(checks, sentences, lang)


# ---------------------------------------------------------------------------
# Thesis checks
# ---------------------------------------------------------------------------

def get_step_positions(text, lang):
    groups = ZH_STEPS if lang == "zh" else EN_STEPS
    flags = 0 if lang == "zh" else re.I
    positions = {}
    for name, patterns in groups:
        best = None
        for pattern in patterns:
            match = re.search(pattern, text, flags)
            if match and (best is None or match.start() < best):
                best = match.start()
        if best is not None:
            positions[name] = best
    return positions


def is_closing(paragraph, lang):
    flags = 0 if lang == "zh" else re.I
    closing_cues = ZH_CLOSING if lang == "zh" else EN_CLOSING
    results_cues = ZH_RESULTS if lang == "zh" else EN_RESULTS
    if not find_cues(paragraph, closing_cues, flags):
        return False
    if get_step_positions(paragraph, lang):
        return False
    if find_cues(paragraph, results_cues, flags):
        return False
    return True


def check_thesis(text, lang, checks):
    paragraphs = split_paragraphs(text)
    if len(paragraphs) < 2:
        add(checks, "paragraphs", "分段", "error",
            "仅检测到 1 段；学位论文摘要应为“背景意义段 + 内容段”，段间请空一行。")
        check_length(checks, text, "thesis", lang)
        check_long_sentences(checks, split_sentences(text, lang), lang)
        return

    background = paragraphs[0]
    rest = paragraphs[1:]
    closing = None
    if rest and is_closing(rest[-1], lang):
        closing = rest.pop()
    content_paragraphs = rest

    if not content_paragraphs:
        add(checks, "paragraphs", "分段", "error",
            "背景段之后未检测到内容段；“研究内容如下”后必须紧跟具体内容段。")
    else:
        add(checks, "paragraphs", "分段", "pass",
            f"共 {len(paragraphs)} 段：1 个背景段 + {len(content_paragraphs)} 个内容段"
            + (" + 1 个总结段。" if closing else "。"))
        if len(content_paragraphs) == 1:
            add(checks, "content_count", "内容段数量", "warn",
                "仅 1 个内容段；若论文有多个研究内容，应按内容分段（通常 2–4 段）。")
        elif len(content_paragraphs) > 4:
            add(checks, "content_count", "内容段数量", "warn",
                f"检测到 {len(content_paragraphs)} 个内容段；建议合并相近内容，通常保留 2–4 个核心内容段。")
        else:
            add(checks, "content_count", "内容段数量", "pass",
                f"{len(content_paragraphs)} 个内容段，符合 2–4 段的参考形态。")

    flags = 0 if lang == "zh" else re.I
    bg_sets = {
        "bg_context": ("背景趋势", ZH_BACKGROUND if lang == "zh" else EN_BACKGROUND, "warn"),
        "bg_object": ("对象关键性", ZH_ROLE if lang == "zh" else EN_ROLE, "error"),
        "bg_consequence": ("失效后果", ZH_THREAT if lang == "zh" else EN_THREAT, "error"),
        "bg_significance": ("检测/解决意义", ZH_BG_SIGNIFICANCE if lang == "zh" else EN_BG_SIGNIFICANCE, "error"),
        "bg_status": ("研究热点与主流路线", ZH_BG_STATUS if lang == "zh" else EN_BG_STATUS, "warn"),
        "bg_gap": ("现有不足", ZH_GAP if lang == "zh" else EN_GAP, "error"),
        "bg_transition": ("过渡到研究内容", ZH_TRANSITION if lang == "zh" else EN_TRANSITION, "error"),
    }
    for check_id, (label, patterns, missing_status) in bg_sets.items():
        hits = find_cues(background, patterns, flags)
        if hits:
            add(checks, check_id, label, "pass", f"背景段已检测到“{label}”（如：{'、'.join(hits[:4])}）。")
        else:
            add(checks, check_id, label, missing_status,
                f"背景段未检测到“{label}”的典型表述（启发式检查）；请确认该环节是否存在。")

    bg_sentences = split_sentences(background, lang)
    if 4 <= len(bg_sentences) <= 10:
        add(checks, "bg_sentence_count", "背景段句数", "pass",
            f"背景段 {len(bg_sentences)} 句，符合 5–8 句的参考形态。")
    else:
        add(checks, "bg_sentence_count", "背景段句数", "warn",
            f"背景段 {len(bg_sentences)} 句，偏离 5–8 句的参考形态。")
    if lang == "zh":
        bg_amount = count_cjk(background)
        if not 150 <= bg_amount <= 600:
            add(checks, "bg_length", "背景段篇幅", "warn",
                f"背景段约 {bg_amount} 汉字，建议控制在 150–600 字。")
    else:
        bg_amount = count_en_words(background)
        if not 90 <= bg_amount <= 350:
            add(checks, "bg_length", "背景段篇幅", "warn",
                f"背景段约 {bg_amount} words，建议控制在 90–350 words。")

    for idx, paragraph in enumerate(content_paragraphs, 1):
        prefix = f"content_{idx}"
        label_prefix = f"内容段（{idx}）"
        sentences = split_sentences(paragraph, lang)
        first = sentences[0] if sentences else paragraph

        purpose_patterns = ZH_PURPOSE if lang == "zh" else EN_PURPOSE
        problem_patterns = ZH_PROBLEM if lang == "zh" else EN_PROBLEM
        has_purpose = bool(find_cues(first, purpose_patterns, flags))
        has_problem = bool(find_cues(first, problem_patterns, flags))

        if has_purpose and has_problem:
            add(checks, f"{prefix}_opening", f"{label_prefix}开头", "warn",
                "首句同时出现目的导向（为了……）和问题导向（针对……）的表述；同一段只保留一种写法。")
        elif has_purpose:
            add(checks, f"{prefix}_opening", f"{label_prefix}开头", "pass",
                "使用写法○1（目的导向：为了……）。")
        elif has_problem:
            add(checks, f"{prefix}_opening", f"{label_prefix}开头", "pass",
                "使用写法○2（问题导向：针对……问题）。")
        else:
            add(checks, f"{prefix}_opening", f"{label_prefix}开头", "error",
                "未检测到“为了……”或“针对……问题”开头；每段应以其中一种写法起笔。")

        method_hits = find_cues(paragraph, ZH_METHOD if lang == "zh" else EN_METHOD, flags)
        if method_hits:
            add(checks, f"{prefix}_method", f"{label_prefix}方法", "pass",
                f"已检测到方法表述（如：{'、'.join(method_hits[:3])}）。")
        else:
            add(checks, f"{prefix}_method", f"{label_prefix}方法", "error",
                "未检测到“提出/设计/构建”等方法表述；内容段必须写明所提方法。")

        positions = get_step_positions(paragraph, lang)
        if len(positions) < 2:
            add(checks, f"{prefix}_steps", f"{label_prefix}三步链", "error",
                "未检测到“首先/然后/最后”递进链（至少需要两个阶段标记）。")
        else:
            ordered = True
            if "first" in positions and "then" in positions and positions["first"] > positions["then"]:
                ordered = False
            if "then" in positions and "finally" in positions and positions["then"] > positions["finally"]:
                ordered = False
            if "first" in positions and "finally" in positions and positions["first"] > positions["finally"]:
                ordered = False
            if not ordered:
                add(checks, f"{prefix}_steps", f"{label_prefix}三步链", "error",
                    "步骤标记顺序不正确；应为“首先→然后→最后”或“First→Then→Finally”。")
            elif len(positions) == 3:
                add(checks, f"{prefix}_steps", f"{label_prefix}三步链", "pass",
                    "已检测到完整的“首先/然后/最后”三步链。")
            else:
                missing = {"first", "then", "finally"} - set(positions)
                missing_label = "、".join({"first": "首先/First", "then": "然后/Then", "finally": "最后/Finally"}[m] for m in sorted(missing))
                add(checks, f"{prefix}_steps", f"{label_prefix}三步链", "warn",
                    f"只检测到两个阶段标记，缺少“{missing_label}”；若确为两步可保留，否则补齐三步。")

        result_hits = find_cues(paragraph, ZH_RESULTS if lang == "zh" else EN_RESULTS, flags)
        if result_hits:
            add(checks, f"{prefix}_results", f"{label_prefix}结果", "pass",
                f"已检测到结果表述（如：{'、'.join(result_hits[:3])}）。")
        else:
            add(checks, f"{prefix}_results", f"{label_prefix}结果", "error",
                "未检测到“结果表明/实验验证”等结果表述；每个内容段都应以结果收束。")

        value_hits = find_cues(paragraph, ZH_VALUE if lang == "zh" else EN_VALUE, flags)
        if value_hits:
            add(checks, f"{prefix}_value", f"{label_prefix}意义", "pass",
                f"已检测到意义/价值表述（如：{'、'.join(value_hits[:3])}）。")
        else:
            add(checks, f"{prefix}_value", f"{label_prefix}意义", "warn",
                "未检测到“为……奠定基础/提供技术手段”等意义表述；建议补一句结果能支撑的意义。")

    if closing:
        add(checks, "closing", "总结段", "info", "检测到可选总结段；请确认它只做整体升华，没有重复各段结果。")

    check_length(checks, text, "thesis", lang)
    all_sentences = split_sentences(text, lang)
    check_long_sentences(checks, all_sentences, lang)


# ---------------------------------------------------------------------------
# Reports and bilingual alignment
# ---------------------------------------------------------------------------

def check_text(text, mode, lang="auto", file_label=None):
    text = normalize_text(text)
    detected = detect_lang(text)
    checks = []

    if lang == "auto":
        lang = detected
    if lang == "mixed" or detected == "mixed":
        add(checks, "language", "语言", "error",
            "检测到中英混排；请拆分为中文、英文两个文件，并使用 --pair 做双语对齐检查。")
        lang = "zh" if count_cjk(text) >= count_en_words(text) else "en"
    else:
        add(checks, "language", "语言", "pass", f"识别语言：{lang}。")

    paragraphs = split_paragraphs(text)
    sentences = split_sentences(text, lang)
    metrics = {
        "cjk_chars": count_cjk(text),
        "en_words": count_en_words(text),
        "sentences": len(sentences),
        "paragraphs": len(paragraphs),
    }

    check_common_form(checks, text, lang)
    if mode == "journal":
        check_journal(text, lang, checks)
    else:
        check_thesis(text, lang, checks)

    report = {
        "tool": "academic-abstract-writer/check_abstract.py",
        "version": VERSION,
        "file": str(file_label) if file_label else None,
        "mode": mode,
        "lang": lang,
        "metrics": metrics,
        "checks": checks,
    }
    return finalize(report)


def extract_numbers(text):
    """Return a list of (normalized_number, unit) tokens."""
    text = text.translate(FULLWIDTH_TRANS)
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    pattern = re.compile(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)(?:\s*(%|‰|°C|℃))?")
    tokens = []
    for match in pattern.finditer(text):
        raw, unit = match.group(1), match.group(2) or ""
        try:
            value = format(Decimal(raw).normalize(), "f")
        except InvalidOperation:
            value = raw
        if unit == "℃":
            unit = "°C"
        tokens.append((value, unit))
    return tokens


def format_number_token(token):
    value, unit = token
    return f"{value}{unit}" if unit else value


def check_pair(zh_text, en_text, mode, zh_label=None, en_label=None):
    zh_text = normalize_text(zh_text)
    en_text = normalize_text(en_text)

    zh_lang = detect_lang(zh_text)
    en_lang = detect_lang(en_text)
    if zh_lang == "en" and en_lang == "zh":
        zh_text, en_text = en_text, zh_text
        zh_label, en_label = en_label, zh_label

    zh_report = check_text(zh_text, mode, "zh", file_label=zh_label)
    en_report = check_text(en_text, mode, "en", file_label=en_label)

    zh_numbers = Counter(extract_numbers(zh_text))
    en_numbers = Counter(extract_numbers(en_text))
    alignment_checks = []
    if zh_numbers == en_numbers:
        shown = ", ".join(format_number_token(t) for t in sorted(zh_numbers))
        message = "中英文数字与单位一致" + (f"：{shown}。" if shown else "（未检测到阿拉伯数字）。")
        add(alignment_checks, "numbers", "数字一致", "pass", message)
    else:
        only_zh = zh_numbers - en_numbers
        only_en = en_numbers - zh_numbers
        parts = []
        if only_zh:
            parts.append("仅中文有：" + ", ".join(format_number_token(t) for t in sorted(only_zh)))
        if only_en:
            parts.append("仅英文有：" + ", ".join(format_number_token(t) for t in sorted(only_en)))
        add(alignment_checks, "numbers", "数字一致", "error",
            "中英文数字/单位不一致，请核对（" + "；".join(parts) + "）。")

    alignment = {"checks": alignment_checks}
    finalize(alignment)
    combined_counts = Counter()
    for report in (zh_report, en_report, alignment):
        for check in report["checks"]:
            combined_counts[check["status"]] += 1
    summary = {
        "pass": combined_counts.get("pass", 0),
        "warn": combined_counts.get("warn", 0),
        "error": combined_counts.get("error", 0),
        "info": combined_counts.get("info", 0),
        "ok": combined_counts.get("error", 0) == 0,
    }
    return {
        "tool": "academic-abstract-writer/check_abstract.py",
        "version": VERSION,
        "mode": mode,
        "zh": zh_report,
        "en": en_report,
        "alignment": alignment,
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def print_report(report, title=None):
    if title:
        print(title)
    if report.get("file"):
        print(f"file: {report['file']}")
    metrics = report["metrics"]
    print(
        f"mode: {report['mode']} | lang: {report['lang']} | "
        f"cjk_chars: {metrics['cjk_chars']} | en_words: {metrics['en_words']} | "
        f"sentences: {metrics['sentences']} | paragraphs: {metrics['paragraphs']}"
    )
    for check in report["checks"]:
        status = check["status"].upper().ljust(5)
        print(f"[{status}] {check['label']}: {check['message']}")
    summary = report["summary"]
    verdict = "OK" if summary["ok"] else "NEEDS REVISION"
    print(
        f"summary: {summary['pass']} pass, {summary['warn']} warn, "
        f"{summary['error']} error -> {verdict}\n"
    )


def build_parser():
    parser = argparse.ArgumentParser(
        description="Heuristic structure checker for Chinese/English academic abstracts."
    )
    parser.add_argument("--mode", choices=["journal", "thesis"], required=True,
                        help="journal = 期刊论文摘要; thesis = 学位论文摘要")
    parser.add_argument("--lang", choices=["auto", "zh", "en"], default="auto",
                        help="language of the single input file (default: auto)")
    parser.add_argument("--pair", nargs=2, metavar=("ZH_FILE", "EN_FILE"),
                        help="check Chinese and English versions and compare numbers")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    parser.add_argument("--strict", action="store_true", help="treat warnings as failure")
    parser.add_argument("text", nargs="?", help="abstract text file (single-language mode)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    return parser


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.pair:
            zh_path, en_path = args.pair
            zh_text = read_text_file(zh_path)
            en_text = read_text_file(en_path)
            report = check_pair(zh_text, en_text, args.mode, zh_path, en_path)
            if args.strict:
                report["summary"]["ok"] = report["summary"]["ok"] and report["summary"]["warn"] == 0
                for part in ("zh", "en", "alignment"):
                    report[part]["summary"]["ok"] = (
                        report[part]["summary"]["ok"] and report[part]["summary"]["warn"] == 0
                    )
            if args.json:
                print(json.dumps(report, ensure_ascii=False, indent=2))
            else:
                print("=== Chinese version ===")
                print_report(report["zh"])
                print("=== English version ===")
                print_report(report["en"])
                print("=== Bilingual alignment ===")
                for check in report["alignment"]["checks"]:
                    print(f"[{check['status'].upper().ljust(5)}] {check['label']}: {check['message']}")
                summary = report["summary"]
                print(f"\nOVERALL: {summary['pass']} pass, {summary['warn']} warn, "
                      f"{summary['error']} error -> {'OK' if summary['ok'] else 'NEEDS REVISION'}")
            return 0 if report["summary"]["ok"] else 1

        if not args.text:
            parser.error("provide a text file, or use --pair ZH_FILE EN_FILE")
        text = read_text_file(args.text)
        report = check_text(text, args.mode, args.lang, file_label=args.text)
        if args.strict:
            report["summary"]["ok"] = report["summary"]["ok"] and report["summary"]["warn"] == 0
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print_report(report)
        return 0 if report["summary"]["ok"] else 1

    except FileNotFoundError as exc:
        print(f"ERROR: file not found: {exc.filename}", file=sys.stderr)
        return 2
    except UnicodeDecodeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
