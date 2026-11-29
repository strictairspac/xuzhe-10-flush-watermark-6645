"""生成一份覆盖各类故障情形的交班材料样例（校验值实算）。

运行：python generate_demo.py
产出：
  ledger.json        交班底册
  backups_am.json    上午分时备份
  backups_pm.json    下午分时备份（乱序到达）
  archives.json      归档记录（乱序）
  change_logs.json   改页日志（含缺段、冲突、跨版本、自校验失败）
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from rubbing_restore.models import digest  # noqa: E402

OUT = Path(__file__).resolve().parent


def cs(text: str, algo: str = "sha256") -> str:
    algo_name, hexdigest = digest(text, algo)
    return f"{algo_name}:{hexdigest}"


def main() -> None:
    # ---- P1：正向连续补写即可还原（备份在 v2，日志推到 v4） --------------
    p1 = {v: f"P1-拓片《开成石经》第{v}稿" for v in range(1, 5)}

    # ---- P2：备份版本高于目标，靠日志往回撤销 ----------------------------
    p2 = {v: f"P2-拓片《大秦景教碑》修{v}" for v in range(1, 6)}

    # ---- P3：日志缺段（证据只覆盖到 v3，目标 v5 的 v3->v4 段无任何
    #      相邻日志或快照触及），还原不了 --------------------------------
    p3 = {v: f"P3-拓片《郎官石柱》v{v}" for v in range(1, 6)}

    # ---- P4：同号内容冲突（v2 两版内容并存），其中一条血缘能对上底册 ------
    p4_a = {1: "P4-甲系初稿", 2: "P4-甲系修订", 3: "P4-甲系定稿"}
    p4_b2 = "P4-乙系同名异文"  # 另一份归档在 v2 的冲突内容
    p4 = p4_a

    # ---- P5：目标版本内容与底册校验值不符（底册记错或页被掉包） ----------
    p5 = {v: f"P5-拓片《皇甫诞碑》誊录{v}" for v in range(1, 4)}
    p5_ledger_wrong = "P5-拓片《皇甫诞碑》誊录3-旧版"  # 底册写的是另一份内容的校验值

    # ---- P6：无任何材料的页 ----------------------------------------------
    # 只在底册出现

    # ---- P7：备份自校验失败（内容损坏），但日志端点完整，仍可还原 --------
    p7 = {v: f"P7-拓片《不空和尚碑》校{v}" for v in range(1, 4)}

    # ---- P8：跨版本日志（v1->v4），中间缺段不可硬接，另有归档救场 --------
    p8 = {v: f"P8-拓片《同州圣教序》版{v}" for v in range(1, 5)}

    ledger = [
        {"page": "P1", "version": 4, "checksum": cs(p1[4]), "note": "正向补写样例"},
        {"page": "P2", "version": 2, "checksum": cs(p2[2]), "note": "回退撤销样例"},
        {"page": "P3", "version": 5, "checksum": cs(p3[5]), "note": "缺段样例"},
        {"page": "P4", "version": 3, "checksum": cs(p4[3]), "note": "同号冲突样例"},
        {"page": "P5", "version": 3, "checksum": cs(p5_ledger_wrong), "note": "校验值不符样例"},
        {"page": "P6", "version": 1, "checksum": cs("P6-拓片《多宝塔碑》初录"), "note": "无材料样例"},
        {"page": "P7", "version": 3, "checksum": cs(p7[3]), "note": "坏备份样例"},
        {"page": "P8", "version": 4, "checksum": cs(p8[4]), "note": "跨版本日志样例"},
    ]

    backups_am = [
        {
            "id": "BK-0830",
            "taken_at": "08:30",
            "pages": [
                {"page": "P1", "version": 2, "content": p1[2], "checksum": cs(p1[2])},
                {"page": "P3", "version": 2, "content": p3[2], "checksum": cs(p3[2])},
                {
                    "page": "P7",
                    "version": 2,
                    "content": p7[2] + "【磁盘坏块：末尾乱码】",
                    "checksum": cs(p7[2]),  # 故意让记录校验值与实算不符
                },
                {"page": "P8", "version": 1, "content": p8[1], "checksum": cs(p8[1])},
            ],
        }
    ]

    backups_pm = [
        {
            "id": "BK-1630",
            "taken_at": "16:30",
            "pages": [
                {"page": "P2", "version": 5, "content": p2[5], "checksum": cs(p2[5])},
                {"page": "P5", "version": 2, "content": p5[2], "checksum": cs(p5[2])},
            ],
        }
    ]

    # 归档乱序：先到 v3 的 P4，后到 v1 的 P1 等
    archives = [
        {
            "id": "AR-乱序-末批",
            "received_seq": 92,
            "pages": [
                {"page": "P4", "version": 2, "content": p4[2], "checksum": cs(p4[2])},
                {"page": "P8", "version": 3, "content": p8[3], "checksum": cs(p8[3])},
            ],
        },
        {
            "id": "AR-乱序-首批",
            "received_seq": 17,
            "pages": [
                {
                    "page": "P4",
                    "version": 2,
                    "content": p4_b2,
                    "checksum": cs(p4_b2),
                },
                {"page": "P4", "version": 1, "content": p4[1], "checksum": cs(p4[1])},
            ],
        },
    ]

    change_logs = [
        # P1：v2->v3->v4 连续
        {"log_id": "L-2101", "page": "P1", "from_version": 2, "to_version": 3,
         "before_content": p1[2], "before_checksum": cs(p1[2]),
         "after_content": p1[3], "after_checksum": cs(p1[3])},
        {"log_id": "L-2102", "page": "P1", "from_version": 3, "to_version": 4,
         "before_content": p1[3], "before_checksum": cs(p1[3]),
         "after_content": p1[4], "after_checksum": cs(p1[4])},
        # P1 更早的 v1->v2 日志也在，备份 v2 可与之互证
        {"log_id": "L-2100", "page": "P1", "from_version": 1, "to_version": 2,
         "before_content": p1[1], "before_checksum": cs(p1[1]),
         "after_content": p1[2], "after_checksum": cs(p1[2])},

        # P2：高版本备份 v5，日志链 v2->v3->v4->v5，回退到 v2
        {"log_id": "L-2201", "page": "P2", "from_version": 2, "to_version": 3,
         "before_content": p2[2], "before_checksum": cs(p2[2]),
         "after_content": p2[3], "after_checksum": cs(p2[3])},
        {"log_id": "L-2202", "page": "P2", "from_version": 3, "to_version": 4,
         "before_content": p2[3], "before_checksum": cs(p2[3]),
         "after_content": p2[4], "after_checksum": cs(p2[4])},
        {"log_id": "L-2203", "page": "P2", "from_version": 4, "to_version": 5,
         "before_content": p2[4], "before_checksum": cs(p2[4]),
         "after_content": p2[5], "after_checksum": cs(p2[5])},

        # P3：备份在 v2，相邻日志只到 v3，目标 v5 所在的 v3->v4->v5
        # 区间没有任何证据触及，构成真正的缺段（不能凭 v3 内容硬推 v4）
        {"log_id": "L-2300", "page": "P3", "from_version": 1, "to_version": 2,
         "before_content": p3[1], "before_checksum": cs(p3[1]),
         "after_content": p3[2], "after_checksum": cs(p3[2])},
        {"log_id": "L-2301", "page": "P3", "from_version": 2, "to_version": 3,
         "before_content": p3[2], "before_checksum": cs(p3[2]),
         "after_content": p3[3], "after_checksum": cs(p3[3])},

        # P4：甲系 v1->v2->v3；另有冲突的乙系 v2 断言（归档），
        # 甲系日志边按内容匹配，不会被乙系带偏
        {"log_id": "L-2401", "page": "P4", "from_version": 1, "to_version": 2,
         "before_content": p4[1], "before_checksum": cs(p4[1]),
         "after_content": p4[2], "after_checksum": cs(p4[2])},
        {"log_id": "L-2402", "page": "P4", "from_version": 2, "to_version": 3,
         "before_content": p4[2], "before_checksum": cs(p4[2]),
         "after_content": p4[3], "after_checksum": cs(p4[3])},

        # P5：日志链完整可达 v3，但底册校验值指向另一份内容
        {"log_id": "L-2501", "page": "P5", "from_version": 2, "to_version": 3,
         "before_content": p5[2], "before_checksum": cs(p5[2]),
         "after_content": p5[3], "after_checksum": cs(p5[3])},

        # P7：备份损坏，靠日志端点（v1->v2、v2->v3）还原
        {"log_id": "L-2701", "page": "P7", "from_version": 1, "to_version": 2,
         "before_content": p7[1], "before_checksum": cs(p7[1]),
         "after_content": p7[2], "after_checksum": cs(p7[2])},
        {"log_id": "L-2702", "page": "P7", "from_version": 2, "to_version": 3,
         "before_content": p7[2], "before_checksum": cs(p7[2]),
         "after_content": p7[3], "after_checksum": cs(p7[3])},

        # P8：一条跨版本日志 v1->v4（缺段，不可硬接），归档 v3 与
        # 相邻日志 v3->v4 救场
        {"log_id": "L-2899", "page": "P8", "from_version": 1, "to_version": 4,
         "before_content": p8[1], "before_checksum": cs(p8[1]),
         "after_content": p8[4], "after_checksum": cs(p8[4])},
        {"log_id": "L-2803", "page": "P8", "from_version": 3, "to_version": 4,
         "before_content": p8[3], "before_checksum": cs(p8[3]),
         "after_content": p8[4], "after_checksum": cs(p8[4])},

        # 一条自校验失败的日志（P1 的重复改动，内容被改坏），应作废且不影响 P1
        {"log_id": "L-BAD", "page": "P1", "from_version": 3, "to_version": 4,
         "before_content": p1[3], "before_checksum": cs(p1[3]),
         "after_content": p1[4] + "被人涂改", "after_checksum": cs(p1[4])},
    ]

    outputs = {
        "ledger.json": {"checksum_algo": "sha256", "ledger": ledger},
        "backups_am.json": {"checksum_algo": "sha256", "backups": backups_am},
        "backups_pm.json": {"checksum_algo": "sha256", "backups": backups_pm},
        "archives.json": {"checksum_algo": "sha256", "archives": archives},
        "change_logs.json": {"checksum_algo": "sha256", "change_logs": change_logs},
    }
    for name, payload in outputs.items():
        (OUT / name).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"写出 {OUT / name}")


if __name__ == "__main__":
    main()
