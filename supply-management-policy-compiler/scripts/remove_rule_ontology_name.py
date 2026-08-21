#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量移除 entity-r 页基本信息表中重复的"规则本体名称"行（2026-08-19 用户指令）。

规则实体基本信息表原为：
| 字段 | 内容 |
|---|---|
| 规则本体名称 | {category} |   ← 删除此行
| 规则类别 | {category} |
| 约束对象 | ... |
| 来源制度 | ... |

"规则本体名称"与"规则类别"内容重复，去掉前者。
"""

import re, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weknora_rpc as wr

KB = None


def fetch_all_pages(kb):
    pages, page = [], 1
    while True:
        r = wr.tool_call('list_wiki_pages', {'kb_id': kb, 'page': page, 'page_size': 100})
        ps = r.get('pages') or []
        pages.extend(ps)
        if len(ps) < 100:
            break
        page += 1
    return pages


def update_page(kb, p, new_content):
    args = {
        'kb_id': kb, 'slug': p.get('slug'), 'title': p.get('title'),
        'content': new_content,
        'folder_id': p.get('folder_id'),
        'folder_ids': p.get('folder_ids') or [p.get('folder_id')],
        'source_refs': p.get('source_refs') or [],
        'aliases': p.get('aliases') or [],
        'status': p.get('status') or 'published',
        'page_type': p.get('page_type') or p.get('slug', '').split('/')[0],
    }
    u = wr.tool_call('update_wiki_page', args)
    return not u.get('isError'), u


def main():
    global KB
    wr.load_config()
    KB = wr.KB
    if not KB:
        print('请在 config.yaml 中设置 weknora.kb_id')
        sys.exit(1)
    wr.mcp_init()

    pages = fetch_all_pages(KB)
    rule_pages = [p for p in pages
                  if p.get('slug', '').startswith('entity-r-')
                  and not p.get('deleted_at')]

    # 匹配 | 规则本体名称 | xxx |
    pattern = re.compile(r'^\| 规则本体名称 \| .*? \|\n?', re.MULTILINE)

    fixed = 0
    for p in rule_pages:
        c = p.get('content') or ''
        if '规则本体名称' not in c:
            continue
        new_c = pattern.sub('', c)
        if new_c == c:
            continue
        ok, u = update_page(KB, p, new_c)
        if not ok:
            print(f'  ❌ {p["slug"]}: {str(u)[:120]}')
        else:
            fixed += 1
            print(f'  ✓ {p["slug"]} ({p["title"]})')

    print(f'\n完成：修复 {fixed} 个规则实体页')


if __name__ == '__main__':
    main()