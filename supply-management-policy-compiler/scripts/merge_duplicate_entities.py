#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
跨文档同名实体合并脚本（2026-08-19 新增）。

用法：
  python merge_duplicate_entities.py --kb <kb_id> [--dry-run]

流程：
1. 扫描全库实体页（entity, business_ontology, rule_ontology）
2. 按 title 分组，找出同名实体组
3. 对每组：
   a. 读取所有页面的完整内容
   b. 提取并合并 关联实体表、关键规则表、原文关联（去重）
   c. 合并 source_refs 和 folder_ids
   d. 更新主页（保留内容最长的页为主页）
   e. 更新 source_refs 去重
   f. 软删重复页
"""

import json, re, sys, os, argparse
from collections import defaultdict

# Add script dir to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weknora_rpc as wr


def extract_table(content, section_title):
    """从 markdown 内容中提取表格，返回行列表。"""
    pattern = rf'## {section_title}\n\n\|[^\n]+\n\|[-| ]+\n(.*?)(?=\n## |\n$)'
    m = re.search(pattern, content, re.DOTALL)
    if not m:
        return []
    rows = []
    for line in m.group(1).strip().split('\n'):
        line = line.strip()
        if line.startswith('|') and line.endswith('|'):
            rows.append(line)
    return rows


def extract_text_refs(content, section_title):
    """从 markdown 内容中提取某节下的 wiki 链接列表。"""
    pattern = rf'## {section_title}\n\n(.*?)(?=\n## |\n$)'
    m = re.search(pattern, content, re.DOTALL)
    if not m:
        return []
    # Extract [[slug|title]] links
    links = re.findall(r'\[\[([^\]]+)\]\]', m.group(1))
    return links


def deduplicate_rows(rows, key_col=0):
    """按指定列去重行。"""
    seen = set()
    result = []
    for row in rows:
        cells = [c.strip() for c in row.split('|')]
        key = cells[key_col] if key_col < len(cells) else row
        if key not in seen:
            seen.add(key)
            result.append(row)
    return result


def merge_entities(kb_id, dry_run=False):
    """执行跨文档同名实体合并。"""
    wr.load_config()
    wr.mcp_init()
    wr.KB = kb_id

    # 1. Get all pages
    all_pages = []
    page = 1
    while True:
        r = wr.tool_call('list_wiki_pages', {"kb_id": kb_id, "page": page, "page_size": 100})
        data = r.get('pages') or r.get('data') or []
        if not data:
            break
        all_pages.extend(data)
        if len(data) < 100:
            break
        page += 1

    # 2. Get all docs for name lookup
    all_docs = {}
    dp = 1
    while True:
        r = wr.tool_call('list_documents', {"kb_id": kb_id, "page": dp, "page_size": 20})
        data = r.get('data', [])
        if not data:
            break
        for d in data:
            all_docs[d['id']] = d.get('file_name', d.get('title', '?'))
        if len(data) < 20:
            break
        dp += 1

    # 3. Filter entity pages (entity, business_ontology, rule_ontology)
    entity_pages = [p for p in all_pages 
                    if p.get('page_type') in ('entity', 'business_ontology', 'rule_ontology')]
    print(f"全库实体页: {len(entity_pages)}")

    # 4. Group by title
    by_title = defaultdict(list)
    for p in entity_pages:
        by_title[p.get('title', '')].append(p)

    # 5. Find duplicates
    dups = {t: ps for t, ps in by_title.items() if len(ps) > 1}
    print(f"同名实体组: {len(dups)}")

    if dry_run:
        print(f"\n[DRY RUN] 以下 {len(dups)} 组将合并:")
        for title, pages in sorted(dups.items()):
            slugs = [p['slug'] for p in pages]
            refs = []
            for p in pages:
                refs.extend(p.get('source_refs', []) or [])
            print(f"  {title}: {len(slugs)}页 → 保留 {slugs[0]}, 合并 {slugs[1:]}")
            print(f"    source_refs (去重前): {len(set(refs))} 个")
        return

    # 6. Merge each group
    merged = 0
    errors = 0
    skipped = 0

    for title, pages in sorted(dups.items()):
        # Sort by content length (longest first = main page)
        pages.sort(key=lambda p: len(p.get('content', '') or ''), reverse=True)
        main = pages[0]
        dups_to_delete = pages[1:]

        main_slug = main['slug']
        main_content = main.get('content', '') or ''
        main_title = main.get('title', '') or ''
        main_type = main.get('page_type', 'entity')
        main_status = main.get('status', '') or 'published'
        main_fids = list(dict.fromkeys(main.get('folder_ids', []) or []))

        # Collect all source_refs (deduplicate)
        all_refs = []
        for p in pages:
            for r in p.get('source_refs', []) or []:
                if r not in all_refs:
                    all_refs.append(r)

        # Collect all folder_ids
        all_fids = list(main_fids)
        for p in dups_to_delete:
            for f in (p.get('folder_ids', []) or []):
                if f not in all_fids:
                    all_fids.append(f)

        # === MERGE CONTENT ===
        # Read all pages' content and extract tables
        all_rel_entities = []
        all_key_rules = []
        all_text_refs = []
        all_source_names = []

        all_content = [main_content]
        for p in dups_to_delete:
            r = wr.tool_call('wiki_read_page', {"kb_id": kb_id, "slug": p['slug']})
            if 'error' not in r:
                all_content.append(r.get('content', '') or '')
            else:
                # Page already deleted or not accessible
                pass

        for content in all_content:
            # Extract 关联实体 table
            rel_rows = extract_table(content, '关联实体')
            all_rel_entities.extend(rel_rows)

            # Extract 关键规则 table
            rule_rows = extract_table(content, '关键规则')
            all_key_rules.extend(rule_rows)

            # Extract 原文关联
            text_refs = extract_text_refs(content, '原文关联')
            all_text_refs.extend(text_refs)

        # Deduplicate tables
        # 关联实体: dedup by entity slug (column 1 in the table)
        uniq_rel = deduplicate_rows(all_rel_entities, key_col=1)
        # Sort by entity slug for consistency
        uniq_rel.sort()

        # 关键规则: dedup by rule name (column 1)
        uniq_rules = deduplicate_rows(all_key_rules, key_col=1)
        uniq_rules.sort()

        # 原文关联: dedup by slug
        uniq_text = list(dict.fromkeys(all_text_refs))

        # === BUILD NEW CONTENT ===
        # Extract the header and 基本信息 section from main content
        header_match = re.match(r'(# .*?)(?=\n## 基本信息)', main_content, re.DOTALL)
        basic_info_match = re.search(r'(## 基本信息\n\n\| 字段 \| 内容 \|.*?)(?=\n## )', main_content, re.DOTALL)

        new_header = header_match.group(1) if header_match else f'# {main_title}'
        new_basic_info = basic_info_match.group(1) if basic_info_match else ''

        # Update the 来源制度 line in 基本信息（按文档名去重）
        doc_names = list(dict.fromkeys(all_docs.get(r, r[:8]) for r in all_refs))
        new_source_line = '；'.join(f'《{n}》' for n in doc_names)
        new_basic_info = re.sub(
            r'\| 来源制度 \| [^|]+ \|',
            f'| 来源制度 | {new_source_line} |',
            new_basic_info
        )

        # Build 关联实体 table
        rel_table = ''
        if uniq_rel:
            rel_table = '| 关联实体 | 关系类型 | 关系说明 | 来源 |\n' + '|---|---|---|---|\n'
            rel_table += '\n'.join(uniq_rel)

        # Build 关键规则 table
        rules_table = ''
        if uniq_rules:
            rules_table = '| 规则类型 | 内容 | 来源 |\n' + '|---|---|---|\n'
            rules_table += '\n'.join(uniq_rules)

        # Build 原文关联
        text_refs_section = ''
        if uniq_text:
            text_refs_section = '\n'.join(f'- [[{ref}]]' for ref in uniq_text)

        # Assemble new content
        new_content = f"{new_header}\n\n{new_basic_info}\n\n"
        if rules_table:
            new_content += f"## 关键规则\n\n{rules_table}\n\n"
        if rel_table:
            new_content += f"## 关联实体\n\n{rel_table}\n\n"
        else:
            new_content += "## 关联实体\n\n（暂无关联实体）\n\n"

        # Preserve the rest of the content (可回答问题, etc.)
        rest = re.search(r'(## 可回答问题.*?)$', main_content, re.DOTALL)
        if rest:
            new_content += rest.group(1)
        else:
            # Try to find 原文关联 and 可回答问题
            for section in ['原文关联', '可回答问题']:
                m = re.search(rf'(## {section}.*?)$', main_content, re.DOTALL)
                if m:
                    new_content += m.group(1) + '\n\n'
            # Also try to find 可回答问题
            m = re.search(r'(## 可回答问题.*?)$', main_content, re.DOTALL)
            if m:
                new_content += m.group(1)

        # Add 原文关联 section
        if text_refs_section:
            new_content += f"\n## 原文关联\n\n{text_refs_section}\n\n"

        # Add 可回答问题 section (from main page)
        qa_match = re.search(r'(## 可回答问题\n\n.*?)$', main_content, re.DOTALL)
        if qa_match:
            new_content += qa_match.group(1)

        # === UPDATE MAIN PAGE ===
        update_args = {
            "kb_id": kb_id,
            "slug": main_slug,
            "title": main_title,
            "content": new_content,
            "source_refs": all_refs,
            "folder_ids": all_fids,
            "folder_id": all_fids[0] if all_fids else main.get('folder_id', ''),
            "status": main_status,
            "page_type": main_type,
        }

        r = wr.tool_call('update_wiki_page', update_args)
        if r.get('isError') or 'error' in r:
            print(f"  [ERR] 更新 {main_slug}: {str(r)[:100]}")
            errors += 1
            continue

        # === DELETE DUPLICATE PAGES ===
        for p in dups_to_delete:
            slug = p['slug']
            if slug == main_slug:
                continue
            r = wr.tool_call('delete_wiki_page', {"kb_id": kb_id, "slug": slug})
            if 'error' in r:
                print(f"  [ERR] 删除 {slug}: {str(r['error'])[:80]}")
                errors += 1
            else:
                merged += 1
                print(f"  ✅ {title}: {slug} → {main_slug} ({len(all_refs)}来源, {len(all_fids)}目录, "
                      f"关联实体={len(uniq_rel)}, 关键规则={len(uniq_rules)}, 原文关联={len(uniq_text)})")

    print(f"\n=== 合并完成 ===")
    print(f"合并: {merged} 页")
    print(f"错误: {errors} 页")


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description='跨文档同名实体合并')
    ap.add_argument('--kb', default=None, help='知识库 id（默认用 wr.KB）')
    ap.add_argument('--dry-run', action='store_true', help='仅预览，不执行合并')
    args = ap.parse_args()
    merge_entities(args.kb or '349f7223-2a8a-4b9e-ae6b-95565fd93d06', dry_run=args.dry_run)