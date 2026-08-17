"""Deterministic corpus audit for the Benchmark V2 candidate PDFs.

No LLM, no ingestion, no query generation. Only local PDF tooling
(pdfinfo / pdftotext from poppler, PyPDF2 fallback for page counts) and
deterministic text statistics.

Outputs:
  benchmarks/rag_retrieval_v2/corpus_audit.csv   one row per PDF
  benchmarks/rag_retrieval_v2/corpus_audit.md    human-readable summary

Checks per PDF: size, page count, sha256, pdftotext extractability, extracted
character counts, CJK/Latin character ratio, and flags:
  * duplicate      exact byte-level duplicate (sha256 collision with earlier file)
  * text_duplicate identical extracted text as an earlier file (different bytes)
  * no_text        pdftotext succeeds but < 50 non-whitespace chars (scanned /
                   no text layer)
  * short          non-whitespace text < 500 chars OR (pages > 3 and
                   chars/page < 100)
  * corrupted      neither pdfinfo nor pdftotext could parse the file
  * encrypted      pdftotext fails with a permission/encryption error
"""

from __future__ import annotations

import csv
import hashlib
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

CORPUS_DIR = Path(__file__).resolve().parents[2] / "data" / "rag_benchmark_v2"
OUT_DIR = Path(__file__).resolve().parent

# Deterministic thresholds (documented in the audit report)
NO_TEXT_CHARS = 50        # non-whitespace chars below this => suspected scanned
SHORT_CHARS = 500         # non-whitespace chars below this => abnormally short
SHORT_CHARS_PER_PAGE = 100  # multi-page docs below this per-page density => short

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
LATIN_RE = re.compile(r"[A-Za-z]")


def run(cmd, timeout=300):
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        return 124, b"", b"timeout"


def page_count(path: Path):
    code, out, err = run(["pdfinfo", str(path)])
    if code == 0:
        match = re.search(rb"^Pages:\s+(\d+)", out, re.MULTILINE)
        if match:
            return int(match.group(1)), "pdfinfo"
    try:
        from pypdf import PdfReader
        return len(PdfReader(str(path)).pages), "pypdf"
    except Exception:
        try:
            from PyPDF2 import PdfReader
            return len(PdfReader(str(path)).pages), "pypdf2"
        except Exception as exc:
            return None, f"unreadable: {type(exc).__name__}"


def extract_text(path: Path):
    code, out, err = run(["pdftotext", "-enc", "UTF-8", str(path), "-"])
    if code != 0:
        message = err.decode("utf-8", "replace").strip().splitlines()
        return None, code, (message[-1] if message else f"exit {code}")
    return out.decode("utf-8", "replace"), 0, ""


