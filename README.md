# wenyi-pdf

把 PDF 读成 Wenyi 的翻译单元，再把译文排回原来的位置。这是一个独立原型：不用 BabelDOC、PyMuPDF，也不含它们的代码。

```text
PDF ─ 读字形 ─ 版面模型 ─ 规则 ─ wy.Unit ─ Wenyi 翻译与对齐 ─ Typst 排版 ─ 切掉旧字、盖上新字 ─ 自检
```

- 只切掉被翻译的字，以及跟着译文移动的展示公式和项目符号；其余图形、表格线、图片、页码原封不动。
- 公式、上标注号作为占位符跟着句子走；公式用原字形重印，仍可搜索和复制。
- 粗体、斜体、颜色、链接交给 Wenyi 的富文本对齐，落在译文对应的词上。
- 被展示公式隔开、跨栏或跨页的一句话，作为一段翻译，再拆回原来的几个框。
- 完成后逐页比较像素：译文以外的地方若有变化，会写在报告里。
- 某条规则、某一段或某一页出错时，只有那一处保留原样，其余照常翻完，报告里写明是哪里。

目录结构、怎么换版面模型或排版引擎见 [docs/architecture.md](docs/architecture.md)；规则、证据和已知缺口见 [docs/rules.md](docs/rules.md)，测量数字见 [docs/measurement.md](docs/measurement.md)。

## 安装

```bash
uv sync
```

版面模型 PP-DocLayoutV3（Apache-2.0）第一次使用时自动下载并核对校验和。字体要自己放进 `~/.cache/wenyi-pdf/fonts/zh/`（或用 `WENYI_PDF_FONTS` 指定目录）：Noto Sans、Noto Serif、思源黑体 CN、思源宋体 CN 的常规和粗体（Noto 另需斜体），以及霞鹜文楷 GB 常规体。这些字体都是 OFL 许可。

## 使用

```bash
# 看结构：每页一张标注图，加一份 structure.json
uv run wenyi-pdf inspect paper.pdf out/ --pages 1-10

# 离线试排：用占位文字检查版面，不发请求
uv run wenyi-pdf translate paper.pdf paper.zh.pdf --pages 1-10 --pretend

# 翻译：按 Wenyi 的方式从环境变量读 Key，会产生费用
uv run wenyi-pdf translate paper.pdf paper.zh.pdf --pages 1-10 --model deepseek

# 同时翻译 8 批，快得多；同一轮的各批看不到彼此的译法，译名可能不如逐批翻译统一
uv run wenyi-pdf translate paper.pdf paper.zh.pdf --model deepseek --jobs 8

# 翻译：使用 Wenyi Desktop 存在系统凭据库里的 Key，关闭思考（仅 Linux 路径）
uv run --extra desktop wenyi-pdf translate paper.pdf paper.zh.pdf --pages 1-10 --desktop deepseek

# 换版面模型，或关掉某条全文规则看区别
uv run wenyi-pdf inspect paper.pdf out/ --layout v4 --without flow

# 人工翻译：导出文字，填好 target 再排回去
uv run wenyi-pdf texts paper.pdf texts.json
uv run wenyi-pdf translate paper.pdf paper.zh.pdf --texts texts.json
```

译文存在目标文件旁边的 `.wenyi` 项目里，中断后重跑只翻译没翻完的部分。

## 开发

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

`bench/` 用带标签的公开 PDF 和 LaTeX 论文给规则打分，也给原版 BabelDOC 打分，用法见 [docs/measurement.md](docs/measurement.md)。

许可证：GPL-3.0-only。
