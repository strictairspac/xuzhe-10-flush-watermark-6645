"""拓片目录还原：数据模型与输入装载、校验。

输入分为四类记录（对应馆方的交班材料）：

ledger     交班底册：每页的目标版本与内容校验值
backup     分时备份：某页在某版本上的整页内容（每份备份可含多页）
change_log 改页日志：相邻版本之间的一次改动，记录改动前后内容
archive    归档记录：与备份同构，但到达顺序可能乱序

所有校验值按 (算法, 十六进制摘要) 比较；记录自带校验值时先做自校验，
自校验不过的记录作废并计入输入问题，绝不参与还原。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_ALGO = "sha256"
_ALGORITHMS = {"sha256", "sha1", "md5"}


# --------------------------------------------------------------------------- #
# 原始记录
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class LedgerEntry:
    page: str
    version: int
    checksum: tuple[str, str]
    note: str = ""


@dataclass(frozen=True)
class Snapshot:
    """某页在某版本上的整页内容快照（备份或归档）。"""

    source: str  # "backup" 或 "archive"
    source_id: str
    page: str
    version: int
    content: str
    checksum: tuple[str, str]
    declared_checksum_ok: bool = True


@dataclass(frozen=True)
class ChangeLog:
    log_id: str
    page: str
    from_version: int
    to_version: int
    before_content: str
    after_content: str
    before_checksum: tuple[str, str]
    after_checksum: tuple[str, str]
    declared_ok: bool = True

    @property
    def adjacent(self) -> bool:
        return self.to_version - self.from_version == 1


@dataclass
class InputBundle:
    ledger: list[LedgerEntry] = field(default_factory=list)
    snapshots: list[Snapshot] = field(default_factory=list)
    logs: list[ChangeLog] = field(default_factory=list)
    input_issues: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# 校验值工具
# --------------------------------------------------------------------------- #
def digest(content: str, algo: str = DEFAULT_ALGO) -> tuple[str, str]:
    if algo not in _ALGORITHMS:
        raise ValueError(f"不支持的校验算法: {algo}")
    hexdigest = hashlib.new(algo, content.encode("utf-8")).hexdigest()
    return algo, hexdigest


def _parse_checksum(value: Any, default_algo: str) -> tuple[str, str] | None:
    """接受 'algo:hex'、纯 hex（用默认算法）或 base64 形式。"""
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if ":" in text:
        algo, _, hexpart = text.partition(":")
        algo = algo.strip().lower()
        hexpart = hexpart.strip()
    else:
        algo, hexpart = default_algo, text
    if algo not in _ALGORITHMS:
        return None
    try:
        int(hexpart, 16)
    except ValueError:
        # 也许是 base64
        try:
            raw = base64.b64decode(hexpart, validate=True)
            hexpart = raw.hex()
        except (binascii.Error, ValueError):
            return None
    return algo, hexpart.lower()


def _check_equal(actual: tuple[str, str], declared: tuple[str, str] | None) -> bool:
    if declared is None:
        return True
    if declared[0] != actual[0]:
        return False
    return declared[1].lower() == actual[1].lower()


# --------------------------------------------------------------------------- #
# 装载
# --------------------------------------------------------------------------- #
def _as_list(raw: Any, key: str, issues: list[str], path: str) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        issues.append(f"{path}: 字段 {key} 应为数组")
        return []
    items = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            issues.append(f"{path}: {key}[{index}] 不是对象，已跳过")
            continue
        items.append(item)
    return items


def _require_str(item: dict, key: str, issues: list[str], where: str) -> str | None:
    value = item.get(key)
    if not isinstance(value, str) or not value:
        issues.append(f"{where}: 缺少或非法的字符串字段 {key}，该记录已跳过")
        return None
    return value


def _require_int(item: dict, key: str, issues: list[str], where: str) -> int | None:
    value = item.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        issues.append(f"{where}: 缺少或非法的整数字段 {key}，该记录已跳过")
        return None
    return value


def _algo_of(item: dict) -> str:
    algo = item.get("checksum_algo", DEFAULT_ALGO)
    return algo if isinstance(algo, str) and algo in _ALGORITHMS else DEFAULT_ALGO


def load_bundle(paths: list[str | Path]) -> InputBundle:
    """从一个或多个 JSON 文件装载记录，文件间可分片提供同类记录。"""
    bundle = InputBundle()
    seen_log_ids: set[str] = set()
    seen_snapshot_ids: set[tuple[str, str]] = set()

    for path in paths:
        path = Path(path)
        try:
            raw = __import__("json").loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            bundle.input_issues.append(f"{path}: 无法读取或解析 JSON（{exc}），整文件跳过")
            continue
        if not isinstance(raw, dict):
            bundle.input_issues.append(f"{path}: 顶层应为对象，整文件跳过")
            continue

        default_algo = raw.get("checksum_algo", DEFAULT_ALGO)
        if default_algo not in _ALGORITHMS:
            default_algo = DEFAULT_ALGO

        # 底册 ----------------------------------------------------------------
        for item in _as_list(raw.get("ledger"), "ledger", bundle.input_issues, str(path)):
            where = f"{path}#ledger"
            page = _require_str(item, "page", bundle.input_issues, where)
            version = _require_int(item, "version", bundle.input_issues, where)
            if page is None or version is None:
                continue
            checksum = _parse_checksum(item.get("checksum"), default_algo)
            if checksum is None:
                bundle.input_issues.append(f"{where}: 页 {page} 底册校验值无法解析，该条跳过")
                continue
            bundle.ledger.append(
                LedgerEntry(page=page, version=version, checksum=checksum,
                            note=str(item.get("note", "")))
            )

        # 备份与归档（同构，允许一个文件里混放多份备份） ----------------------
        for kind in ("backups", "archives"):
            source = "backup" if kind == "backups" else "archive"
            for container in _as_list(raw.get(kind), kind, bundle.input_issues, str(path)):
                source_id = container.get("id") or container.get("backup_id") or container.get("archive_id")
                source_id = source_id if isinstance(source_id, str) and source_id else f"{kind}-未编号"
                entries = container.get("pages")
                if not isinstance(entries, list):
                    # 也允许单条扁平记录
                    entries = [container] if {"page", "version", "content"} <= set(container) else []
                for item in entries:
                    if not isinstance(item, dict):
                        continue
                    where = f"{path}#{source}:{source_id}"
                    page = _require_str(item, "page", bundle.input_issues, where)
                    version = _require_int(item, "version", bundle.input_issues, where)
                    content = item.get("content")
                    if page is None or version is None:
                        continue
                    if not isinstance(content, str):
                        bundle.input_issues.append(f"{where}: 页 {page} 缺少 content，该快照跳过")
                        continue
                    algo = _algo_of(item)
                    actual = digest(content, algo)
                    declared = _parse_checksum(item.get("checksum"), algo)
                    ok = _check_equal(actual, declared)
                    if not ok:
                        bundle.input_issues.append(
                            f"{where}: 页 {page} 版本 {version} 自校验失败"
                            f"（记录 {declared[1] if declared else '?'}，实算 {actual[1]}），该快照作废"
                        )
                    dedup_key = (source_id, f"{page}@{version}")
                    if dedup_key in seen_snapshot_ids:
                        bundle.input_issues.append(f"{where}: {page}@{version} 重复登记，后到者跳过")
                        continue
                    seen_snapshot_ids.add(dedup_key)
                    bundle.snapshots.append(
                        Snapshot(source=source, source_id=source_id, page=page,
                                 version=version, content=content, checksum=actual,
                                 declared_checksum_ok=ok)
                    )

        # 改页日志 ------------------------------------------------------------
        for item in _as_list(raw.get("change_logs"), "change_logs", bundle.input_issues, str(path)):
            where = f"{path}#change_logs"
            log_id = _require_str(item, "log_id", bundle.input_issues, where)
            page = _require_str(item, "page", bundle.input_issues, where)
            from_v = _require_int(item, "from_version", bundle.input_issues, where)
            to_v = _require_int(item, "to_version", bundle.input_issues, where)
            if None in (log_id, page, from_v, to_v):
                continue
            if log_id in seen_log_ids:
                bundle.input_issues.append(f"{where}: 日志号 {log_id} 重复，后到者跳过")
                continue
            if to_v <= from_v or from_v < 1:
                bundle.input_issues.append(
                    f"{where}: 日志 {log_id} 版本区间非法（{from_v}->{to_v}），该日志作废"
                )
                continue
            before, after = item.get("before_content"), item.get("after_content")
            if not isinstance(before, str) or not isinstance(after, str):
                bundle.input_issues.append(f"{where}: 日志 {log_id} 缺少前后内容，该日志作废")
                continue
            algo = _algo_of(item)
            actual_before, actual_after = digest(before, algo), digest(after, algo)
            declared_before = _parse_checksum(item.get("before_checksum"), algo)
            declared_after = _parse_checksum(item.get("after_checksum"), algo)
            ok = _check_equal(actual_before, declared_before) and _check_equal(actual_after, declared_after)
            if not ok:
                bundle.input_issues.append(
                    f"{where}: 日志 {log_id}（页 {page} {from_v}->{to_v}）前后内容自校验失败，该日志作废"
                )
            seen_log_ids.add(log_id)
            bundle.logs.append(
                ChangeLog(log_id=log_id, page=page, from_version=from_v, to_version=to_v,
                          before_content=before, after_content=after,
                          before_checksum=actual_before, after_checksum=actual_after,
                          declared_ok=ok)
            )

    return bundle