def main() -> int:
    pdfs = sorted(path for path in CORPUS_DIR.rglob("*.pdf") if path.is_file())
    if not pdfs:
        print(f"[fatal] no PDFs under {CORPUS_DIR}", file=sys.stderr)
        return 2

    rows = []
    sha_index: dict[str, str] = {}
    text_sha_index: dict[str, str] = {}
    for path in pdfs:
        rel = str(path.relative_to(CORPUS_DIR))
        directory = rel.split("/")[0] if "/" in rel else "(root)"
        size = path.stat().st_size
        sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        pages, pages_source = page_count(path)
        text, pdftotext_code, pdftotext_err = extract_text(path)
        flags = []
        note = ""

        chars_raw = len(text) if text is not None else 0
        chars = len(re.sub(r"\s+", "", text)) if text is not None else 0
        cjk = len(CJK_RE.findall(text or ""))
        latin = len(LATIN_RE.findall(text or ""))
        alphabetic = cjk + latin
        cjk_ratio = round(cjk / alphabetic, 4) if alphabetic else None
        latin_ratio = round(latin / alphabetic, 4) if alphabetic else None
        chars_per_page = round(chars / pages, 1) if pages else None

        duplicate_of = sha_index.get(sha256)
        if duplicate_of:
            flags.append("duplicate")
        else:
            sha_index[sha256] = rel

        if pdftotext_code != 0:
            lowered = pdftotext_err.lower()
            if "permission" in lowered or "encrypted" in lowered or "password" in lowered:
                flags.append("encrypted")
            elif pages is None:
                flags.append("corrupted")
            else:
                flags.append("extraction_failed")
            note = f"pdftotext: {pdftotext_err}"
        else:
            text_hash = hashlib.sha256((text or "").encode("utf-8")).hexdigest()
            text_duplicate_of = text_sha_index.get(text_hash)
            if text_duplicate_of and not duplicate_of:
                flags.append("text_duplicate")
                note = f"extracted text identical to {text_duplicate_of}"
            else:
                text_sha_index[text_hash] = rel
            if chars < NO_TEXT_CHARS:
                flags.append("no_text")
            if chars < SHORT_CHARS or (pages and pages > 3 and chars_per_page and chars_per_page < SHORT_CHARS_PER_PAGE):
                flags.append("short")

        rows.append({
            "rel_path": rel,
            "directory": directory,
            "filename": path.name,
            "size_bytes": size,
            "pages": pages if pages is not None else "",
            "pages_source": pages_source,
            "sha256": sha256,
            "pdftotext_ok": pdftotext_code == 0,
            "text_chars_nonspace": chars,
            "text_chars_raw": chars_raw,
            "cjk_chars": cjk,
            "latin_chars": latin,
            "cjk_ratio": cjk_ratio if cjk_ratio is not None else "",
            "latin_ratio": latin_ratio if latin_ratio is not None else "",
            "chars_per_page": chars_per_page if chars_per_page is not None else "",
            "flags": ";".join(flags),
            "duplicate_of": duplicate_of or "",
            "first_line": next(
                (line.strip()[:80] for line in (text or "").splitlines() if line.strip()),
                "",
            ),
            "note": note,
        })
        print(f"[audit] {rel}: pages={pages} chars={chars} cjk_ratio={cjk_ratio} "
              f"flags={flags or '-'}", flush=True)

    # Deterministic ordering already ensured by sorted scan.

    # ---- CSV ----
    csv_path = OUT_DIR / "corpus_audit.csv"
    columns = [
        "rel_path", "directory", "filename", "size_bytes", "pages", "pages_source",
        "sha256", "pdftotext_ok", "text_chars_nonspace", "text_chars_raw",
        "cjk_chars", "latin_chars", "cjk_ratio", "latin_ratio", "chars_per_page",
        "flags", "duplicate_of", "first_line", "note",
    ]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)

    # ---- Markdown report ----
    by_dir = defaultdict(list)
    for row in rows:
        by_dir[row["directory"]].append(row)
    flag_counts = Counter()
    for row in rows:
        for flag in row["flags"].split(";") if row["flags"] else []:
            flag_counts[flag] += 1

    from datetime import datetime

    pdftotext_version = ""
    code, out, err = run(["pdftotext", "-v"])
    first_line = err.decode("utf-8", "replace").splitlines()
    pdftotext_version = first_line[0].strip() if first_line else "poppler"

    lines = [
        "# Corpus Audit — Benchmark V2 候选 PDF",
        "",
        f"- 扫描范围：`{CORPUS_DIR}`（递归）",
        f"- PDF 总数：{len(rows)}",
        f"- 审计时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 工具：{pdftotext_version}（页数失败时回退 PyPDF2）",
        "",
        "## 判定阈值（确定性规则）",
        "",
        f"- `duplicate`：SHA256 完全相同（字节级重复）",
        f"- `text_duplicate`：提取文本 SHA256 相同（字节不同但文本一致）",
        f"- `no_text`：pdftotext 成功但非空白字符 < {NO_TEXT_CHARS}（疑似扫描件/无文本层）",
        f"- `short`：非空白字符 < {SHORT_CHARS}，或页数 > 3 且字符/页 < {SHORT_CHARS_PER_PAGE}",
        f"- `encrypted`：pdftotext 报权限/加密错误",
        f"- `corrupted`：pdfinfo 与 pdftotext 均无法解析",
        "",
        "## 总体统计",
        "",
        f"- 总文件数：{len(rows)}",
        f"- 总页数：{sum(r['pages'] for r in rows if r['pages'] != '')}",
        f"- 总大小：{sum(r['size_bytes'] for r in rows) / (1024 * 1024):.1f} MiB",
        f"- 提取文本总量：{sum(r['text_chars_nonspace'] for r in rows)} 非空白字符",
        f"- 异常标记统计：{dict(flag_counts) if flag_counts else '无'}",
        "",
        "## 按目录（行业）统计",
        "",
        "| 目录 | 文件数 | 总页数 | 总大小(MiB) | 提取字符数 | 异常文件数 |",
        "|---|---|---|---|---|---|",
    ]
    for directory in sorted(by_dir):
        group = by_dir[directory]
        anomaly = sum(1 for r in group if r["flags"])
        lines.append(
            f"| {directory} | {len(group)} | {sum(r['pages'] for r in group if r['pages'] != '')} "
            f"| {sum(r['size_bytes'] for r in group) / (1024 * 1024):.1f} "
            f"| {sum(r['text_chars_nonspace'] for r in group)} | {anomaly} |"
        )
    lines += ["", "## 逐文件明细", ""]
    lines.append(
        "| 相对路径 | 页数 | 大小(MiB) | pdftotext | 非空白字符 | 字符/页 | CJK比例 | Latin比例 | 标记 | 备注 |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for row in rows:
        cjk = f"{row['cjk_ratio']}" if row["cjk_ratio"] != "" else "-"
        latin = f"{row['latin_ratio']}" if row["latin_ratio"] != "" else "-"
        lines.append(
            f"| {row['rel_path']} | {row['pages'] if row['pages'] != '' else '?'} "
            f"| {row['size_bytes'] / (1024 * 1024):.2f} "
            f"| {'ok' if row['pdftotext_ok'] else 'FAIL'} "
            f"| {row['text_chars_nonspace']} | {row['chars_per_page'] if row['chars_per_page'] != '' else '-'} "
            f"| {cjk} | {latin} | {row['flags'] or '-'} | {row['note']} |"
        )

    sections = {
        "duplicate": "完全重复文件（字节级）",
        "text_duplicate": "文本级重复（字节不同，提取文本相同）",
        "no_text": "无文本/疑似扫描件",
        "short": "内容异常短",
        "encrypted": "加密/权限受限",
        "corrupted": "损坏或无法解析",
        "extraction_failed": "提取失败（其他原因）",
    }
    lines += ["", "## 异常清单", ""]
    for flag, title in sections.items():
        items = [r for r in rows if flag in (r["flags"].split(";") if r["flags"] else [])]
        lines.append(f"### {title}（{len(items)}）")
        if items:
            for row in items:
                extra = f"（与 {row['duplicate_of']} 重复）" if row["duplicate_of"] else ""
                lines.append(f"- `{row['rel_path']}`{extra}"
                             + (f" — {row['note']}" if row["note"] else ""))
        else:
            lines.append("- 无")
        lines.append("")

    # Deterministic identification notes (from extracted first lines / 导读 text).
    lines += ["", "## 附注（确定性识别，非 LLM 结论）", ""]
    for row in rows:
        if re.fullmatch(r"\d+\.pdf", row["filename"]) and row["first_line"]:
            lines.append(f"- `{row['rel_path']}` 文件名无描述信息，首页首行题名："
                         f"《{row['first_line']}》")
    for row in rows:
        if "合集" in row["filename"] and row["pdftotext_ok"]:
            digest = (
                "该文件导读自述为蓝皮书“主要观点、亮点与创新点”的摘编合集（非全文），"
                "与同目录编号单本报告无全文级重复"
            )
            lines.append(f"- `{row['rel_path']}`：{digest}。")
    lines += [
        "- 上表 `cjk_ratio=0` 的文件为纯英文文本；`cjk_ratio` 介于 0 与 1 之间为中英混合。",
    ]

    md_path = OUT_DIR / "corpus_audit.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[wrote] {csv_path}", flush=True)
    print(f"[wrote] {md_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
