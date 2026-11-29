SAMPLE = {
    "events": [
        {"kind": "write", "page": "STELE-A", "lsn": 10},
        {"kind": "write", "page": "STELE-B", "lsn": 11},
        {"kind": "sync", "durable_lsn": 11},
        {"kind": "write", "page": "STELE-A", "lsn": 12},
        {"kind": "write", "page": "STELE-C", "lsn": 13},
        {"kind": "window", "label": "17:30 首轮", "page_budget": 2},
        {"kind": "sync", "durable_lsn": 13},
        {"kind": "window", "label": "17:45 交接", "page_budget": 1},
        {"kind": "write", "page": "STELE-B", "lsn": 20},
        {"kind": "sync", "durable_lsn": 20},
        {"kind": "window", "label": "18:00 收班", "page_budget": 2},
    ]
}
