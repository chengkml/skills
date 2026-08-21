#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
实体原文关联缺失文档补齐脚本（2026-08-20 新增）
对跨文档合并实体（source_refs > 1），若原文关联缺失了某个共享文档的长句，
从该文档长句中按实体名匹配补全，并按来源文档分组。

解决：早期构建 extract_entities_single.py "取前3条" 逻辑导致部分文档的长句漏进原文关联。

用法：
  python3 backfill_entity_ls.py --kb <kb_id> [--type all/biz/rule] [--dry-run] [--max-per-doc 3]
"""
import json, sys, os, re, argparse
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weknora_rpc as wr


def load_docs(wr, KB):
    doc_map = {}
    pw = 1
    while True:
        r = wr.list_docs(page=pw, page_size=20)
        data = r.get('data', [])
        if not data:
            break
        for d in data:
            doc_map[d['id']] = d.get('file_name', '')
        if len(data) < 20:
            break
        pw += 1
    return doc_map


def load_pages(wr, KB):
    pages = []
    pw = 1
    while True:
        r = wr.tool_call('list_wiki_pages', {"kb_id": KB, "page": pw, "page_size": 100})
        data = r.get('pages') or r.get('data') or []
        if not data:
            break
        pages.extend(data)
        if len(data) < 100:
            break
        pw += 1
    return pages


def build_long_sentences_by_doc(pages):
    """按文档收集长句: {kid: [(title, slug)]}"""
    by_doc = defaultdict(list)
    for p in pages:
        slug = p.get('slug', '')
        if not slug.startswith('longsentence/'):
            continue
        refs = p.get('source_refs') or []
        if not refs:
            continue
        content = p.get('content') or ''
        by_doc[refs[0]].append({
            'title': p.get('title', ''), 'slug': slug, 'content': content,
        })
    return by_doc


def link_entity_doc_sentences(by_doc, kid, title, max_per_doc):
    """从文档 kid 的长句中匹配含实体名的长句，返回 [(slug, long_sentence_title)]"""
    hits = []
    for ls in by_doc.get(kid, []):
        if title in ls['content']:
            hits.append((ls['slug'], ls['title']))
            if len(hits) >= max_per_doc:
                break
    return hits


def rebuild_ls_section(content, refs, by_doc, doc_map, entity_title, max_per_doc):
    """重建原文关联节：对每个 source_refs 文档，匹配长句，按文档分组，缺失则补齐"""
    if '## 原文关联' not in content:
        return content, False
    # 收集当前已有长句
    pre, rest = content.split('## 原文关联', 1)
    if '## ' in rest:
        sec, post = rest.split('## ', 1)
        post = '## ' + post
    else:
        sec, post = rest, ''
    existing_links = set(re.findall(r'\[\[(longsentence/[^\]|]+)', sec))

    # 对每个共享文档，匹配长句
    doc_groups = {}
    for kid in refs:
        hits = link_entity_doc_sentences(by_doc, kid, entity_title, max_per_doc)
        if hits:
            doc_groups[kid] = hits

    # 生成新的原文关联节（即使只有1个文档也分组标注）
    out = ["## 原文关联", ""]
    changed = False
    for kid, hits in doc_groups.items():
        doc_name = doc_map.get(kid, '')
        out.append(f"**《{doc_name}》**")
        for slug, lst in hits:
            out.append(f"- [[{slug}|{lst}]]")
            if slug not in existing_links:
                changed = True
        out.append("")
    # 若 content 原本有链接但 doc_groups 为空（异常），保留原样式
    if not doc_groups and existing_links:
        return content, False
    new_content = pre + '\n'.join(out).rstrip() + '\n\n' + post
    return new_content, changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--kb', default='349f7223-2a8a-4b9e-ae6b-95565fd93d06')
    ap.add_argument('--type', default='all', choices=['all', 'biz', 'rule'])
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--max-per-doc', type=int, default=3)
    args = ap.parse_args()

    wr.load_config()
    wr.mcp_init()
    KB = args.kb

    doc_map = load_docs(wr, KB)
    pages = load_pages(wr, KB)
    by_doc = build_long_sentences_by_doc(pages)

    def _ok(slug):
        if args.type == 'biz':
            return slug.startswith('entity-b-')
        if args.type == 'rule':
            return slug.startswith('entity-r-')
        return slug.startswith('entity-b-') or slug.startswith('entity-r-')

    ents = [p for p in pages if _ok(p.get('slug', ''))]
    print(f"实体: {len(ents)}")

    changed = 0
    multi_checked = 0
    for p in ents:
        slug = p.get('slug', '')
        refs = p.get('source_refs') or []
        if len(refs) <= 1:
            continue  # 单文档实体已由 group 处理，此处只补跨文档缺失
        multi_checked += 1
        if args.dry_run:
            content = p.get('content') or ''
            nc, ch = rebuild_ls_section(content, refs, by_doc, doc_map, p.get('title', ''), args.max_per_doc)
            if ch:
                changed += 1
            continue
        r = wr.tool_call('wiki_read_page', {"kb_id": KB, "slug": slug})
        if 'error' in r:
            continue
        content = r.get('content') or ''
        title = r.get('title', '')
        folder_id = r.get('folder_id', '')
        rrefs = r.get('source_refs') or []
        nc, ch = rebuild_ls_section(content, rrefs, by_doc, doc_map, title, args.max_per_doc)
        if ch:
            wr.tool_call('update_wiki_page', {
                "kb_id": KB, "slug": slug, "title": title, "content": nc,
                "folder_id": folder_id, "source_refs": rrefs,
            })
            changed += 1

    print(f"\n=== 完成 ===")
    print(f"跨文档实体检查: {multi_checked}")
    print(f"补齐/更新原文关联: {changed}")
    print(f"{'DRY-RUN 未写库' if args.dry_run else '已写库'}")


if __name__ == '__main__':
    main()