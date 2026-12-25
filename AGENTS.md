# wenyi-pdf 开发约定

- 先读 [docs/architecture.md](docs/architecture.md)（目录、分层、换引擎）；改规则前读 [docs/rules.md](docs/rules.md)。
- 不引入 BabelDOC、bridge 或 PyMuPDF 的代码和依赖：它们是 AGPL，本项目是 GPL-3.0-only。可以参考思路，但要自己重写。
- 规则阈值用字号、行距、栏宽的比例；只接受没有歧义的证据，拿不准就保留原样。
- 每条新规则配一个该命中的测试和一个不该命中的测试。
- 重构不改变结果；规则变化要跑 `bench/score.py`，动到公式时再跑 `bench/formulas.py`，并说明分数怎么变。
- 加规则前先用 `bench/ablate.py` 在没看过的文件上测它值多少；改好旧规则优先于加新规则。
- 测试离线运行，不请求模型。真实翻译会产生费用。密钥只留在内存，不写入文件或日志。
- PDF、`.wenyi` 项目、模型和字体不提交；都放在被忽略的 `work/` 或缓存目录。
- 代码注释用标准英语，文档用中文。

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```
