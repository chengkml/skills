#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""存量实体页合并：把"## 反向关联"区块合并进"## 关联实体"表，删除独立反向区块
（2026-08-16 用户确认：关联/反向合并一个表更好）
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

# 解析"关联实体"表：返回 (表头长度, 表体文本, 结束位置)
REL_TABLE_RE = re.compile(r'(## 关联实体\n+\|[^\n]*\n\|[-| ]+\n)(.*?)(?=\n## |\Z)', re.S)
BACK_SECTION_RE = re.compile(r'\n## 反向关联\n+(\|[^\n]*\n\|[-| ]+\n)(.*?)(?=\n## |\Z)', re.S)

merged_pages = 0
total_rows = 0
for slug, p in ents.items():
    content = p.get('content') or ''
    m_back = BACK_SECTION_RE.search(content)
    if not m_back:
        continue  # 无反向区块
    back_rows = m_back.group(2).strip().split('\n')
    # 提取反向行（跳过表头）
    back_entries = [r_ for r_ in back_rows if r_.strip().startswith('|') and not re.match(r'\|[-| ]+\|', r_.strip())]
    if not back_entries:
        continue

    m_rel = REL_TABLE_RE.search(content)
    if m_rel:
        # 有关联实体表：把反向行追加进表体
        new_content = content[:m_rel.end(2)] + '\n' + '\n'.join(back_entries) + content[m_rel.end(2):]
    else:
        # 无关联实体表：新建表
        table = '## 关联实体\n\n| 关联实体 | 关系类型 | 关系说明 | 来源 |\n|---|---|---|---|\n' + '\n'.join(back_entries) + '\n'
        new_content = content[:m_back.start()] + '\n\n' + table + content[m_back.end():]
        new_content = new_content.replace('\n\n\n\n', '\n\n')

    # 删除反向区块（注意：追加后反向区块位置变了，重新定位）
    m_back2 = BACK_SECTION_RE.search(new_content)
    if m_back2:
        new_content = new_content[:m_back2.start()] + new_content[m_back2.end():]

    # 清理可能的多余空行
    new_content = re.sub(r'\n{3,}', '\n\n', new_content)

    ok, u = update_page(slug, new_content)
    if not ok:
        print(f'  ❌ {slug}: {str(u)[:100]}')
    else:
        merged_pages += 1
        total_rows += len(back_entries)
        ents[slug]['content'] = new_content

print(f'合并: {merged_pages} 页, 移动 {total_rows} 条反向条目')
