#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全库扫同名不同本体的实体对（title 相同但 slug 不同）"""
import sys, json, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weknora_rpc as wr
import entity_registry as er
from slugger import canonicalize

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
ents = [p for p in pages if er.SLUG_RE.match(p.get('slug') or '') and not p.get('deleted_at')]

# 按 canonical title 分组
from collections import defaultdict
groups = defaultdict(list)
for p in ents:
    cname = canonicalize(p.get('title') or '')
    groups[cname].append(p)

print(f'实体页: {len(ents)}, 唯一 canonical: {len(groups)}\n')
print('=== 同名但多页（疑似重复）===')
dups = 0
for cname, plist in sorted(groups.items(), key=lambda x: -len(x[1])):
    if len(plist) > 1:
        dups += 1
        titles = set(p.get('title') for p in plist)
        print(f'[{len(plist)}] {cname} (titles={titles})')
        for p in plist:
            # 本体
            m = re.search(r'\*\*(.+?)\*\*　', p.get('content') or '')
            ont = m.group(1) if m else '?'
            print(f'    {p["slug"][:40]} | 本体={ont} | srcs={len(p.get("source_refs") or [])} | folders={len(p.get("folder_ids") or [])}')
print(f'\n同名重复组: {dups}')
