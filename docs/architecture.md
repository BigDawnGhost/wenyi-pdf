# 目录与分层

```text
wenyi_pdf/
  document.py    全流程只有这里知道：read() 读，Document.write() 写
  cli.py         命令行，只调用 document.py
  page/          数据：字形、词和行、版面区域、块、段落
  pdf/           read.py 读字形，write.py 切字和盖层
  layout/        版面模型（可换）
  rules/         规则（可改），一个主题一个文件
  typeset/       排版引擎（可换）；job.py 把工作写成普通数据，arrange.py 让相邻的段落和公式互相让位
  translate/     调用 Wenyi 翻译；名单里的注号归位；导出、读入人工译文；离线占位译文
  output/        合成成品：公式、链接、书签、自检、报告、标注图
bench/           用带标签的公开 PDF 和 LaTeX 论文打分；不随包安装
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

## 出错时怎么办

用户的 PDF 什么样都有，总会有规则没想到的情况。原则是：**哪里出错就只退回哪里，其余照常翻完**，并在报告末尾逐条写明步骤、页码和出错的代码位置。

| 出错的地方 | 退回到 |
| --- | --- |
| 单页里的一条规则 | 当它没有结论：文字仍是一段、照样翻译；拆不开的表格、图保留原样 |
| 一条全文规则 | 重新整理各页，不用这条规则 |
| 一页读不出、版面模型失败或写不回去 | 这一页保留原样；写到一半的不留 |
| 一批翻译失败 | 逐段再试；仍然失败的段落保留原文，下次运行会再请求 |
| 提取术语、注号归位失败 | 保留译文 |
| 某一段让排版引擎出错 | 对半查找是哪一段，只保留它的原文 |
| 书签、自检失败 | 文件照常写出 |

只有这些情况整份停下，并说明原因：文件损坏或有密码、没有一页读得出、没有一段译得出。连续失败 3 批（并发更多时按并发数）后不再发请求，已有的译文仍会写出。

做法在 `page/problems.py`：可能失败的步骤用 `problems.attempt(步骤, 函数, …, default=退路)` 调用。`document.read()` 建一个宽容的 `Problems`；直接调用规则、跑测试和打分时是严格的，错误照常抛出，不会被悄悄吞掉。`tests/test_failures.py` 让每一步依次出错，检查其余内容仍在。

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

- `measure(job)`：为每个单元找出能放进框里的最大字号和行距，返回 `id`、`size`、`pitch`、`done`，以及译文较短时能放宽到的行距 `widest`。单元带有 `tries`（几个行距）时，字号已经在 `fixed` 里，不返回 `widest`，改为返回 `heights`：每个框的文字在自己的行距和这几个行距下各有多高。
- `render(job)`：按 `unit["fixed"]` 里定好的字号和行距排版，框自己带有 `pitch` 时以框的为准；返回透明底的 PDF，每个作业页一页。

`job` 是普通字典，可以直接存成 JSON：

| 字段 | 内容 |
| --- | --- |
| `pages[]` | `width`、`height`，单位磅 |
| `units[].frames[]` | 可用的框：`page`、`x`、首行基线 `baseline`、`width`、`height`，原文占用的高度 `printed`，放宽行距时可用到的高度 `own`，到下方第一样东西为止的高度 `reach`，首行公式可以高出文字的高度 `over`；`arrange.py` 会改 `baseline`、加上 `pitch` |
| `units[].groups[]` | 展示公式隔开的各部分：`tokens`，以及用从第 `start` 个起的 `count` 个框 |
| `tokens[]` | 文字（可带粗斜体、颜色、上下标、`tracer`）、公式占位（`object`、宽、高、基线以下深度）或空隙 `gap` |
| 其他 | `size`、`pitch`、`least`（最小字号）、`align`、`indent`、字体名和颜色 |

公式和链接不由引擎印：引擎只在它们的位置留一个地址为 `tracer` 的链接注释，`output/` 据此放上真正的内容。

## 改规则

规则分三处登记，都可以用 `--without 名字` 单独关掉，名字见 [rules.md](rules.md)：

1. **单页规则**由 `rules/page.py` 依次调用，登记在 `PAGE_RULES`。顺序和各文件的职责写在 `rules/__init__.py` 开头。
2. **分段条件**登记在 `rules/paragraphs.py` 的 `PARAGRAPH_RULES`。每条是一个函数，接收两行之间的一个位置（`Place`），回答这里是否另起一段；任意一条说是就分。
3. **全文规则**登记在 `rules/document.py` 的 `DOCUMENT_RULES`，依次执行。每条接收全部页面并就地修改。

加一条规则：写函数，登记一行，在 [rules.md](rules.md) 说明理由和来源（测试会检查有没有写）。然后看它值不值：

```bash
uv run python bench/ablate.py review control            # 逐条关掉，各值多少
uv run python bench/score.py review --without captions  # 只看一条
uv run wenyi-pdf inspect paper.pdf out/ --without captions
```

写规则时没看过的文件上，它要在几份里都有用，变差的不能多于变好的。做不到就不加，或者先看能否改好已有的一条。

每条新规则至少配两个测试：一个它该管的例子，一个只是看着像、它不该管的例子。
