#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""与其他制度的关系 + 制度血缘（跨文档）——单文件构建的步骤 6b

用法：
    python build_relations.py <target_kid> [--kb <kb_id>] [--max-depth 5]
输出（打印 + 保存 lineage_<kid前8>.json）：
    - explicit:  目标文档全文《XXX》明确引用（含库内匹配结果）
    - edges:     血缘有向图 {parent_kid: [child_kids]}
    - rel_type:  边关系类型 {'parent|child': based_on|specializes|supersedes}
    - sum_by_kid: 库内文档→摘要页 slug 映射

依赖：weknora_rpc.py（同目录），使用前 wr.KB 或 --kb 指定知识库。
规则细节见 references/relations.md（引用匹配/血缘BFS/去重）。
"""
import sys
import json
import re
import os
import collections
import argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weknora_rpc as wr


# ---------- 库内文档 + 摘要映射 ----------
def load_docs_kb():
    docs, page = [], 1
    while True:
        r = wr.list_docs(page=page, page_size=20)
        data = r.get('data') or []
        docs.extend(data)
        if len(data) < 20:
            break
        page += 1
    doc_by_kid = {d['id']: d['file_name'] for d in docs}
    kid_by_doc = {d['file_name']: d['id'] for d in docs}
    return doc_by_kid, kid_by_doc


def load_summaries(doc_by_kid, kid_by_doc):
    """全库 summary 页 → {kid: summary_slug}
    同名文档（多个 kid 同 file_name）每个都可能有自己的摘要页：
    用 title→slug 多值映射，逐个 kid 匹配自己的摘要。"""
    # 先按 kid 的 md5 前缀精确匹配（slug = summary/<md5(kid)[:16]>）
    import hashlib
    sum_by_kid = {}
    pages, page = [], 1
    while True:
        r = wr.tool_call('list_wiki_pages', {"kb_id": wr.KB, "page": page, "page_size": 100})
        ps = r.get('pages') or []
        pages.extend(ps)
        if len(ps) < 100:
            break
        page += 1
    # title → [summary_slugs]
    title_slugs = {}
    for p in pages:
        if p.get('slug', '').startswith('summary/') and not p.get('deleted_at'):
            t = p.get('title', '')
            if t.endswith(' - Summary'):
                t = t[:-9]
            title_slugs.setdefault(t, []).append(p['slug'])
    for kid, fname in doc_by_kid.items():
        # 精确：slug = summary/<md5(kid)[:16]>
        s = 'summary/' + hashlib.md5(kid.encode()).hexdigest()[:16]
        if s in title_slugs.get(fname, []):
            sum_by_kid[kid] = s
            continue
        # 容错：去空格匹配
        f2 = fname.replace(' ', '')
        hit = None
        for t, slugs in title_slugs.items():
            if t.replace(' ', '') == f2:
                # 同名多摘要：优先 slug 前缀与 kid md5 一致的
                for sl in slugs:
                    if sl.startswith('summary/' + hashlib.md5(kid.encode()).hexdigest()[:12]):
                        hit = sl
                        break
                if not hit:
                    hit = slugs[0]
                break
        if hit:
            sum_by_kid[kid] = hit
    return sum_by_kid


# ---------- 噪音/引用工具 ----------
def is_noise(fname):
    """噪音文档：修订说明/通知/一览表/清单/记录表/附件/xlsx"""
    f = fname.lower()
    if any(k in fname for k in ['修订说明', '通知', '一览表', '清单', '记录表', '主要修订']):
        return True
    if f.endswith(('.xlsx', '.xls')):
        return True
    if '附件' in fname:
        return True
    return False


def ref_core(name):
    n = name.replace('中国移动通信集团上海有限公司', '')
    n = n.replace('中国移动通信集团有限公司', '')
    n = n.replace('中国移动上海公司', '')
    n = n.replace('《', '').replace('》', '')
    n = re.sub(r'\.(docx|doc|pdf|xlsx|xls)$', '', n)
    return n.strip()


def is_group_ref(name):
    """引用是否指向集团（非上海）制度"""
    return ('集团有限公司' in name and '上海' not in name) or '集团公司' in name


def find_doc_by_ref(ref_name, doc_by_kid, exclude_kid=None):
    """引用名 → 库内文档 (kid, fname)｜None。主体一致性 + 核心词双向包含。
    exclude_kid: 排除目标文档自身（同名引用自匹配 bug，2026-08-13 f03/f04 实测）。"""
    core = ref_core(ref_name)
    if not core or len(core) < 4:
        return None
    g = is_group_ref(ref_name)
    for kid, fname in doc_by_kid.items():
        if exclude_kid and kid == exclude_kid:
            continue
        if is_noise(fname):
            continue
        fn = fname.replace('中国移动通信集团上海有限公司', '')
        fn = re.sub(r'\.(docx|doc|pdf|xlsx|xls)$', '', fn)
        if core and (core in fn or fn in core):
            if g and '集团有限公司' not in fname:
                return None
            return kid, fname
    return None


def extract_refs(text):
    refs = re.findall(r'《([^》]{4,60})》', text)
    seen, out = set(), []
    for name in refs:
        k = ref_core(name)
        if k and k not in seen:
            seen.add(k)
            out.append(name)
    return out


def fetch_full(kid):
    chunks = wr.fetch_all_chunks(kid)
    if not chunks:
        return ''
    return '\n'.join(wr.clean_chunk_text(c['content']) for c in chunks)


def same_core(kid_a_name, ref_name):
    """核心名相同（都是采购管理办法/细则）→ 旧版替代关系"""
    a = re.sub(r'\.(docx|doc|pdf|xlsx|xls)$', '', kid_a_name)
    a = a.replace('中国移动通信集团上海有限公司', '').strip()
    b = ref_name.replace('中国移动通信集团上海有限公司', '').replace('《', '').replace('》', '')
    return a == b or (a and b and (a in b or b in a))


def rel_type_of(kid_name, ref_name, full, target_kid, doc_by_kid):
    """判定边关系类型：supersedes（废止/同核心名）> based_on（依据）> specializes"""
    ctx = ''
    idx = full.find(f'《{ref_name}》')
    if idx >= 0:
        ctx = full[max(0, idx - 40): idx + 150]
    if same_core(doc_by_kid.get(kid_name, ''), ref_name) or '同时废止' in ctx or '废止' in ctx or '取代' in ctx or '替代' in ctx:
        return 'supersedes'
    if '依据' in ctx or '制定' in ctx or is_group_ref(ref_name) or ref_name.startswith('《中国移动通信集团'):
        return 'based_on'
    return 'specializes'



FAMILY_NOISE = ['修订说明', '主要修订情况', '一览表', '分层分级授权清单', '通知', '附件', '授权清单', '主要']


def family_core(fname):
    """家族核心名：去扩展名/编号前缀/版次/修饰词，并归一 实施细则/细则。"""
    fn = re.sub(r'\.(docx|doc|pdf|xlsx|xls)$', '', fname)
    fn = fn.replace('中国移动通信集团上海有限公司', '')
    # 去文号前缀（沪移供管部〔2025〕55号…/供管部〔2024〕29号…）
    fn = re.sub(r'^[^《]*?〔[^〕]*〕\s*', '', fn)
    fn = re.sub(r'^[^《]*?号\s*', '', fn)
    # 去《》包抄（通知类：关于修订《XXX》的通知 → 取 XXX）
    m = re.search(r'《([^》]+)》', fn)
    if m:
        fn = m.group(1)
    # 去编号前缀 A1 19 / A2 24.9 / A2 18年， / B1 18 / C9 18
    fn = re.sub(r'^[A-Z]\d+\s*[\d.]*\s*年?[，,]?\s*', '', fn)
    fn = re.sub(r'^(附件\d*[：.:]?)\s*', '', fn)
    fn = re.sub(r'[（(]V[\d.]+[)）]', '', fn)
    fn = re.sub(r'[\d.]+年?$', '', fn)
    # 去 修订说明/主要修订情况/一览表/通知/清单 等修饰词
    for nz in FAMILY_NOISE:
        fn = fn.replace(nz, '')
    fn = fn.strip(' ：《》')
    # 归一：实施细则 → 细则（采购决策管理实施细则 == 采购决策管理细则）
    fn = fn.replace('实施细则', '细则')
    return fn


def build_family(target_kid, doc_by_kid, edges, rel_type):
    """版本家族归并：按核心名 + supersedes 关系聚类，输出家族根目录名/版本/家族成员。"""
    target_name = doc_by_kid.get(target_kid, '')
    target_core = family_core(target_name)

    # 1) 核心名一致的文档（含 target 自身）
    members = {}
    for kid, fname in doc_by_kid.items():
        if is_noise(fname):
            continue
        core = family_core(fname)
        if core and core == target_core:
            members[kid] = {'file_name': fname, 'core': core, 'supersedes': [], 'superseded_by': []}
    # 2) supersedes 边补入（A 废止 B → 同家族，即使核心名不同）
    for a, bl in edges.items():
        for b in bl:
            if rel_type.get(a, {}).get(b) == 'supersedes':
                for k in (a, b):
                    if k in doc_by_kid and k not in members:
                        members[k] = {'file_name': doc_by_kid[k], 'core': family_core(doc_by_kid[k]),
                                      'supersedes': [], 'superseded_by': []}
    # 3) 填 supersedes 关系
    for a, bl in edges.items():
        for b in bl:
            if rel_type.get(a, {}).get(b) == 'supersedes' and a in members and b in members:
                members[a]['supersedes'].append(b)
                members[b]['superseded_by'].append(a)
    # 4) 输出家族根目录名（核心名，不带版本号）
    family_name = f'中国移动通信集团上海有限公司{target_core}' if target_core else target_name
    return {
        'family_name': family_name,
        'target_core': target_core,
        'target_version_hint': target_name,  # 版本号由调用方按 versioning.md 血缘规则推断
        'members': members,
    }


def build_relations(target_kid, max_depth=5):
    doc_by_kid, kid_by_doc = load_docs_kb()
    sum_by_kid = load_summaries(doc_by_kid, kid_by_doc)
    print(f"库文档 {len(doc_by_kid)} | 有摘要页 {len(sum_by_kid)}")

    full = fetch_full(target_kid)
    refs = extract_refs(full)

    # 1. 明确引用
    explicit = []
    for ref in refs:
        hit = find_doc_by_ref(ref, doc_by_kid, exclude_kid=target_kid)
        explicit.append({'ref': ref, 'kid': hit[0] if hit else None,
                         'fname': hit[1] if hit else None, 'group': is_group_ref(ref)})
        if hit:
            print(f'  明确引用 《{ref}》 -> {hit[1]}')
        else:
            print(f'  明确引用 《{ref}》 (库内无)')

    # 2. 血缘有向图
    edges, rel_type = {}, {}
    def add_edge(parent, child, rtype):
        edges.setdefault(parent, set()).add(child)
        rel_type[f'{parent}|{child}'] = rtype

    for item in explicit:
        if item['kid']:
            add_edge(target_kid, item['kid'],
                     rel_type_of(target_kid, item['ref'], full, target_kid, doc_by_kid))

    # 3. BFS 逐层扩展（最多 max_depth 层，防循环）
    visited = {target_kid}
    queue = collections.deque([(target_kid, 0)])
    while queue:
        kid, depth = queue.popleft()
        if depth >= max_depth:
            continue
        try:
            ftext = fetch_full(kid)
            krefs = extract_refs(ftext)
        except Exception:
            krefs = []
        for ref in krefs:
            hit = find_doc_by_ref(ref, doc_by_kid, exclude_kid=target_kid)
            if not hit:
                continue
            nk, nf = hit
            if nk == target_kid or nk in visited:
                continue
            if kid == target_kid and nk in edges.get(target_kid, set()):
                visited.add(nk)
                queue.append((nk, depth + 1))
                continue
            add_edge(kid, nk, rel_type_of(kid, ref, ftext, target_kid, doc_by_kid))
            visited.add(nk)
            queue.append((nk, depth + 1))
            print(f'  L{depth+1}: {doc_by_kid[kid][:24]} → {nf[:30]}')

    # 4. 输出
    def dlink(kid):
        s = sum_by_kid.get(kid)
        fname = doc_by_kid.get(kid, kid)
        if not s:
            return f'{fname}（无摘要，待补建）'
        return f'[[{s}|{fname}]]'

    rendered = set()
    def tree_lines(kid, depth, path, is_last):
        lines = []
        prefix = ''
        if depth > 0:
            prefix = '  ' * (depth - 1) + ('└── ' if is_last else '├── ')
        fname = doc_by_kid.get(kid, kid)
        if fname not in rendered:
            rendered.add(fname)
            lines.append(prefix + dlink(kid))
        # 子节点：同名文档去重，优先保留有摘要的
        by_name = {}
        for c in edges.get(kid, []):
            if c in path:
                continue
            nm = doc_by_kid.get(c, c)
            if nm not in by_name or (sum_by_kid.get(c) and not sum_by_kid.get(by_name[nm])):
                by_name[nm] = c
        children = sorted(by_name.values(), key=lambda c: doc_by_kid.get(c, ''))
        for i, child in enumerate(children):
            lines.extend(tree_lines(child, depth + 1, path | {kid}, i == len(children) - 1))
        return lines

    print('\n=== 制度血缘（节点=文档摘要）===')
    print('\n'.join(tree_lines(target_kid, 0, {target_kid}, False)))

    # 待补建摘要清单（血缘节点必须都是文档摘要）
    need_summary = []
    seen_ns = set()
    def collect_no_summary(kid, path):
        for c in edges.get(kid, []):
            if c in path:
                continue
            if not sum_by_kid.get(c):
                nm = doc_by_kid.get(c, c)
                if nm not in seen_ns:
                    seen_ns.add(nm)
                    need_summary.append((c, nm))
            collect_no_summary(c, path | {kid})
    collect_no_summary(target_kid, {target_kid})
    if need_summary:
        print('\n=== 待补建摘要的关联文档（血缘节点必须是文档摘要）===')
        for kid, fname in need_summary:
            print(f'  {kid} | {fname}')

    family = build_family(target_kid, doc_by_kid, edges, rel_type)
    out = {
        'explicit': explicit,
        'edges': {k: sorted(v) for k, v in edges.items()},
        'rel_type': rel_type,
        'sum_by_kid': sum_by_kid,
        'family': family,
    }
    path = f'lineage_{target_kid[:8]}.json'
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f'\nsaved {path}')
    return out


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description='与其他制度的关系 + 制度血缘')
    ap.add_argument('target_kid', help='目标文档 knowledge_id')
    ap.add_argument('--kb', default=None, help='知识库 id（默认用 wr.KB）')
    ap.add_argument('--max-depth', type=int, default=5, help='血缘最大层数（默认5，防循环）')
    args = ap.parse_args()
    if args.kb:
        wr.KB = args.kb
    if not wr.KB:
        print('请设置 wr.KB 或 --kb 指定知识库 id')
        sys.exit(1)
    wr.mcp_init()
    build_relations(args.target_kid, max_depth=args.max_depth)
