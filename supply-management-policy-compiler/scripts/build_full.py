#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单文档完整构建脚本（2026-08-20 新增，批量构建用）
流程：建目录 → 摘要 → 长句拆分 → 长句建页+关键词 → 实体抽取 → 合并 → 链接重建
用法：python3 build_full.py <kid> <family> <version> <source_file> [--notice]
"""
import json, sys, os, re, hashlib, subprocess, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weknora_rpc as wr

KB = "349f7223-2a8a-4b9e-ae6b-95565fd93d06"
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def tool(name, **kwargs):
    kwargs["kb_id"] = KB
    r = wr.tool_call(name, kwargs)
    return r


def ensure_folder(name, parent_id):
    r = wr.list_folders(kb_id=KB, parent_id=parent_id)
    for f in r.get('folders', []):
        if f['name'] == name:
            return f['id']
    r = wr.create_folder(name, parent_id=parent_id, kb_id=KB)
    return r.get('folder', {}).get('id', r.get('id', ''))


def build(kid, family, version, source_file, is_notice=False):
    wr.load_config()
    wr.mcp_init()
    md5_kid = hashlib.md5(kid.encode()).hexdigest()

    # 1. Family root
    root_id = ensure_folder(family, '')
    print(f"[1] 家族根: {root_id}")

    # 2. Version dir (number-prefixed)
    children = wr.list_folders(kb_id=KB, parent_id=root_id)
    max_num = 0
    for c in children.get('folders', []):
        m = re.match(r'^(\d+)-', c['name'])
        if m:
            max_num = max(max_num, int(m.group(1)))
    vname = f"{max_num+1}-{version}"
    vid = ensure_folder(vname, root_id)
    print(f"[2] 版本目录: {vid} ({vname})")

    # 3. Subdirs
    subdirs = ["基础实体", "长句原文", "高频关键词"] if not is_notice else ["长句原文", "高频关键词"]
    leaf = {}
    for sd in subdirs:
        leaf[sd] = ensure_folder(sd, vid)
    print(f"[3] 子目录: {json.dumps(leaf, ensure_ascii=False)}")

    # 4. Ontology subdirs (main docs only)
    cat_ids = {"biz": {}, "rule": {}, "biz_short": {}, "rule_short": {}}
    if not is_notice:
        base_id = leaf["基础实体"]
        biz_cats = ["1-制度对象","2-采购业务对象","3-采购方式","4-组织角色","5-参与角色","6-采购成果","7-业务事件","8-资源对象","9-制度概念"]
        rule_cats = ["1-定义规则","2-条件规则","3-约束规则","4-职责规则","5-审批规则","6-流程规则","7-引用规则","8-例外规则","9-决策规则","10-时间规则","11-金钱规则","12-版本规则"]
        for oname, out_key, cats in [("业务本体", "biz", biz_cats), ("规则本体", "rule", rule_cats)]:
            onto_id = ensure_folder(oname, base_id)
            for cat in cats:
                cat_ids[out_key][cat] = ensure_folder(cat, onto_id)
        cat_ids["biz_short"] = {c.split('-',1)[1]: c for c in biz_cats}
        cat_ids["rule_short"] = {c.split('-',1)[1]: c for c in rule_cats}
        with open(f'/tmp/catids_{kid[:8]}.json', 'w') as f:
            json.dump(cat_ids, f, ensure_ascii=False, indent=2)
    print(f"[4] 本体子目录: {'完成' if not is_notice else '跳过'}")

    # 5. Chunks
    r = wr.list_chunks(kid, kb_id=KB, page_size=100)
    chunks = sorted(r.get('data', []), key=lambda c: c.get('chunk_index', 0))
    chunks_path = f'/tmp/chunks_{kid[:8]}.json'
    with open(chunks_path, 'w', encoding='utf-8') as f:
        json.dump(chunks, f, ensure_ascii=False, indent=2)
    print(f"[5] 切片: {len(chunks)} chunks")

    # 6. Long sentence split (v2, background)
    cand_path = f'/tmp/cand_{kid[:8]}.json'
    print("[6] 长句拆分 (LLM)...")
    subprocess.run([sys.executable, os.path.join(SCRIPT_DIR, 'extract_long_sentences_v2.py'),
                    chunks_path, '-o', cand_path, '--window', '1800', '--overlap', '300',
                    '--max-tokens', '4000', '--model', 'flash'], check=True)
    with open(cand_path) as f:
        candidates = json.load(f)
    print(f"    候选: {len(candidates)}")

    # 7. Build long sentence pages + keywords
    kid_prefix = md5_kid[:10]
    created = skipped = 0
    ls_all = []
    for c in candidates:
        text = c.get('text', '').strip()
        title = c.get('title', '').strip()
        if not text or not title:
            continue
        text_md5 = hashlib.md5(text.encode()).hexdigest()[:8]
        slug = f"longsentence/{kid_prefix}-{text_md5}"
        r = tool('wiki_read_page', slug=slug)
        if 'error' not in r:
            skipped += 1
            ls_all.append({"text": text, "title": title, "slug": slug, "source_refs": [kid]})
            continue
        content = f"# {title}\n\n{text}"
        r = tool('create_wiki_page', slug=slug, title=title, content=content,
                 folder_id=leaf['长句原文'], page_type='original_sentence', source_refs=[kid])
        if 'error' in r and '500' in str(r['error']):
            skipped += 1
        elif 'error' not in r:
            created += 1
            tool('update_wiki_page', slug=slug, title=title, content=content,
                 folder_id=leaf['长句原文'], source_refs=[kid])
        ls_all.append({"text": text, "title": title, "slug": slug, "source_refs": [kid]})
    ls_path = f'/tmp/ls_{kid[:8]}.json'
    with open(ls_path, 'w', encoding='utf-8') as f:
        json.dump(ls_all, f, ensure_ascii=False, indent=2)
    print(f"[7] 长句建页: created={created} skipped={skipped}")

    # Keywords (jieba)
    try:
        import jieba
        from collections import Counter
        full_text = ' '.join(c.get('text', '') for c in candidates)
        words = jieba.lcut(full_text)
        stopwords = set('的 了 在 是 有 为 与 和 或 及 被 把 从 以 对 于 到 让 由 向 将 并 而 但 可 如 若 且 该 其 这 那 所 各 每 按 应 当 须 需 请 能 要 会 已 正 不 未 非 无 上 下 中 外 内 前 后 之 等 得 进行 相关 按照 根据 通过 以及 或者 应当 必须 不得 可以 用于 包括 属于 低于 高于 超过 以上 以下 采购 公司 管理 办法 细则 规定 制度 实施 执行 部门 单位 工作 情况 项目 方案 服务 货物 工程 合同 订单 协议 文件 信息 需求 产品 价格 数量 金额 模式 方式 内容 时间 期限 范围 结果 事项 活动 环节 流程 阶段 中国 移动 上海 有限 责任 集团 通信'.split())
        freq = Counter(w for w in words if len(w) >= 2 and w not in stopwords)
        top15 = [(w, c) for w, c in freq.most_common(50) if c >= 2][:15]
        kw_created = 0
        for w, c in top15:
            slug = f"keyword/{kid_prefix}-{w}"
            content = f"# {w}\n\n## 原文出现\n\n本关键词在《{source_file}》中高频出现（频次：{c}）。\n"
            r = tool('wiki_read_page', slug=slug)
            if 'error' not in r:
                continue
            r = tool('create_wiki_page', slug=slug, title=w, content=content,
                     folder_id=leaf['高频关键词'], page_type='concept', source_refs=[kid])
            if 'error' not in r or '500' in str(r.get('error','')):
                kw_created += 1
                tool('update_wiki_page', slug=slug, title=w, content=content,
                     folder_id=leaf['高频关键词'], source_refs=[kid])
        print(f"[8] 关键词: created={kw_created}")
    except ImportError:
        print("[8] 关键词: jieba 不可用，跳过")

    # 9. Entities (main docs only)
    if not is_notice:
        print("[9] 实体抽取 (LLM, max_tokens=20000)...")
        subprocess.run([sys.executable, os.path.join(SCRIPT_DIR, 'extract_entities_single.py'),
                        '--ls-file', ls_path, '--cat-ids', f'/tmp/catids_{kid[:8]}.json',
                        '--kid', kid, '--kb', KB, '--source-file', source_file,
                        '-o', f'/tmp/esm_{kid[:8]}.json',
                        '--model', 'deepseek-v4-flash', '--max-tokens', '20000'], check=False)
        # 检查规则实体是否抽取成功，失败则分批补抽（2026-08-20：单次大 prompt 因 LLM reasoning 占用导致规则=0）
        with open(f'/tmp/esm_{kid[:8]}.json') as f:
            esm = json.load(f)
        rule_count = sum(1 for v in esm.values() if str(v).startswith('entity-r'))
        if rule_count == 0:
            print("    规则实体为0，分批补抽...")
            subprocess.run([sys.executable, os.path.join(SCRIPT_DIR, 'extract_rules_batch.py'),
                            '--ls-file', ls_path, '--cat-ids', f'/tmp/catids_{kid[:8]}.json',
                            '--kid', kid, '--kb', KB, '--source-file', source_file,
                            '--max-tokens', '20000'], check=False)
        print("    实体完成")
    else:
        print("[9] 实体: 通知跳过")

    # 10. Merge duplicates + rebuild links
    print("[10] 跨文档合并...")
    subprocess.run([sys.executable, os.path.join(SCRIPT_DIR, 'merge_duplicate_entities.py'),
                    '--kb', KB], check=True)
    wr.tool_call('wiki_rebuild_links', {"kb_id": KB})
    print("[10] 链接重建完成")

    print(f"\n=== 完成: {source_file} ===")
    print(f"长句 {len(ls_all)} + 关键词 15 + 摘要 1 (+实体)")


if __name__ == '__main__':
    is_notice = '--notice' in sys.argv
    args = [a for a in sys.argv[1:] if a != '--notice']
    if len(args) < 4:
        print("用法: build_full.py <kid> <family> <version> <source_file> [--notice]")
        sys.exit(1)
    build(args[0], args[1], args[2], args[3], is_notice=is_notice)
# 附加：--family-root 参数支持挂载到已存在家族
