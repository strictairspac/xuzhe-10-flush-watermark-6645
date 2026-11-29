"""还原引擎规则测试：python3 -I test_reconstructor.py（全部断言通过退出 0）。"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rubbing_restore.models import ChangeLog, InputBundle, LedgerEntry, Snapshot, digest, load_bundle
from rubbing_restore.reconstructor import (
    CHECKSUM_MISMATCH,
    GAP,
    NO_ANCHOR,
    restore,
)


def snap(source, sid, page, version, content, ok=True):
    return Snapshot(source=source, source_id=sid, page=page, version=version,
                    content=content, checksum=digest(content),
                    declared_checksum_ok=ok)


def log(log_id, page, v_from, v_to, before, after, ok=True):
    return ChangeLog(log_id=log_id, page=page, from_version=v_from, to_version=v_to,
                     before_content=before, after_content=after,
                     before_checksum=digest(before), after_checksum=digest(after),
                     declared_ok=ok)


def ledger(page, version, content):
    return LedgerEntry(page=page, version=version, checksum=digest(content))


def result_for(report, page):
    return next(p for p in report.pages if p.page == page)


def test_forward_chain_from_backup():
    contents = {v: f"F-{v}" for v in range(1, 4)}
    bundle = InputBundle(
        ledger=[ledger("F", 3, contents[3])],
        snapshots=[snap("backup", "B1", "F", 1, contents[1])],
        logs=[log("L1", "F", 1, 2, contents[1], contents[2]),
              log("L2", "F", 2, 3, contents[2], contents[3])],
    )
    page = result_for(restore(bundle), "F")
    assert page.ok and page.restored[-1].content == contents[3]
    assert [s.version for s in page.restored] == [1, 2, 3]


def test_rollback_from_higher_backup():
    contents = {v: f"R-{v}" for v in range(1, 5)}
    bundle = InputBundle(
        ledger=[ledger("R", 1, contents[1])],
        snapshots=[snap("backup", "B1", "R", 4, contents[4])],
        logs=[log("L1", "R", 1, 2, contents[1], contents[2]),
              log("L2", "R", 2, 3, contents[2], contents[3]),
              log("L3", "R", 3, 4, contents[3], contents[4])],
    )
    page = result_for(restore(bundle), "R")
    assert page.ok and page.restored[0].version == 4 and page.restored[-1].version == 1
    assert "回退" in "".join(s.via for s in page.restored)
    assert page.restored[-1].content == contents[1]


def test_switch_backup_when_first_branch_conflicts():
    # v2 有甲乙两种内容；甲系备份断在 v2，乙系备份与日志能走到目标 v3
    a1, a2 = "A1", "A2-甲"
    b2, b3 = "A2-乙", "A3-乙"
    bundle = InputBundle(
        ledger=[ledger("C", 3, b3)],
        snapshots=[
            snap("backup", "BAD-BRANCH", "C", 2, a2),
            snap("archive", "GOOD-ARCHIVE", "C", 2, b2),
        ],
        logs=[log("L1", "C", 2, 3, b2, b3),
              log("L0", "C", 1, 2, a1, a2)],
    )
    page = result_for(restore(bundle), "C")
    assert page.ok, "应换用乙系归档还原"
    assert page.restored[0].content == b2
    assert any("互异内容断言" in w for w in page.warnings)


def test_missing_segment_fails():
    # 证据只到 v3，目标 v5，v3->v4 无相邻日志
    contents = {v: f"G-{v}" for v in range(1, 4)}
    bundle = InputBundle(
        ledger=[ledger("G", 5, "G-5-不可知")],
        snapshots=[snap("backup", "B1", "G", 2, contents[2])],
        logs=[log("L1", "G", 1, 2, contents[1], contents[2]),
              log("L2", "G", 2, 3, contents[2], contents[3])],
    )
    page = result_for(restore(bundle), "G")
    assert not page.ok and page.reason_code == GAP
    assert "v3->v4" in page.reason


def test_cross_version_log_is_not_stitched():
    v1, v4 = "X1", "X4"
    bundle = InputBundle(
        ledger=[ledger("X", 3, "X3-缺失")],
        snapshots=[snap("backup", "B1", "X", 1, v1)],
        logs=[log("L9", "X", 1, 4, v1, v4)],  # 跨 3 个版本，不能硬接
    )
    page = result_for(restore(bundle), "X")
    assert not page.ok and page.reason_code == GAP
    assert any("跨版本" in w for w in page.warnings)


def test_checksum_mismatch_at_target():
    bundle = InputBundle(
        ledger=[ledger("M", 2, "M2-底册记载的另一份")],
        snapshots=[snap("backup", "B1", "M", 1, "M1")],
        logs=[log("L1", "M", 1, 2, "M1", "M2-实际内容")],
    )
    page = result_for(restore(bundle), "M")
    assert not page.ok and page.reason_code == CHECKSUM_MISMATCH
    assert page.candidates and page.candidates[0]["matches_ledger"] is False


def test_no_anchor():
    bundle = InputBundle(ledger=[ledger("N", 1, "N1")])
    page = result_for(restore(bundle), "N")
    assert not page.ok and page.reason_code == NO_ANCHOR


def test_self_check_failure_is_quarantined():
    # 备份自校验失败作废；日志端点仍构成完整证据链
    contents = {v: f"Q-{v}" for v in range(1, 3)}
    bundle = InputBundle(
        ledger=[ledger("Q", 2, contents[2])],
        snapshots=[snap("backup", "B1", "Q", 1, "损坏内容", ok=False)],
        logs=[log("L1", "Q", 1, 2, contents[1], contents[2])],
        input_issues=["backup:B1: 页 Q 版本 1 自校验失败，该快照作废"],
    )
    report = restore(bundle)
    page = result_for(report, "Q")
    assert page.ok, "日志端点是独立证据，坏备份隔离后仍应可还原"
    assert any("自校验失败" in issue for issue in report.input_issues)


def test_corrupt_log_quarantined_keeps_good_chain():
    contents = {v: f"P-{v}" for v in range(1, 4)}
    bundle = InputBundle(
        ledger=[ledger("P", 3, contents[3])],
        snapshots=[snap("backup", "B1", "P", 1, contents[1])],
        logs=[
            log("L1", "P", 1, 2, contents[1], contents[2]),
            log("L2", "P", 2, 3, contents[2], contents[3]),
            log("LBAD", "P", 2, 3, contents[2], "被涂改", ok=False),
        ],
        input_issues=["日志 LBAD（页 P 2->3）前后内容自校验失败，该日志作废"],
    )
    report = restore(bundle)
    page = result_for(report, "P")
    assert page.ok and any("LBAD" in i for i in report.input_issues)


def test_unordered_archives_and_multiple_files():
    import json
    contents = {v: f"U-{v}" for v in range(1, 4)}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "ledger.json").write_text(json.dumps({
            "ledger": [{"page": "U", "version": 3, "checksum": f"sha256:{digest(contents[3])[1]}"}]
        }), encoding="utf-8")
        # 归档文件内部顺序倒置，且拆成两个文件
        (tmp / "ar2.json").write_text(json.dumps({"archives": [
            {"id": "AR2", "pages": [
                {"page": "U", "version": 2, "content": contents[2],
                 "checksum": f"sha256:{digest(contents[2])[1]}"}]}
        ]}), encoding="utf-8")
        (tmp / "ar1.json").write_text(json.dumps({"archives": [
            {"id": "AR1", "pages": [
                {"page": "U", "version": 1, "content": contents[1],
                 "checksum": f"sha256:{digest(contents[1])[1]}"}]}
        ]}), encoding="utf-8")
        (tmp / "logs.json").write_text(json.dumps({"change_logs": [
            {"log_id": "L1", "page": "U", "from_version": 1, "to_version": 2,
             "before_content": contents[1],
             "before_checksum": f"sha256:{digest(contents[1])[1]}",
             "after_content": contents[2],
             "after_checksum": f"sha256:{digest(contents[2])[1]}"},
            {"log_id": "L2", "page": "U", "from_version": 2, "to_version": 3,
             "before_content": contents[2],
             "before_checksum": f"sha256:{digest(contents[2])[1]}",
             "after_content": contents[3],
             "after_checksum": f"sha256:{digest(contents[3])[1]}"},
        ]}), encoding="utf-8")
        report = restore(load_bundle([tmp / "ar2.json", tmp / "ledger.json",
                                      tmp / "ar1.json", tmp / "logs.json"]))
        page = result_for(report, "U")
        assert page.ok and page.restored[-1].content == contents[3]


def test_complete_flag_requires_all_pages():
    bundle = InputBundle(
        ledger=[ledger("OK", 1, "OK1")],
        snapshots=[snap("backup", "B1", "OK", 1, "OK1")],
    )
    assert restore(bundle).complete
    bundle.ledger.append(ledger("BAD", 1, "BAD1"))  # 无材料
    assert not restore(bundle).complete


def main():
    tests = [obj for name, obj in sorted(globals().items())
             if name.startswith("test_") and callable(obj)]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"\n{len(tests)} 个测试全部通过")


if __name__ == "__main__":
    main()
