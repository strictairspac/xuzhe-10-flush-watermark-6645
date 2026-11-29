"""逐页版本链还原引擎。

建模方式（把馆方材料统一成一张有向图）：

* 状态断言（锚点）：备份/归档快照，以及改页日志的改动前、改动后内容，
  都是「某页在版本 v 上的内容 = c」这一断言，自带校验值。
* 相邻版本边：只有 from/to 相邻（to = from + 1）的日志才能作为
  (v, c_before) -> (v+1, c_after) 的边；跨版本日志的两个端点仍可当锚点，
  但中间缺段，绝不允许凭空补一页硬接。
* 同号冲突：同一版本出现两种不同内容（校验值不同）时，边按内容匹配，
  冲突的两条血缘不会被拼在一起；冲突本身写入报告。
* 同页多份备份：每个锚点分别作为搜索起点，相当于换一份备份试。
* 前补/回撤：边可正可反遍历，支持从高版本备份往回撤销到目标版本。

最终逐页与底册核对目标版本的校验值，全部对上才输出完整目录。
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field

from .models import (
    ChangeLog,
    InputBundle,
    LedgerEntry,
    Snapshot,
    digest,
)


# 失败原因码
NO_LEDGER = "底册缺页"
NO_ANCHOR = "无可用锚点"
GAP = "日志缺段无法衔接"
CHECKSUM_MISMATCH = "目标版本内容与底册校验值不符"
LEDGER_CONFLICT = "底册同页条目互相冲突"
TARGET_NOT_REACHED = "目标版本不可达"


@dataclass
class PathStep:
    version: int
    content: str
    checksum: tuple[str, str]
    via: str  # 来源说明


@dataclass
class PageResult:
    page: str
    ok: bool
    target_version: int | None
    ledger_checksum: tuple[str, str] | None
    restored: list[PathStep] | None = None
    reason_code: str | None = None
    reason: str | None = None
    warnings: list[str] = field(default_factory=list)
    candidates: list[dict] = field(default_factory=list)  # 目标版本上可达的候选内容


@dataclass
class RestoreReport:
    pages: list[PageResult]
    input_issues: list[str]
    unlisted_pages: list[str]

    @property
    def complete(self) -> bool:
        return all(page.ok for page in self.pages) and bool(self.pages)


def _anchor_rank(snapshot: Snapshot) -> tuple:
    return (snapshot.version, snapshot.source, snapshot.source_id, snapshot.checksum[1])


def restore(bundle: InputBundle) -> RestoreReport:
    issues = list(bundle.input_issues)

    # 底册按页归集，检测同页冲突条目
    ledger_by_page: dict[str, list[LedgerEntry]] = defaultdict(list)
    for entry in bundle.ledger:
        ledger_by_page[entry.page].append(entry)

    ledger_conflicts: dict[str, str] = {}
    ledger: dict[str, LedgerEntry] = {}
    for page, entries in ledger_by_page.items():
        signatures = {(e.version, e.checksum) for e in entries}
        if len(signatures) > 1:
            detail = "；".join(f"v{e.version}/{e.checksum[0]}:{e.checksum[1][:12]}…" for e in entries)
            ledger_conflicts[page] = f"底册存在 {len(signatures)} 种互异条目（{detail}）"
        else:
            ledger[page] = entries[0]

    # 材料按页归集
    snaps_by_page: dict[str, list[Snapshot]] = defaultdict(list)
    for snap in bundle.snapshots:
        if snap.declared_checksum_ok:
            snaps_by_page[snap.page].append(snap)

    logs_by_page: dict[str, list[ChangeLog]] = defaultdict(list)
    for log in bundle.logs:
        if log.declared_ok:
            logs_by_page[log.page].append(log)

    material_pages = set(snaps_by_page) | set(logs_by_page)
    unlisted = sorted(material_pages - set(ledger_by_page))
    if unlisted:
        issues.append("以下页有备份/日志材料但底册未登记，未纳入目录：" + "、".join(unlisted))

    results: list[PageResult] = []
    for page in sorted(ledger_by_page):
        if page in ledger_conflicts:
            results.append(PageResult(
                page=page, ok=False, target_version=None, ledger_checksum=None,
                reason_code=LEDGER_CONFLICT, reason=ledger_conflicts[page],
            ))
            continue
        entry = ledger[page]
        results.append(_restore_page(
            page=page,
            entry=entry,
            snapshots=sorted(snaps_by_page.get(page, []), key=_anchor_rank),
            logs=sorted(logs_by_page.get(page, []), key=lambda x: (x.from_version, x.log_id)),
        ))

    return RestoreReport(pages=results, input_issues=issues, unlisted_pages=unlisted)


def _restore_page(page: str, entry: LedgerEntry,
                  snapshots: list[Snapshot], logs: list[ChangeLog]) -> PageResult:
    target = entry.version
    warnings: list[str] = []

    # ------------------------------------------------------------------ #
    # 1. 收集状态断言：(版本, 校验值) -> 内容与出处
    # ------------------------------------------------------------------ #
    content_at: dict[tuple[int, tuple[str, str]], str] = {}
    provenance: dict[tuple[int, tuple[str, str]], list[str]] = defaultdict(list)
    versions_of: dict[int, set[tuple[str, str]]] = defaultdict(set)

    def assert_state(version: int, content: str, checksum: tuple[str, str], via: str) -> None:
        key = (version, checksum)
        content_at.setdefault(key, content)
        provenance[key].append(via)
        versions_of[version].add(checksum)

    for snap in snapshots:
        assert_state(snap.version, snap.content, snap.checksum,
                     f"{snap.source}:{snap.source_id}")

    adjacent_edges: list[ChangeLog] = []
    for log in logs:
        assert_state(log.from_version, log.before_content, log.before_checksum,
                     f"log:{log.log_id}#before")
        assert_state(log.to_version, log.after_content, log.after_checksum,
                     f"log:{log.log_id}#after")
        if log.adjacent:
            adjacent_edges.append(log)
        else:
            warnings.append(
                f"日志 {log.log_id} 跨版本（v{log.from_version}->v{log.to_version}），"
                "两端内容可作锚点，但中间版本缺段，不硬接"
            )

    # 同号内容冲突
    conflicted_versions = {v: cs for v, cs in versions_of.items() if len(cs) > 1}
    for version, checksums in sorted(conflicted_versions.items()):
        detail = "；".join(f"{algo}:{hexdigest[:12]}… 出处[{'、'.join(provenance[(version, (algo, hexdigest))])}]"
                           for algo, hexdigest in sorted(checksums))
        warnings.append(f"版本 v{version} 存在 {len(checksums)} 种互异内容断言：{detail}")

    anchor_keys = [
        (snap.version, snap.checksum)
        for snap in snapshots
    ]
    # 日志端点也是锚点，但备份/归档锚点优先作为起点
    endpoint_keys = [
        key for key in content_at
        if key not in set(anchor_keys)
    ]
    start_keys = sorted(set(anchor_keys), key=lambda k: (k[0], k[1][1])) + \
        sorted(endpoint_keys, key=lambda k: (k[0], k[1][1]))

    if not start_keys:
        return PageResult(
            page=page, ok=False, target_version=target,
            ledger_checksum=entry.checksum,
            reason_code=NO_ANCHOR,
            reason="该页没有任何通过自校验的备份、归档或日志端点，无从还原",
            warnings=warnings,
        )

    # ------------------------------------------------------------------ #
    # 2. 建相邻版本边（按内容校验值匹配，冲突血缘天然不会误接）
    # ------------------------------------------------------------------ #
    forward: dict[tuple[int, tuple[str, str]], list[tuple[int, tuple[str, str]], str]] = defaultdict(list)
    backward: dict[tuple[int, tuple[str, str]], list[tuple[int, tuple[str, str]], str]] = defaultdict(list)
    for log in adjacent_edges:
        src = (log.from_version, log.before_checksum)
        dst = (log.to_version, log.after_checksum)
        forward[src].append((dst[0], dst[1], log.log_id))
        backward[dst].append((src[0], src[1], log.log_id))

    # ------------------------------------------------------------------ #
    # 3. 从每个锚点出发做 BFS，找通往目标版本的最短证据链
    # ------------------------------------------------------------------ #
    best_path: list[PathStep] | None = None
    reachable_targets: dict[tuple[str, str], list[PathStep]] = {}

    for start in start_keys:
        parents: dict[tuple, tuple | None] = {start: None}
        via_label: dict[tuple, str] = {
            start: "、".join(provenance[start]),
        }
        queue = deque([start])
        while queue:
            node = queue.popleft()
            version, checksum = node
            if version == target and checksum not in reachable_targets:
                chain: list[PathStep] = []
                cur = node
                while cur is not None:
                    chain.append(PathStep(
                        version=cur[0],
                        content=content_at[cur],
                        checksum=cur[1],
                        via=via_label[cur],
                    ))
                    cur = parents[cur]
                chain.reverse()
                reachable_targets[checksum] = chain
            neighbors = forward.get(node, []) + backward.get(node, [])
            for n_version, n_checksum, log_id in neighbors:
                nxt = (n_version, n_checksum)
                if nxt in parents or nxt not in content_at:
                    continue
                parents[nxt] = node
                if n_version > version:
                    via_label[nxt] = f"log:{log_id} 正推"
                else:
                    via_label[nxt] = f"log:{log_id} 回退"
                queue.append(nxt)

        if entry.checksum in reachable_targets:
            candidate = reachable_targets[entry.checksum]
            if best_path is None or len(candidate) < len(best_path):
                best_path = candidate

    candidates_summary = [
        {
            "checksum": f"{algo}:{hexdigest}",
            "matches_ledger": (algo, hexdigest) == entry.checksum,
            "path_length": len(chain),
        }
        for (algo, hexdigest), chain in sorted(reachable_targets.items())
    ]

    if best_path is not None:
        # 末态再算一遍校验值，防止任何环节的内容被替换
        final = best_path[-1]
        recomputed = digest(final.content, entry.checksum[0])
        if recomputed != entry.checksum or final.checksum != entry.checksum:
            return PageResult(
                page=page, ok=False, target_version=target,
                ledger_checksum=entry.checksum,
                reason_code=CHECKSUM_MISMATCH,
                reason=(f"还原链末态 v{final.version} 实算 {recomputed[0]}:{recomputed[1]}，"
                        f"底册要求 {entry.checksum[0]}:{entry.checksum[1]}"),
                warnings=warnings, candidates=candidates_summary,
            )
        return PageResult(
            page=page, ok=True, target_version=target,
            ledger_checksum=entry.checksum,
            restored=best_path, warnings=warnings,
            candidates=candidates_summary,
        )

    # ------------------------------------------------------------------ #
    # 4. 失败归因：区分缺段与校验值不符
    # ------------------------------------------------------------------ #
    if reachable_targets:
        detail = "；".join(
            f"{c['checksum']}（链长 {c['path_length']}，"
            + ("与底册不符" if not c["matches_ledger"] else "意外匹配") + "）"
            for c in candidates_summary
        )
        return PageResult(
            page=page, ok=False, target_version=target,
            ledger_checksum=entry.checksum,
            reason_code=CHECKSUM_MISMATCH,
            reason=(f"目标版本 v{target} 可达，但没有任何候选内容符合底册校验值 "
                    f"{entry.checksum[0]}:{entry.checksum[1]}；可达候选：{detail}"),
            warnings=warnings, candidates=candidates_summary,
        )

    # 目标版本完全不可达：找出断点，给出可解释的缺段位置
    gap_detail = _describe_gap(target, start_keys, adjacent_edges)
    return PageResult(
        page=page, ok=False, target_version=target,
        ledger_checksum=entry.checksum,
        reason_code=GAP if gap_detail else TARGET_NOT_REACHED,
        reason=gap_detail or f"现有锚点与日志均无法到达目标版本 v{target}",
        warnings=warnings, candidates=candidates_summary,
    )


def _describe_gap(target: int, start_keys: list[tuple],
                  edges: list[ChangeLog]) -> str:
    """根据相邻日志覆盖的版本区间，指出从锚点到目标之间的断点。"""
    anchor_versions = sorted({v for v, _ in start_keys})
    covered: set[int] = set()
    for log in edges:
        covered.add(log.from_version)
        covered.add(log.to_version)
    # 相邻边连通的版本段
    adjacency: dict[int, set[int]] = defaultdict(set)
    for log in edges:
        adjacency[log.from_version].add(log.to_version)
        adjacency[log.to_version].add(log.from_version)

    # 从每个锚点版本出发，看连通段能否覆盖 target
    reachable_versions: set[int] = set()
    for start_v in anchor_versions:
        seen = {start_v}
        queue = deque([start_v])
        while queue:
            cur = queue.popleft()
            for nxt in adjacency.get(cur, ()):  # 仅版本维度，内容匹配失败由上层负责
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(nxt)
        reachable_versions |= seen

    if target in reachable_versions:
        return ("目标版本在版本号层面相邻可连，但所有相邻日志的改动前内容都与可用锚点"
                "对不上（同号内容冲突导致血缘断裂），不能硬接")

    # 找最接近 target 的可达版本，指出断点
    if not reachable_versions:
        return (f"无相邻改页日志可衔接；锚点版本 {anchor_versions}，"
                f"目标 v{target}，整段缺失")
    upper = sorted(v for v in reachable_versions if v < target)
    lower = sorted((v for v in reachable_versions if v > target), reverse=True)
    if upper:
        nearest = upper[-1]
        return (f"日志缺段：证据链最远只到 v{nearest}，缺少 "
                f"v{nearest}->v{nearest + 1} 的相邻改页日志，无法补写到目标 v{target}")
    nearest = lower[0]
    return (f"日志缺段：最低可回退到 v{nearest}，缺少 "
            f"v{nearest - 1}->v{nearest} 的相邻改页日志，无法撤销到目标 v{target}")
