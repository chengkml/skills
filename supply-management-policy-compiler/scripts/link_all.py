#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""双向链接（双标识业务 slug 版，2026-08-13 替代旧 link_all.py）。
Usage: python link_all.py <workdir> <kid> <file_name> <family_cn> <version_cn>
       <version_dir> <entity_dir> <ls_dir> <kw_dir> [related_summary_slugs...]
# 实体/长句/关键词/摘要 slug 用 slugger.business_slug 生成（与建页一致），slug 走 md5（2026-08-19 起无 pypinyin 依赖），直接 python3 运行。
注意：旧版（md5 slug）不兼容双标识方案，勿再用。"""
import hashlib, json, os, sys, time, re

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weknora_rpc as wr
from slugger import business_slug

KB = wr.load_kb()
WORK = sys.argv[1]
KID = sys.argv[2]
FILE = sys.argv[3]
FAMILY_CN = sys.argv[4]
VERSION_CN = sys.argv[5]
VERSION_DIR = sys.argv[6]
ENTITY_DIR = sys.argv[7]
LS_DIR = sys.argv[8]
KW_DIR = sys.argv[9]
RELATED = sys.argv[10:]  # lineage-related summary slugs

wr.load_config(); wr.KB = KB; wr.mcp_init()
SUMMARY_SLUG = f'summary/{hashlib.md5(KID.encode()).hexdigest()}'

cands = json.load(open(os.path.join(WORK, '02_candidates.json'), encoding='utf-8'))
kept = [c for c in cands if c['keep']]
kws = json.load(open(os.path.join(WORK, '04_keywords.json'), encoding='utf-8'))
ents = json.load(open(os.path.join(WORK, '05_entities.json'), encoding='utf-8'))
kws = [k for k in kws if re.fullmatch(r'[-—|]+', k['word']) is None]

pages, page = [], 1
while True:
    r = wr.tool_call('list_wiki_pages', {"kb_id": KB, "page": page, "page_size": 100})
    ps = r.get('pages') or []
    pages.extend(ps)
    if len(ps) < 100:
        break
    page += 1
by_slug = {p['slug']: p for p in pages}
print('pages loaded:', len(pages))

def upd(slug, content, folder_id, source_refs):
    args = {"kb_id": KB, "slug": slug, "content": content}
    if folder_id:
        args['folder_id'] = folder_id
    if source_refs:
        args['source_refs'] = source_refs
    return wr.tool_call('update_wiki_page', args)

# 1. 实体卡追加 **所属文档**
ok = 0
for (cat, name, desc, src, rules, rel) in ents['business']:
    slug = business_slug(FAMILY_CN, VERSION_CN, 'entity-b', src, '', name)
    pg = by_slug.get(slug)
    if not pg:
        print('MISS entity:', slug); continue
    content = pg.get('content', '')
    if '**所属文档**' not in content:
        content = content.rstrip() + f'\n\n**所属文档**：[[{SUMMARY_SLUG}|文档摘要]]\n'
        r = upd(slug, content, pg.get('folder_id') or ENTITY_DIR, pg.get('source_refs') or [KID])
        if 'error' in r or r.get('isError'):
            print('FAIL b', slug, str(r)[:120])
        else:
            ok += 1
    time.sleep(0.08)
for (no, topic, *_) in ents['rules']:
    slug = business_slug(FAMILY_CN, VERSION_CN, 'entity-r', topic=f'RO{no}-{topic}')
    pg = by_slug.get(slug)
    if not pg:
        print('MISS r:', slug); continue
    content = pg.get('content', '')
    if '**所属文档**' not in content:
        content = content.rstrip() + f'\n\n**所属文档**：[[{SUMMARY_SLUG}|文档摘要]]\n'
        r = upd(slug, content, pg.get('folder_id') or ENTITY_DIR, pg.get('source_refs') or [KID])
        if 'error' in r or r.get('isError'):
            print('FAIL r', slug, str(r)[:120])
        else:
            ok += 1
    time.sleep(0.08)
print('实体卡反向链接:', ok)

# 2. 血缘关联文档摘要追加 **关联文档**（互链）
ok2 = 0
for rel_slug in RELATED:
    pg = by_slug.get(rel_slug)
    if not pg:
        print('MISS rel:', rel_slug); continue
    content = pg.get('content', '')
    my_link = f'[[{SUMMARY_SLUG}|{FILE}]]'
    if '**关联文档**' in content:
        if my_link not in content:
            content = content.replace('**关联文档**', f'**关联文档**\n- {my_link}')
            r = upd(rel_slug, content, pg.get('folder_id'), pg.get('source_refs'))
            if 'error' not in r and not r.get('isError'):
                ok2 += 1
            time.sleep(0.1)
    else:
        content = content.rstrip() + f'\n\n**关联文档**\n- {my_link}\n'
        r = upd(rel_slug, content, pg.get('folder_id'), pg.get('source_refs'))
        if 'error' not in r and not r.get('isError'):
            ok2 += 1
        time.sleep(0.1)
print('血缘反向链接:', ok2)

# 3. 长句页追加相关关键词链接（按词命中）
ok3 = 0
kw_slug_of = {}
for k in kws:
    kw_slug_of[k['word']] = business_slug(FAMILY_CN, VERSION_CN, 'kw', topic=k['word'])
for idx, c in enumerate(kept):
    ls_slug = business_slug(FAMILY_CN, VERSION_CN, 'ls', seq=idx + 1)
    pg = by_slug.get(ls_slug)
    if not pg:
        print('MISS ls:', ls_slug); continue
    content = pg.get('content', '')
    if '**相关关键词**' in content:
        continue
    hits = [w for w in kw_slug_of if w in c['text']]
    if hits:
        links = '\n'.join(f'- [[{kw_slug_of[w]}|{w}]]' for w in hits)
        content = content.rstrip() + f'\n\n**相关关键词**\n{links}\n'
        r = upd(ls_slug, content, pg.get('folder_id') or LS_DIR, pg.get('source_refs') or [KID])
        if 'error' not in r and not r.get('isError'):
            ok3 += 1
    time.sleep(0.08)
print('长句关键词链接:', ok3)

# 4. 关键词页追加被引用长句
ok4 = 0
ls_slug_of = [business_slug(FAMILY_CN, VERSION_CN, 'ls', seq=i + 1) for i in range(len(kept))]
for k in kws:
    kw_slug = kw_slug_of[k['word']]
    pg = by_slug.get(kw_slug)
    if not pg:
        print('MISS kw:', kw_slug); continue
    content = pg.get('content', '')
    if '**被引用**' in content and '（双向引用步骤追加）' not in content:
        continue
    refs = []
    for i, c in enumerate(kept):
        if k['word'] in c['text']:
            refs.append(i)
    if refs:
        links = '\n'.join(f'- [[{ls_slug_of[i]}|{kept[i]["text"][:25]}]]' for i in refs[:15])
        content = content.replace('- （双向引用步骤追加）', links) if '（双向引用步骤追加）' in content \
            else content.rstrip() + f'\n\n**被引用**（出现于以下长句原文）：\n{links}\n'
        r = upd(kw_slug, content, pg.get('folder_id') or KW_DIR, pg.get('source_refs'))
        if 'error' not in r and not r.get('isError'):
            ok4 += 1
    time.sleep(0.08)
print('关键词长句链接:', ok4)

print('DONE link_all')
