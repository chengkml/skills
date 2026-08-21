#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用双标识建页脚本（跨文档实体归一化 P1 版，2026-08-15）。

Usage: python rebuild_pages.py <workdir> <kid> <file_name> <family_cn> <version_cn>
       <version_dir> <entity_dir> <ls_dir> <kw_dir> [related_slugs...]
读取 workdir 下 02_candidates.json / 04_keywords.json / 05_entities.json，
按双标识 slug 建全部页面 + 摘要，然后 link_all + rebuild。

跨文档实体归一化（P1）：
- 业务/规则实体 slug 改为全局稳定（entity_slug，不含文档名）
- 建页前查实体注册表（entity_registry.py）：
    * canonical 命中 → 复用现有页（update：folder_ids += 本文档目录、
      source_refs += kid、来源制度追加、涉及文档链接追加）
    * 未命中 → 新建（写 page_metadata.entity_canonical）
- 长句/关键词/摘要仍 per-doc（slug 带文档标识，不合并）
"""
import hashlib
import json
import os
import sys
import time
import re

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weknora_rpc as wr
from slugger import business_slug, display_id, display_title, canonicalize, entity_slug
import entity_registry as er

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
RELATED = sys.argv[10:] if len(sys.argv) > 10 else []

wr.load_config(); wr.KB = KB; wr.mcp_init()

cands = json.load(open(os.path.join(WORK, '02_candidates.json'), encoding='utf-8'))
kept = [c for c in cands if c['keep']]
kws = json.load(open(os.path.join(WORK, '04_keywords.json'), encoding='utf-8'))
ents = json.load(open(os.path.join(WORK, '05_entities.json'), encoding='utf-8'))
kws = [k for k in kws if re.fullmatch(r'[-—|]+', k['word']) is None]

# ---- 实体注册表（复用优先判定）----
REG_PATH = os.path.join(WORK, 'entity_registry.json')
if os.path.exists(REG_PATH):
    registry = er.load_registry(REG_PATH)
    print(f'注册表: 从缓存加载 {len(registry)} 实体')
else:
    registry = er.build_registry(wr, KB, verbose=True)
    er.save_registry(registry, REG_PATH)
    print(f'注册表: 新建 {len(registry)} 实体')

results = {'created': 0, 'merged': 0, 'failed': []}

def create_if_missing(slug, title, content, folder_id, page_type='entity', summary='', source_refs=None):
    r = wr.create_page(slug, title, content, folder_id, page_type=page_type,
                       summary=summary, source_refs=source_refs)
    if 'error' not in r and not r.get('isError') and r.get('success', True):
        return r
    rr = wr.read_page(slug)
    if 'error' not in rr:
        return rr
    time.sleep(2)
    r = wr.create_page(slug, title, content, folder_id, page_type=page_type,
                       summary=summary, source_refs=source_refs)
    if 'error' not in r and not r.get('isError') and r.get('success', True):
        return r
    return {'error': 'create failed', 'resp': str(r)[:200]}


# ---- 关系谓词中文映射（2026-08-17 用户定义，26 类）----
PREDICATE_CN = {
    'is_a': '分类关系', 'has_child': '子类关系', 'has_component': '组成关系',
    'hasRule': '规则绑定', 'based_on': '引用依据', 'references': '引用关系',
    'governs': '适用治理', 'excludes': '排除关系', 'redirects_to': '重定向关系',
    'before': '流程前置', 'after': '流程后置', 'depends_on': '依赖关系',
    'triggers': '触发关系', 'convert_to': '转化关系', 'similar_to': '相似关系',
    'differs_from': '差异关系', 'opposite_of': '相反关系', 'supersedes': '替代废止',
    'overrides': '优先适用', 'explains': '解释权', 'manages': '管理职责',
    'reviews': '审核职责', 'supervises': '监督职责', 'evidence_for': '证据关系',
    'violates': '违规关系', 'specializes': '细化关系',
}
def pred_cn(p):
    """谓词 → 中文展示名；已是中文或未知则原样返回。"""
    if not p: return 'governs'
    return PREDICATE_CN.get(p, p)

def rel_slug_lookup(rel_name, cat):
    """按名称反查注册表 slug（rel 是纯名称）。未命中按同本体猜 slug。"""
    rel_slug = ''
    rel_cname = canonicalize(rel_name)
    for _slug, _info in registry.items():
        if canonicalize(_info.get('title') or '') == rel_cname:
            rel_slug = _info.get('slug') or _slug
            break
    if not rel_slug:
        rel_slug = entity_slug(cat, rel_cname)
    return rel_slug

def create_entity_merged(cat, name, desc, src, rules, rel, is_rule=False, no='', topic='', obj='', details=None, rels=None):
    """实体建页：注册表命中 → 合并（update）；未命中 → 新建。

    - 业务实体: (cat, name, desc, src, rules, rel)
    - 规则实体: is_rule=True, (no, topic, desc, obj, details)
    canonical 确定性编码在 slug 的 md5 前缀（不依赖 page_metadata，网关不转发）。
    """
    if is_rule:
        cname = canonicalize(topic)
        ontology = f'RO{no}'
        slug = entity_slug(ontology, cname)
        hit = er.lookup(registry, topic, ontology)
    else:
        cname = canonicalize(name)
        ontology = cat
        slug = entity_slug(ontology, cname)
        hit = er.lookup(registry, name, ontology)

    # ---- 合并模式（注册表命中同一 slug）----
    if hit:
        # 已有页面：folder_ids/source_refs 追加本文件，内容追加来源行
        new_fids = list(dict.fromkeys((hit.get('folder_ids') or []) + [ENTITY_DIR]))
        new_refs = list(dict.fromkeys((hit.get('source_refs') or []) + [KID]))
        old_content = hit.get('content') or ''
        extra = f'\n\n**来源制度补充**：《{FILE}》{src if not is_rule else ""}'
        extra += f'\n**涉及文档**：[[{business_slug(FAMILY_CN, VERSION_CN, "summary")}|{FILE}]]\n'
        new_content = old_content + extra
        args = {'kb_id': KB, 'slug': hit['slug'], 'content': new_content,
                'folder_id': new_fids[0], 'folder_ids': new_fids,
                'source_refs': new_refs}
        r = wr.tool_call('update_wiki_page', args)
        if r.get('isError') or 'error' in r:
            results['failed'].append((('r' if is_rule else 'b'), slug, str(r)[:150]))
        else:
            results['merged'] += 1
            print(f'  🔀 合并 {name}: {hit["slug"]} += folder/source/{KID}')
        # 更新注册表缓存（后续实体可复用）
        hit['folder_ids'] = new_fids
        hit['source_refs'] = new_refs
        hit['content'] = new_content
        return

    # ---- 新建模式 ----
    # 同义词主名归一（P2）：实体是同义词别名时用主名 slug 建页，保证全库主名唯一
    main_name = er.SYNONYMS.get(cname)
    if main_name:
        cname = canonicalize(main_name)
        slug = entity_slug(ontology, cname)
    if is_rule:
        rows = '\n'.join(f'| {o} | {c} | 《{FILE}》{s} |' for o, c, s in details)
        content = f"""# {topic}

