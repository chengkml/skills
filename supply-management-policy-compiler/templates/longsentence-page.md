# 长句原文页模板（longsentence-page.md）

page_type=`original_sentence`
slug=`longsentence/<md5(kid)[:10]>-<md5(text)[:8]>`
title=`<LLM 摘要标题，15 字内>（2026-08-19 起 v2 由 LLM 依据内容生成；旧规范为句首 ~40 字截断，已弃用）`
folder_id=`<长句原文目录id>`
source_refs=`[kid]`

## 结构

```markdown
# <LLM 摘要标题>

<长句全文，原文一字不改>
```

## 追加部分（第 12 步双向引用）

```markdown

**相关关键词**：[[keyword/xxx|词1]]、[[keyword/xxx|词2]]
```

## 要求

- content = 句子**全文**，不截断、不改写
- 句子来自清洗后的切片（去锚点/页码噪音）
- 长句拆分方式：**v2 LLM 语义拆分**（`scripts/extract_long_sentences_v2.py`，切片+上下文+摘要 → LLM 按逻辑自包含最小单元拆分，原文包含校验防改写）——不再按标点硬切
- title = LLM 摘要标题（保留核心业务概念，不用"关于/规定/要求"泛化开头，不带标点）
- 第 12 步通过 update_wiki_page 追加相关关键词链接（**必须带 folder_id**）

## 参考样例
- 标题"采购管理办法制定目的依据" → "为加强公司采购管理，规范采购实施程序，控制采购成本…"（A1 24 实测 2026-08-19）
- 标题"采购定义" → "本办法所称采购，是指以书面合同方式取得工程、货物和服务的行为…"
