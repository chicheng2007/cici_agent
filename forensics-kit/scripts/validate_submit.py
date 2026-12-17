#!/usr/bin/env python3
"""
validate_submit.py — 答案格式校验器（纯规则，不依赖模型、不依赖 agent core）

这是投入产出比最高的检查：多选题只对 1/4 的问题全部出在「答案形态不对」上，
与模型能力毫无关系。规则写死，零成本、可离线跑、可塞进任何 CI。

用法：
  python3 validate_submit.py data/submit.jsonl
  python3 validate_submit.py data/submit.jsonl --questions data/questions.json
  python3 validate_submit.py data/submit.jsonl --json
"""
import argparse
import json
import re
import sys
from pathlib import Path

RE_HASH = re.compile(r"^[0-9a-fA-F]{32}$|^[0-9a-fA-F]{40}$|^[0-9a-fA-F]{64}$")
RE_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}$")
RE_IP = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
RE_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
RE_DOMAIN = re.compile(r"^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
RE_OPTIONS = re.compile(r"^[A-F](,[A-F])*$")
MULTI_CHARS = set("ABCDEF")


def validate_one(rec, qmeta=None):
    """返回问题列表，空列表表示通过。"""
    issues = []
    atype = (rec.get("type") or "").lower()
    ans = rec.get("answer")
    ans_s = "" if ans is None else str(ans).strip()
    qmeta = qmeta or {}

    if not atype:
        issues.append("缺少 type 字段")
    if ans_s == "":
        issues.append("答案为空（确认是否已穷尽工具链；能取到就填满）")
        return issues

    if atype in ("multi", "single"):
        if not RE_OPTIONS.match(ans_s):
            if re.match(r"^[A-F][A-F,\s]*$", ans_s):
                issues.append(f"选项格式应为逗号分隔无空格: '{ans_s}'")
            else:
                issues.append(f"选项题只允许输出字母（如 A,B,E），实际: '{ans_s[:60]}'")
        else:
            opts = ans_s.split(",")
            if atype == "single" and len(opts) > 1:
                issues.append(f"单选题给了多个选项: {ans_s}")
            if atype == "multi" and len(set(opts)) != len(opts):
                issues.append(f"选项重复: {ans_s}")
            if any(o not in MULTI_CHARS for o in opts):
                issues.append(f"选项超出 A-F: {ans_s}")
            mx = qmeta.get("max_options")
            if mx and len(opts) > mx:
                issues.append(f"选项数超过题目上限 {mx}: {ans_s}")

    if atype == "judge":
        if ans_s not in ("正确", "错误", "对", "错", "true", "false", "T", "F"):
            issues.append(f"判断题应输出 正确/错误，实际: '{ans_s[:40]}'")

    if atype == "fill":
        fmt = (qmeta.get("format") or "").lower()
        if any(k in fmt for k in ("hash", "md5", "sha")):
            if not RE_HASH.match(ans_s):
                n = len(ans_s)
                want = {32: "MD5", 40: "SHA1", 64: "SHA256"}.get(n, "MD5/SHA1/SHA256")
                issues.append(f"哈希格式非法（长度 {n}，应为 {want} 的十六进制）: '{ans_s[:60]}'")
            elif ans_s != ans_s.lower():
                issues.append("哈希应为小写")
        if any(k in fmt for k in ("time", "date")) and not RE_TIME.match(ans_s):
            issues.append(f"时间格式应为 YYYY-MM-DD HH:MM:SS，实际: '{ans_s[:60]}'")
        if "ip" in fmt and not RE_IP.match(ans_s):
            issues.append(f"IP 格式非法: '{ans_s[:60]}'")
        if any(k in fmt for k in ("email", "邮箱")) and not RE_EMAIL.match(ans_s):
            issues.append(f"邮箱格式非法: '{ans_s[:60]}'")
        if any(k in fmt for k in ("domain", "域名")) and not RE_DOMAIN.match(ans_s):
            issues.append(f"域名格式非法（不要带 http:// 或路径）: '{ans_s[:60]}'")
        if ans_s.endswith(("。", ".", "，", ",")):
            issues.append(f"答案末尾有多余标点: '{ans_s[-10:]}'")
        if re.match(r"^https?://", ans_s) and "domain" not in fmt and "url" not in fmt:
            issues.append("域名类答案不应带 http:// 前缀")

    return issues


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("submit")
    ap.add_argument("--questions", help="题目元数据 JSON（可选，提供 format/max_options 校验）")
    ap.add_argument("--json", action="store_true", help="输出 JSON 报告")
    args = ap.parse_args()

    qmeta = {}
    if args.questions and Path(args.questions).exists():
        qdata = json.loads(Path(args.questions).read_text("utf-8"))
        qmeta = qdata if isinstance(qdata, dict) else {
            str(q.get("qid", i)): q for i, q in enumerate(qdata)}

    recs, parse_errs = [], []
    for i, line in enumerate(Path(args.submit).read_text("utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            recs.append(json.loads(line))
        except json.JSONDecodeError as e:
            parse_errs.append(f"[行{i}] JSON 解析失败: {e}")

    total, bad, empty = len(recs), 0, 0
    report = []
    for r in recs:
        qid = str(r.get("qid", "?"))
        issues = validate_one(r, qmeta.get(qid))
        if not str(r.get("answer") or "").strip():
            empty += 1
        if issues:
            bad += 1
            report.append({"qid": qid, "answer": r.get("answer"), "issues": issues})

    if args.json:
        print(json.dumps({"total": total, "invalid": bad, "empty": empty,
                          "parse_errors": parse_errs, "issues": report},
                         ensure_ascii=False, indent=2))
    else:
        for e in parse_errs:
            print(e, file=sys.stderr)
        print(f"题数 {total} | 格式问题 {bad} | 空答案 {empty}")
        for item in report:
            print(f"  {item['qid']}: {'; '.join(item['issues'])}")
        if not report:
            print("全部通过 ✓")

    return 1 if (bad or parse_errs) else 0


if __name__ == "__main__":
    sys.exit(main())