**RO-{no}**　{desc}

## 基本信息

| 字段 | 内容 |
|---|---|
| 规则类别 | RO-{no} |
| 适用对象 | {obj} |
| 来源制度 | 《{FILE}》 |

## 规则明细

| 规则对象 | 规则内容 | 来源 |
|---|---|---|
{rows}

## 可回答问题

- {topic}的判断口径是什么？
- 哪些采购对象适用{topic}？
- {topic}的制度依据来自哪里？
"""
        title = topic
        summ = desc
    else:
        # ---- 关联实体：rels 多值（2026-08-17 新规）或 旧式 rel 单值 ----
        # rels 结构：[(object, predicate, rel_desc, rel_src, rel_id), ...]
        rel_rows = ''
        if isinstance(rels, list) and rels:
            rel_rows = '\n'.join(
                f'| [[{rel_slug_lookup(o, cat)}|{o}]] | {pred_cn(p)} | {d} | 《{FILE}》{s} | {i} |'
                for o, p, d, s, i in rels
            )
        else:
            rel_slug = rel_slug_lookup(rel, cat) if rel else ''
            if rel:
                rel_rows = f'| [[{rel_slug}|{rel}]] | 适用治理 | {desc} | 《{FILE}》{src} | |'
        rel_header = '| 关联实体 | 关系类型 | 关系说明 | 来源 | 关系ID |\n|---|---|---|---|---|'
        content = f"""# {name}

