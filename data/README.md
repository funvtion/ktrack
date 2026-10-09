# data/

合成数据与种子数据的输出目录。**本目录下的数据文件不入库**（`.gitignore` 已排除
`*.csv` / `*.jsonl` / `*.parquet` / `*.npz`），原因是生成器在
`backend/src/ktrack/engine/dataset.py`，固定随机种子，重生成只需秒级：

```bash
make data          # 或 .venv/bin/python backend/scripts/gen_data.py
```

产出的两份文件：

| 文件 | 用途 |
|---|---|
| `synthetic_sequences.npz` | 模型评测、单元测试、性能剖析直接读数组 |
| `attempts.csv` | 种子数据入库、JMeter 参数化数据源 |

任何人重新生成应得到**逐位相同**的结果；如果不同，说明生成器被改坏或随机种子被换，
这是复现性事故，要当作缺陷提。
