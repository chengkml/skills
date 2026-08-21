#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""高频关键词提取：jieba 分词 -> 过滤 -> 频次>=2 取 Top N。

Usage:
    uv run --with jieba --with pyyaml python extract_keywords.py sentences.json [-o keywords.json] [--top 15]

输入: sentences.json（[{text, ...}, ...]，extract_long_sentences.py 输出；或 chunks JSON）
输出: keywords.json（[{word, freq, examples:[长句节选...]}, ...]）

后续建页: 每词 slug=keyword/<md5(版本目录id|word)[:8]>, title=word,
          content 按 templates/keyword-page.md, page_type=concept,
          folder_id=<高频关键词目录id>
"""
import json
import re
import sys

# 停用词表（2026-08-12 两次实测扩充）：
# 第一轮：有限公司/以上/特定/实施/文件/方式 等无区分度词
# 第二轮：部门/工作/负责/结果/采用/活动/服务/工程/合同/需求 等制度文档通用词
# 第三轮：内容/其他/依法/有关/流程/货物/方案 等弱语义词
STOPWORDS = {
    '的', '了', '应', '采购', '公司', '管理', '事项', '相关', '进行', '以及',
    '或者', '对', '在', '与', '和', '等', '应当', '必须', '不得', '按照',
    '根据', '通过', '对于', '可以', '应当', '单位', '项目', '情况',
    '有限公司', '以上', '特定', '实施', '文件', '方式', '以下', '规定',
    '要求', '中国移动', '集团', '办法', '采购人', '供应商', '采购工作',
    '部门', '工作', '负责', '结果', '采用', '活动', '服务', '工程', '合同',
    '需求', '项目', '单位', '相关', '应当', '可以', '进行',
    '内容', '其他', '依法', '有关', '流程', '货物', '方案',
    '工作', '情况', '实施', '规定', '按照',
}

CHAPTER_RE = re.compile(r'^第[一二三四五六七八九十百千0-9]+[章节条款]')


def filter_word(w):
    if len(w) < 2 or len(w) > 8:
        return False
    if w in STOPWORDS:
        return False
    if re.fullmatch(r'[0-9A-Za-z]+', w):
        return False
    if CHAPTER_RE.match(w):
        return False
    return True


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    in_path = sys.argv[1]
    out_path = sys.argv[3] if len(sys.argv) > 3 and sys.argv[2] == '-o' else 'keywords.json'
    top_n = 15
    for i, a in enumerate(sys.argv):
        if a == '--top':
            top_n = int(sys.argv[i + 1])

    import jieba
    data = json.load(open(in_path, encoding='utf-8'))
    texts = []
    for item in data:
        if 'text' in item:
            texts.append(item['text'])
        elif 'content' in item:
            texts.append(item['content'])

    full = '\n'.join(texts)
    from collections import Counter
    freq = Counter(w for w in jieba.lcut(full) if filter_word(w))

    keywords = []
    for w, c in freq.most_common():
        if c < 2:
            break
        examples = []
        for t in texts:
            if w in t:
                idx = t.find(w)
                examples.append(t[max(0, idx - 30): idx + len(w) + 30])
                if len(examples) >= 2:
                    break
        keywords.append({'word': w, 'freq': c, 'examples': examples})
        if len(keywords) >= top_n:
            break

    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(keywords, f, ensure_ascii=False, indent=2)
    print(f'top {len(keywords)} keywords saved: {out_path}')
    for k in keywords:
        print(f"  {k['word']} x{k['freq']}")


if __name__ == '__main__':
    main()