**{cat}**　{desc}

## 基本信息

| 字段 | 内容 |
|---|---|
| 所属本体 | {cat} > {name} |
| 来源制度 | 《{FILE}》{src} |

## 关键规则

| 规则类型 | 内容 | 来源 |
|---|---|---|
| （由 rebuild_key_rules.py 填充：规则对象==本实体的规则实体明细） | | |

## 关联实体

{rel_header}
{rel_rows}

## 可回答问题

- {name}的制度定义是什么？
- {name}受哪些规则约束？
- {name}与哪些实体存在制度关系？
"""
        title = name
        summ = desc

    r = create_if_missing(slug, title, content, ENTITY_DIR, page_type='entity',
                          summary=summ, source_refs=[KID])
    if 'error' in r:
        results['failed'].append((('r' if is_rule else 'b'), slug, str(r)[:150]))
    else:
        results['created'] += 1
        # 注册表登记（canonical 编码在 slug，直接按 md5 前缀登记）
        registry[slug.split('-')[-1]] = {'page_id': r.get('id', ''), 'slug': slug, 'title': title,
                                         'kind': ('r' if is_rule else 'b'),
                                         'folder_id': ENTITY_DIR, 'folder_ids': [ENTITY_DIR],
                                         'source_refs': [KID], 'content': content}
        # 双向链接：关联实体已存在则给它补反向条目（仅业务实体，合并进"关联实体"表）
        # 反向行复用当前实体的真实关系说明+来源（不写占位符）
        if not is_rule:
            # 收集反向目标：(目标slug, 谓词中文, 说明, 来源, 关系ID)
            back_targets = []
            if isinstance(rels, list) and rels:
                for o, p, d, s, i in rels:
                    _rs = rel_slug_lookup(o, cat)
                    back_targets.append((_rs, pred_cn(p), d, s, i))
            elif rel:
                _rs = rel_slug_lookup(rel, cat)
                back_targets.append((_rs, '适用治理', desc, src, ''))
            for _rs, _pred, _desc, _src, _rid in back_targets:
                if not _rs or _rs == slug:
                    continue
                _t = registry.get(_rs.split('-')[-1])
                if _t:
                    _tc = _t.get('content') or ''
                    if ('[[' + slug + '|') not in _tc:
                        _row = '| [[%s|%s]] | %s | %s | 《%s》%s | %s |' % (slug, name, _pred, _desc, FILE, _src, _rid)
                        # 追加进"关联实体"表末尾（找不到表则新建表）
                        _m = re.search(r'(## 关联实体\n+\|[^\n]*\n\|[-| ]+\n)(.*?)(?=\n## |\Z)', _tc, re.S)
                        if _m:
                            _tc = _tc[:_m.end(2)] + '\n' + _row + _tc[_m.end(2):]
                        else:
                            _tc = _tc.rstrip() + '\n\n## 关联实体\n\n| 关联实体 | 关系类型 | 关系说明 | 来源 | 关系ID |\n|---|---|---|---|---|\n' + _row + '\n'
                        _u = wr.tool_call('update_wiki_page', {'kb_id': KB, 'slug': _t['slug'],
                            'title': _t.get('title'), 'content': _tc,
                            'folder_id': _t.get('folder_id'),
                            'folder_ids': _t.get('folder_ids') or [_t.get('folder_id')],
                            'source_refs': _t.get('source_refs') or [],
                            'aliases': _t.get('aliases') or []})
                        if not _u.get('isError'):
                            _t['content'] = _tc
                            print(f'    ↪ 反向链接 {name} -> {_t.get("title","")} ({_pred})')
        print(f'  ✨ 新建 {name} ({slug})')
    time.sleep(0.1)


# 长句
for idx, c in enumerate(kept):
    slug = f'longsentence/{hashlib.md5(KID.encode()).hexdigest()[:10]}-{hashlib.md5(c["text"].encode()).hexdigest()[:8]}'
    title = c['text'][:38]
    content = f"📌 **业务标识**：{display_id(FAMILY_CN, VERSION_CN, 'ls', seq=idx+1)}\n\n{c['text']}\n"
    r = create_if_missing(slug, title, content, LS_DIR, page_type='original_sentence', summary='', source_refs=[KID])
    if 'error' in r: results['failed'].append(('ls', slug, str(r)[:150]))
    else: results['created'] += 1
    time.sleep(0.1)
print('长句:', results['created'])

# 关键词
for k in kws:
    word = k['word']
    slug = business_slug(FAMILY_CN, VERSION_CN, 'kw', topic=word)
    lines = [f"📌 **业务标识**：{display_id(FAMILY_CN, VERSION_CN, 'kw', topic=word)}\n",
             f'本关键词出现在该版本长句原文中 **{k["freq"]}** 次。', '', '相关长句原文示例：']
    for e in (k.get('examples') or [])[:2]:
        lines.append(f'- {e}')
    lines += ['', '**被引用**（出现于以下长句原文）：', '- （双向引用步骤追加）']
    r = create_if_missing(slug, word, '\n'.join(lines), KW_DIR, page_type='concept', summary='')
    if 'error' in r: results['failed'].append(('kw', slug, str(r)[:150]))
    else: results['created'] += 1
    time.sleep(0.1)
print('关键词:', results['created'])

# 业务实体（复用优先）
for ent in ents['business']:
    # 兼容新旧产物：新=6 元组 rels 列表；旧=6 元组 rel 字符串（governs 单关联）
    if isinstance(ent, (tuple, list)):
        cat, name, desc, src, rules = ent[0], ent[1], ent[2], ent[3], ent[4]
        rel = ent[5] if len(ent) > 5 else ''
        rels = rel if isinstance(rel, list) else None
    else:
        cat, name, desc, src, rules = ent.get('cat'), ent.get('name'), ent.get('desc'), ent.get('src'), ent.get('rules')
        rel = ent.get('rel', '')
        rels = rel if isinstance(rel, list) else None
    create_entity_merged(cat, name, desc, src, rules, rel if not isinstance(rel, list) else None,
                         is_rule=False, rels=rels)
print('业务实体: created=%d merged=%d' % (results['created'], results['merged']))

# 规则实体（复用优先）
for (no, topic, desc, obj, details) in ents['rules']:
    create_entity_merged(cat=None, name=None, src=None, rules=None, rel=None,
                         is_rule=True, no=no, topic=topic, desc=desc,
                         obj=obj, details=details)
print('规则实体: created=%d merged=%d' % (results['created'], results['merged']))

# 摘要（调用方提供 summary_content 文件或自动生成基础版）
summ_path = os.path.join(WORK, '05_summary.md')
if os.path.exists(summ_path):
    summary_content = open(summ_path, encoding='utf-8').read()
else:
    summary_content = f"""# {FILE}

## 基本信息

| 字段 | 内容 |
|---|---|
| 业务标识 | {display_id(FAMILY_CN, VERSION_CN, 'summary')} |
| 来源制度 | {FILE} |
"""
summary_slug = f'summary/{hashlib.md5(KID.encode()).hexdigest()}'
r = create_if_missing(summary_slug, display_title('summary', topic='', family_cn=FAMILY_CN, version_cn=VERSION_CN),
                      summary_content, VERSION_DIR, page_type='summary', summary='', source_refs=[KID])
if 'error' in r: results['failed'].append(('summary', summary_slug, str(r)[:200]))
else: results['created'] += 1
print('摘要:', results['created'])

print(f'\nTOTAL created: {results["created"]}, merged: {results["merged"]}, failed: {len(results["failed"])}')
for t, s, e in results['failed'][:20]:
    print('FAILED:', t, s, e)
json.dump(results, open(os.path.join(WORK, '05_create_results.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
er.save_registry(registry, REG_PATH)  # 更新注册表缓存
print('DONE rebuild_pages (P1 实体归一化版)')
