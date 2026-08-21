#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""双向链接修复 步骤2：反向补齐（修正解析：split 前先提取 [[slug|名]] 整块）"""
import sys, json, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weknora_rpc as wr
import entity_registry as er

wr.load_config()
KB = wr.load_kb()
wr.KB = KB
wr.mcp_init()

pages = []
pn = 1
while True:
    r = wr.tool_call('list_wiki_pages', {'kb_id': KB, 'page': pn, 'page_size': 100})
    batch = r.get('pages') or []
    if not batch:
        break
    pages.extend(batch)
    if len(batch) < 100:
        break
    pn += 1
ents = {p['slug']: p for p in pages if er.SLUG_RE.match(p.get('slug') or '') and not p.get('deleted_at')}
print(f'实体页: {len(ents)}')

ROW_RE = re.compile(r'\| \[\[([^\]|]+)\|([^\]]+)\]\] \| ([^|]+) \|')

# 解析每页正向关联
fwd = {}
for slug, p in ents.items():
    content = p.get('content') or ''
    m = re.search(r'## 关联实体\n+(\|[^\n]*\n\|[-| ]+\n)(.*?)(?=\n## |\Z)', content, re.S)
    if not m:
        continue
    rels = []
    for line in m.group(2).strip().split('\n'):
        mm = ROW_RE.search(line)
        if mm:
            rels.append((mm.group(1), mm.group(3).strip()))
    if rels:
        fwd[slug] = rels

print(f'正向关联实体: {len(fwd)}, 总关联: {sum(len(v) for v in fwd.values())}')

def update_page(slug, new_content):
    p = ents[slug]
    args = {
        'kb_id': KB, 'slug': slug, 'title': p.get('title'), 'content': new_content,
        'folder_id': p.get('folder_id'),
        'folder_ids': p.get('folder_ids') or [p.get('folder_id')],
        'source_refs': p.get('source_refs') or [],
        'aliases': p.get('aliases') or [],
    }
    u = wr.tool_call('update_wiki_page', args)
    return not u.get('isError'), u

fixed = 0
missing = 0
for src_slug, rels in fwd.items():
    for target_slug, rel_type in rels:
        if target_slug not in ents:
            missing += 1
            continue
        tp = ents[target_slug]
        content = tp.get('content') or ''
        if '[[%s|' % src_slug in content:
            continue  # 已存在（正向或反向）
        src_title = ents[src_slug].get('title', '')
        back_row = '| [[%s|%s]] | %s | 反向关联 | 实体关系 |' % (src_slug, src_title, rel_type)
        if '## 反向关联' in content:
            new_content = content.rstrip() + '\n' + back_row + '\n'
        else:
            new_content = content.rstrip() + '\n\n## 反向关联\n\n| 来源实体 | 关系类型 | 关系说明 | 来源 |\n|---|---|---|---|\n' + back_row + '\n'
        ok, u = update_page(target_slug, new_content)
        if not ok:
            print(f'  ❌ {target_slug}: {str(u)[:100]}')
        else:
            fixed += 1
            ents[target_slug]['content'] = new_content

print(f'反向链接补齐: {fixed} 条 (目标页缺失跳过 {missing})')
