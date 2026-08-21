#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
空原文关联实体 — LLM 判别补全脚本（2026-08-20 方案A）
对原文关联为空/待补充的实体，用 分词候选 + LLM 语义判别 确定应关联哪些长句，
避免误链（方案A：增强匹配 + LLM 判别）。

流程：
1. 对每个空置实体，取来源文档中「分词候选」命中的长句（候选 top N）
2. LLM 判定：实体语义上是否对应这些候选长句，输出应关联的子集
3. 提供 --apply 写库，否则只输出判别结果（/tmp/entity_ls_classify.json）

用法：
  python3 classify_entity_ls.py --kb <kb_id> [--type all/biz/rule] [--limit N] \
      [--cand-per-doc 5] [-o out.json] [--apply]
"""
import json, sys, os, re, argparse, time
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weknora_rpc as wr

try:
    import jieba
except ImportError:
    jieba = None

STOP = set('关于的规定应当可以按照以及公司集团上海进行等从到根据要求规则职责定义原则情形处理审批决策范围'.split())

PROMPT = """你是采购制度知识库的关联判别专家。某个实体页「{entity}」需要从它的来源制度文档中找到对应的原文长句。

候选长句标题如下（可能包含不相关的干扰项）：
{candidates}

请判断：这些候选长句哪些是「{entity}」这个实体的真实原文出处（语义上确实在描述/规定该实体）？

