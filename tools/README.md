# 拓片目录还原工具（按交班底册逐页对账）

把馆方的四类交班材料还原成拓片目录：

| 材料 | JSON 字段 | 含义 |
|---|---|---|
| 交班底册 | `ledger` | 每页的目标版本与内容校验值（对账基准） |
| 分时备份 | `backups` | 某页在某版本的整页内容，可多份、可只含部分页 |
| 归档记录 | `archives` | 与备份同构，到达顺序允许乱序 |
| 改页日志 | `change_logs` | 相邻版本改动前后的内容与各自校验值 |

## 还原规则（与交班要求一一对应）

1. **自校验先行**：备份、归档、日志自带校验值与实算不符即作废隔离，
   绝不参与还原，问题逐条列入报告 `input_issues`。
2. **只认相邻版本边**：`to_version = from_version + 1` 的日志才能衔接
   两个版本；跨版本日志的前后内容仍可作独立证据锚点，但中间缺段不硬接。
3. **同号冲突不硬接**：同一版本出现多种内容时，边按内容校验值匹配，
   冲突血缘不会被拼在一起；冲突写入该页 `warnings` 并标明出处。
4. **同页可换备份**：每份备份/归档/日志端点都是独立锚点，引擎从全部
   锚点分别搜索，等价于"换一份备份试"。
5. **可前补、可回撤**：日志边双向遍历，高版本备份可沿边回退撤销到
   低版本目标。
6. **逐页对账、整册闸口**：每页末态实算校验值与底册比对；全部对上才
   输出完整目录（`catalog.json` 的 `complete=true`），否则目录为空，
   失败页与原因只出现在报告里。

失败原因码：`无可用锚点`、`日志缺段无法衔接`（报告给出断点版本）、
`目标版本内容与底册校验值不符`、`目标版本不可达`、`底册同页条目互相冲突`。

## 用法

```bash
# 工具与数据分目录；-I 隔离模式，数据只通过绝对路径传入
python3 -I /workspace/tools/run_restore.py \
  --input /path/to/ledger.json /path/to/backups*.json \
          /path/to/archives.json /path/to/change_logs.json \
  --report-out report.json --catalog-out catalog.json
```

退出码：`0` 全部对上；`2` 有页还原不了；`3` 存在整文件无法解析。

## 测试与样例

```bash
python3 -I /workspace/tools/test_reconstructor.py     # 11 条规则测试
python3 -I /workspace/data_demo/generate_demo.py      # 生成覆盖各类故障的样例
```

## 输入 JSON 结构

```json
{
  "checksum_algo": "sha256",
  "ledger": [{"page": "STELE-A", "version": 4, "checksum": "sha256:hex…"}],
  "backups": [{"id": "BK-0830", "pages": [
    {"page": "STELE-A", "version": 2, "content": "…", "checksum": "sha256:hex…"}]}],
  "archives": [{"id": "AR-1", "pages": [ ] }],
  "change_logs": [{"log_id": "L1", "page": "STELE-A",
    "from_version": 2, "to_version": 3,
    "before_content": "…", "before_checksum": "sha256:hex…",
    "after_content": "…", "after_checksum": "sha256:hex…"}]
}
```

校验值支持 `algo:hex`（sha256/sha1/md5），也接受纯 hex（取文件级
`checksum_algo`，默认 sha256）。四类记录可拆在任意多个文件里重复传入。
