"""命令行入口：读取底册/备份/归档/日志 JSON，输出对账报告与还原目录。

用法：
    python -m rubbing_restore.cli \
        --input data/ledger.json data/backups_am.json data/backups_pm.json \
        data/archives.json data/change_logs.json \
        --report-out report.json --catalog-out catalog.json

全部页都与底册对上时退出码为 0，存在还原不了的页时退出码为 2，
输入本身无法解析时退出码为 3。
"""

from __future__ import annotations

import argparse
import json
import sys

from .models import digest, load_bundle
from .reconstructor import RestoreReport, restore


def _step_to_dict(step) -> dict:
    return {
        "version": step.version,
        "checksum": f"{step.checksum[0]}:{step.checksum[1]}",
        "content": step.content,
        "source": step.via,
    }


def report_to_dict(report: RestoreReport) -> dict:
    pages = []
    for page in report.pages:
        item = {
            "page": page.page,
            "ok": page.ok,
            "target_version": page.target_version,
            "ledger_checksum": (
                f"{page.ledger_checksum[0]}:{page.ledger_checksum[1]}"
                if page.ledger_checksum else None
            ),
        }
        if page.ok:
            item["restored_chain"] = [_step_to_dict(step) for step in page.restored]
            item["final_content"] = page.restored[-1].content
        else:
            item["reason_code"] = page.reason_code
            item["reason"] = page.reason
        if page.warnings:
            item["warnings"] = page.warnings
        if page.candidates:
            item["reachable_candidates"] = page.candidates
        pages.append(item)
    return {
        "complete": report.complete,
        "summary": {
            "total_pages": len(report.pages),
            "restored": sum(1 for p in report.pages if p.ok),
            "failed": sum(1 for p in report.pages if not p.ok),
        },
        "unlisted_pages_with_material": report.unlisted_pages,
        "input_issues": report.input_issues,
        "pages": pages,
    }


def catalog_to_dict(report: RestoreReport) -> dict:
    """完整目录：只在全部对上时非空输出成功条目。"""
    entries = []
    for page in report.pages:
        if not page.ok:
            continue
        final = page.restored[-1]
        entries.append({
            "page": page.page,
            "version": page.target_version,
            "content": final.content,
            "checksum": f"{final.checksum[0]}:{final.checksum[1]}",
            "provenance": final.via,
            "chain_length": len(page.restored),
        })
    return {
        "complete": report.complete,
        "catalog": entries if report.complete else [],
        "note": ("全部页与底册核对一致" if report.complete
                 else "存在还原不了的页，目录不予整体交付；成功页仅在报告中列示"),
    }


def print_human(report_dict: dict, stream) -> None:
    summary = report_dict["summary"]
    line = "=" * 68
    stream.writelines([
        line + "\n",
        "栖石碑林·拓片目录还原对账报告\n",
        line + "\n",
        f"对账页数 {summary['total_pages']}，"
        f"成功 {summary['restored']}，失败 {summary['failed']}，"
        f"整体交付：{'是' if report_dict['complete'] else '否'}\n",
        line + "\n",
    ])
    for page in report_dict["pages"]:
        head = f"[{ '成功' if page['ok'] else '失败' }] {page['page']} 目标 v{page['target_version']}"
        stream.write(head + "\n")
        if page["ok"]:
            for step in page["restored_chain"]:
                stream.write(
                    f"    v{step['version']} {step['checksum'][:19]}… "
                    f"内容={step['content']!r} 来源={step['source']}\n"
                )
        else:
            stream.write(f"    原因（{page['reason_code']}）：{page['reason']}\n")
        for warning in page.get("warnings", []):
            stream.write(f"    提示：{warning}\n")
    if report_dict["input_issues"]:
        stream.write("\n输入材料问题（已隔离，未参与还原）：\n")
        for issue in report_dict["input_issues"]:
            stream.write(f"  - {issue}\n")
    if report_dict["unlisted_pages_with_material"]:
        stream.write(
            "\n底册未登记但有材料的页："
            + "、".join(report_dict["unlisted_pages_with_material"]) + "\n"
        )
    stream.write(line + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="按交班底册还原拓片目录")
    parser.add_argument("--input", nargs="+", required=True, help="一个或多个输入 JSON 文件")
    parser.add_argument("--report-out", help="机读对账报告 JSON 输出路径")
    parser.add_argument("--catalog-out", help="完整目录 JSON 输出路径")
    parser.add_argument("--quiet", action="store_true", help="不打印人读报告")
    args = parser.parse_args(argv)

    bundle = load_bundle(args.input)
    parse_fatal = any("整文件跳过" in issue for issue in bundle.input_issues)
    report = restore(bundle)
    report_dict = report_to_dict(report)
    catalog_dict = catalog_to_dict(report)

    if not args.quiet:
        print_human(report_dict, sys.stdout)

    if args.report_out:
        with open(args.report_out, "w", encoding="utf-8") as handle:
            json.dump(report_dict, handle, ensure_ascii=False, indent=2)
    if args.catalog_out:
        with open(args.catalog_out, "w", encoding="utf-8") as handle:
            json.dump(catalog_dict, handle, ensure_ascii=False, indent=2)

    if parse_fatal:
        return 3
    return 0 if report.complete else 2


if __name__ == "__main__":
    raise SystemExit(main())