规则：
- 返回一个 JSON 数组，元素为候选长句的编号（如 [1,3]），表示该候选确实是「{entity}」的原文关联
- 若没有任何候选真正对应，返回空数组 []
- 只输出 JSON 数组，不要任何解释
- 候选编号从 1 开始
"""


def load_docs(wr, KB):
    dm = {}
    pw = 1
    while True:
        r = wr.list_docs(page=pw, page_size=20)
        data = r.get('data', [])
        if not data:
            break
        for d in data:
            dm[d['id']] = d.get('file_name', '')
        if len(data) < 20:
            break
        pw += 1
    return dm


def load_pages(wr, KB):
    out = []
    pw = 1
    while True:
        r = wr.tool_call('list_wiki_pages', {"kb_id": KB, "page": pw, "page_size": 100})
        data = r.get('pages') or r.get('data') or []
        if not data:
            break
        out.extend(data)
        if len(data) < 100:
            break
        pw += 1
    return out


def keywords(text):
    if not jieba:
        return [w for w in re.findall(r'[\u4e00-\u9fff]{2,}', text)][:4]
    words = [w for w in jieba.lcut(text) if len(w) >= 2 and w not in STOP]
    seen = set()
    kw = []
    for w in words:
        if w not in seen:
            seen.add(w)
            kw.append(w)
    return kw


def candidates_for(by_doc, kid, title, n):
    """用分词关键词在文档长句 title 中找候选"""
    kw = keywords(title)
    if not kw:
        return []
    scored = []
    for lt, lc, sl in by_doc.get(kid, []):
        ov = sum(1 for k in kw if k in lt)
        if ov > 0:
            scored.append((ov, sl, lt))
    scored.sort(key=lambda x: -x[0])
    return [(s, t) for _, s, t in scored[:n]]


def llm_judge(wr, entity, cand_titles, max_tokens=4000):
    """LLM 判别实体应关联哪些候选长句（返回下标列表）"""
    if not cand_titles:
        return []
    cand_text = '\n'.join(f"{i+1}. {t}" for i, t in enumerate(cand_titles))
    prompt = PROMPT.format(entity=entity, candidates=cand_text)
    for attempt in range(3):
        try:
            result = wr.llm_call([
                {"role": "system", "content": "你是采购制度语义判别专家，只输出JSON数组。"},
                {"role": "user", "content": prompt},
            ], max_tokens=max_tokens)
            result = wr.ensure_full_json(result)
            # 尝试解析为数组
            text = result.strip()
            if text.startswith('['):
                arr = json.loads(text)
            else:
                # 可能是 {"result": [...]} 等
                parsed = json.loads(text)
                arr = parsed.get('result', parsed) if isinstance(parsed, dict) else parsed
            if isinstance(arr, list):
                return [int(i) for i in arr if isinstance(i, (int, float)) or str(i).isdigit()]
        except Exception:
            if attempt == 2:
                return []
            time.sleep(3)
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--kb', default='349f7223-2a8a-4b9e-ae6b-95565fd93d06')
    ap.add_argument('--type', default='all', choices=['all', 'biz', 'rule'])
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--cand-per-doc', type=int, default=5)
    ap.add_argument('-o', '--output', default='/tmp/entity_ls_classify.json')
    ap.add_argument('--apply', action='store_true', help='写库补齐原文关联')
    args = ap.parse_args()

    wr.load_config()
    wr.mcp_init()
    KB = args.kb

    doc_map = load_docs(wr, KB)
    pages = load_pages(wr, KB)
    by_doc = defaultdict(list)
    for p in pages:
        if p.get('slug', '').startswith('longsentence/'):
            refs = p.get('source_refs') or []
            if refs:
                by_doc[refs[0]].append((p.get('title', ''), p.get('content') or '', p.get('slug', '')))

    def _ok(slug):
        if args.type == 'biz':
            return slug.startswith('entity-b-')
        if args.type == 'rule':
            return slug.startswith('entity-r-')
        return slug.startswith('entity-b-') or slug.startswith('entity-r-')

    ents = [p for p in pages if _ok(p.get('slug', ''))]

    results = {}
    processed = 0
    for p in ents:
        slug = p.get('slug', '')
        r2 = wr.tool_call('wiki_read_page', {"kb_id": KB, "slug": slug})
        if 'error' in r2:
            continue
        full = r2.get('content') or ''
        if '## 原文关联' not in full:
            continue
        sec = full.split('## 原文关联')[1]
        sec = sec.split('## ')[0] if '## ' in sec else sec
        if re.findall(r'\[\[(longsentence/[^\]|]+)', sec):
            continue  # 已有链接，跳过
        refs = r2.get('source_refs') or []
        title = r2.get('title', '')

        # 收集每个文档的候选
        cand_by_kid = {}
        for kid in refs:
            c = candidates_for(by_doc, kid, title, args.cand_per_doc)
            if c:
                cand_by_kid[kid] = c
        if not cand_by_kid:
            results[slug] = {'entity': title, 'linked': [], 'no_candidates': True}
            continue

        # LLM 判别（逐文档）
        linked = []  # [(slug, title)]
        for kid, cand in cand_by_kid.items():
            cand_titles = [t for _, t in cand]
            chosen = llm_judge(wr, title, cand_titles)
            for idx in chosen:
                if 1 <= idx <= len(cand):
                    linked.append(cand[idx - 1])

        # 去重
        seen = set()
        uniq = []
        for s, t in linked:
            if t not in seen:
                seen.add(t)
                uniq.append((s, t))

        results[slug] = {'entity': title, 'linked': uniq, 'no_candidates': False}

        if args.apply and uniq:
            # 重建原文关联
            pre, rest = full.split('## 原文关联', 1)
            if '## ' in rest:
                sec2, post = rest.split('## ', 1)
                post = '## ' + post
            else:
                sec2, post = rest, ''
            # 按来源文档分组
            doc_groups = defaultdict(list)
            for s, t in uniq:
                # 由 slug 前缀找文档
                pref = s.split('longsentence/')[1][:10]
                found_kid = None
                for k in refs:
                    for lt, lc, sl in by_doc.get(k, []):
                        if sl == s:
                            found_kid = k
                            break
                    if found_kid:
                        break
                doc_groups[found_kid or refs[0]].append((s, t))
            out = ["## 原文关联", ""]
            for kid, hh in doc_groups.items():
                out.append(f"**《{doc_map.get(kid, '')}》**")
                for s, t in hh[:3]:
                    out.append(f"- [[{s}|{t}]]")
                out.append("")
            nc = pre + '\n'.join(out).rstrip() + '\n\n' + post
            r3 = wr.tool_call('update_wiki_page', {
                "kb_id": KB, "slug": slug, "title": title, "content": nc,
                "folder_id": r2.get('folder_id', ''), "source_refs": refs,
            })
            results[slug]['applied'] = 'error' not in r3

        processed += 1
        if args.limit and processed >= args.limit:
            break

    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    linked_cnt = sum(1 for v in results.values() if v.get('linked'))
    no_cand = sum(1 for v in results.values() if v.get('no_candidates'))
    print(f"=== 完成: 判别 {len(results)} 个实体 ===")
    print(f"关联到长句: {linked_cnt}")
    print(f"无候选/无对应: {no_cand}")
    print(f"结果: {args.output}")


if __name__ == '__main__':
    main()