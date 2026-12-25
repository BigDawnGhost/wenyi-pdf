# 目录与分层

```text
wenyi_pdf/
  document.py    全流程只有这里知道：read() 读，Document.write() 写
  cli.py         命令行，只调用 document.py
  page/          数据：字形、词和行、版面区域、块、段落
  pdf/           read.py 读字形，write.py 切字和盖层
  layout/        版面模型（可换）
  rules/         规则（可改），一个主题一个文件
  typeset/       排版引擎（可换）；job.py 把工作写成普通数据
  translate/     调用 Wenyi 翻译；导出、读入人工译文；离线占位译文
  output/        合成成品：公式、链接、书签、自检、报告、标注图
bench/           用带标签的公开 PDF 打分；不随包安装
tests/           行为测试，PDF 都是现场手写的
```

## 依赖方向

```text
page  ←  layout、rules、typeset、translate、pdf
pdf   ←  rules.fonts（读字时要知道哪些是数学字体）
output ← page、pdf、typeset
document ← 以上全部   cli ← document
```

规则不知道用的是哪个版面模型，也不知道译文怎么排；引擎不知道有规则。`tests/test_boundaries.py` 检查这些方向。

## 换版面模型

`layout/__init__.py` 的 `ENGINES` 登记名字，命令行用 `--layout` 选。现有 `v3`（默认）、`v2`、`v4`、`heron`。

新模型写成一个可调用对象，放在 `layout/` 下并登记：

- 输入：PDFium 的页面对象。
- 输出：`list[Region]`，每个区域有标签（`page.regions.LABELS` 之一）、置信度、框（左上角为原点的显示坐标，单位磅）和阅读顺序。
- 模型不给阅读顺序时，用 `page.regions.in_columns` 补上。

不想放进包里的模型，把对象直接传给 `read(path, layout=...)`。`bench/yolo.py` 就是这样接的：它的文件标注 AGPL，只用来对比。

换模型后先跑 `bench/score.py`。规则里的阈值是在 V3 上找到的。

## 换排版引擎

`typeset/__init__.py` 的 `ENGINES` 登记名字，命令行用 `--typesetter` 选。现在只有 `typst`。引擎要实现两个方法：

- `measure(job)`：为每个单元找出能放进框里的最大字号和行距，返回 `id`、`size`、`pitch`、`done`。
- `render(job)`：按 `unit["fixed"]` 里定好的字号和行距排版，返回透明底的 PDF，每个作业页一页。

`job` 是普通字典，可以直接存成 JSON：

| 字段 | 内容 |
| --- | --- |
| `pages[]` | `width`、`height`，单位磅 |
| `units[].frames[]` | 可用的框：`page`、`x`、首行基线 `baseline`、`width`、`height`，以及原文占用的高度 `printed` |
| `units[].groups[]` | 展示公式隔开的各部分：`tokens`，以及用从第 `start` 个起的 `count` 个框 |
| `tokens[]` | 文字（可带粗斜体、颜色、上下标、`tracer`）、公式占位（`object`、宽、高、基线以下深度）或空隙 `gap` |
| 其他 | `size`、`pitch`、`least`（最小字号）、`align`、`indent`、字体名和颜色 |

公式和链接不由引擎印：引擎只在它们的位置留一个地址为 `tracer` 的链接注释，`output/` 据此放上真正的内容。

## 改规则

规则分两层：

1. **单页规则**由 `rules/page.py` 依次调用，顺序和各文件的职责写在 `rules/__init__.py` 开头。
2. **全文规则**登记在 `rules/document.py` 的 `DOCUMENT_RULES`，依次执行。每条是一个函数，接收全部页面并就地修改。

加一条全文规则：在 `rules/` 写一个函数，在 `DOCUMENT_RULES` 加一行，在 [rules.md](rules.md) 说明理由和来源。

看一条全文规则值不值：

```bash
uv run python bench/score.py --without captions
uv run wenyi-pdf inspect paper.pdf out/ --without captions
```

每条新规则至少配两个测试：一个它该管的例子，一个只是看着像、它不该管的例子。
