#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""反向条目信息升级 v2：反向行（说明列=反向关联/实体关系）复用来源实体正向行的说明+来源
反向行格式：| [[src|名]] | <类型> | 反向关联 | 实体关系 |
→ 从 src 页关联实体表找 target=当前页 的正向行，回填 关系说明 和 来源
→ | [[src|名]] | 反向关联 | <真实说明> | <《文件》章节> |
"""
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

REL_TABLE_RE = re.compile(r'## 关联实体\n+(\|[^\n]*\n\|[-| ]+\n)(.*?)(?=\n## |\Z)', re.S)
# 行：| [[slug|名]] | 类型 | 说明 | 来源 |
ROW_RE = re.compile(r'^\| \[\[([^\]|]+)\|([^\]]+)\]\] \| ([^|]+) \| ([^|]*) \| ([^|]*) \|')

# 1. 解析每页正向关系（排除反向行）：src -> {target_slug: (desc, src_text)}
fwd = {}
for slug, p in ents.items():
    content = p.get('content') or ''
    m = REL_TABLE_RE.search(content)
    if not m:
        continue
    rels = {}
    for line in m.group(2).strip().split('\n'):
        mm = ROW_RE.match(line)
        if not mm:
            continue
        tslug, tname, rtype, desc, srctxt = mm.groups()
        if desc.strip() in ('反向关联', '实体关系') and srctxt.strip() in ('-', '实体关系', ''):
            continue  # 跳过反向行
        rels[tslug] = (desc.strip(), srctxt.strip())
    if rels:
        fwd[slug] = rels
print(f'有正向关系的实体: {len(fwd)}')

# 2. 升级反向行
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
stayed = 0
for slug, p in ents.items():
    content = p.get('content') or ''
    m = REL_TABLE_RE.search(content)
    if not m:
        continue
    new_block = []
    changed = False
    for line in m.group(2).strip().split('\n'):
        mm = ROW_RE.match(line)
        if not mm:
            new_block.append(line)
            continue
        tslug, tname, rtype, desc, srctxt = mm.groups()
        is_back = (desc.strip() in ('反向关联', '实体关系')) or (rtype.strip() == '反向关联')
        if not is_back:
            new_block.append(line)
            continue
        # 反向行：从来源实体 fwd[tslug] 找指向当前页的正向行
        src_fwd = fwd.get(tslug, {})
        fwd_info = src_fwd.get(slug)
        if fwd_info:
            f_desc, f_src = fwd_info
            new_line = '| [[%s|%s]] | 反向关联 | %s | %s |' % (tslug, tname, f_desc, f_src)
            new_block.append(new_line)
            changed = True
            fixed += 1
        else:
            new_block.append(line)
            stayed += 1
    if changed:
        new_content = content[:m.start(2)] + '\n'.join(new_block) + content[m.end(2):]
        ok, u = update_page(slug, new_content)
        if not ok:
            print(f'  ❌ {slug}: {str(u)[:100]}')
        else:
            ents[slug]['content'] = new_content

print(f'升级: {fixed} 条反向行 (找不到来源正向行保留 {stayed})')
