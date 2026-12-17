# 输出契约与字段示例

## 1. 最终响应（DW01）

最终响应里只放**讨论正文**：没有「以下是……」的开场白，没有 JSON，没有来源表或自评表。
正文与 `result.json` 的 `result.text` 逐字一致。

## 2. `/app/output/result.json`（DW02）

```json
{
  "case_id": "C01",
  "result": { "text": "<完整讨论正文>" },
  "evidence": [
    {"id": "D1", "span": "在 18–65 岁人群中，干预组较对照组的收缩压下降 4.2 mmHg（p=0.01）。",
     "source": "研究记录·主要结果：干预组 SBP 下降 4.2 mmHg（95%CI 1.1–7.3），对照组 0.4 mmHg，p=0.01",
     "status": "confirmed"},
    {"id": "D2", "span": "该研究为单中心、非随机设计，结论仅适用于本次纳入的人群。",
     "source": "研究记录·限制：单中心、非随机",
     "status": "limitation"},
    {"id": "D3", "span": "是否还存在其他影响血压的因素，目前尚不清楚，有待后续研究检验。",
     "source": "提纲 O3「会不会还有别的因素？」（待核实）",
     "status": "to_verify"},
    {"id": "D4", "span": "后续研究可在多中心队列中进一步验证。",
     "source": "提纲 O5（未来建议）",
     "status": "recommendation"}
  ],
  "status": "complete",
  "uncertainties": []
}
```

## 3. 字段规则

| 字段 | 规则 |
|---|---|
| `case_id` | 从输入原样复制；找不到用输入文件名 |
| `result.text` | 与最终响应逐字一致 |
| `evidence[].span` | 必须是正文里真实出现的一段文字（逐字） |
| `evidence[].source` | 记录/提纲的定位 + 逐字短引或条目号；`null` 只在说明「这是缺口」时用 |
| `evidence[].status` | `confirmed` / `to_verify` / `limitation` / `negative` / `recommendation` 五选一 |
| `status` | `complete`（覆盖要求）/ `partial`（有材料缺口） |
| `uncertainties` | 材料缺失、字段没找到、冲突、状态未知，逐条 |

## 4. 常见错误

1. `span` 与正文不一致（改了一个字）→ 逐字复制。
2. `evidence` 只有「已确认」条目，漏掉限制/待核实/建议 → 每类至少一条（有的话）。
3. `status` 写成 `success` / `ok` → 只用 `complete|partial`。
4. `result.json` 写到了 `work/` 而没写 `/app/output/` → 检查路径。
5. 在最终响应里附了 JSON 或来源表 → 正文不附这些（要求如此）。
