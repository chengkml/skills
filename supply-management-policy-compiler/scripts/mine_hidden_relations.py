#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
隐性文档关系挖掘脚本 v2（2026-08-20 重构）
基于跨文档合并的【业务实体】source_refs，挖掘文档间隐性关联。
输出按"共享实体"展开，供 describe_hidden_relations.py 生成 LLM 对比说明。

用法：
  python3 mine_hidden_relations.py --kb <kb_id> -o <output.json> [--threshold 2]

变更（2026-08-20）：
  - 只依赖业务实体（entity-b-），排除规则实体（entity-r-）
  - 输出按每个共享实体展开：{doc: { 关联文档: [ {entity,  ...} ] } }

输出 JSON: {
  "<doc_kid>": {
    "<关联文档kid>": {
      "doc_name": "...", "same_family": true/false, "level": "★★",
      "entities": ["实体1", "实体2", ...]   # 共享业务实体名列表
    }
  }
}
"""
import json, sys, os, re, argparse
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weknora_rpc as wr


# 泛化高频业务实体白名单（无区分度，排除）
BROAD_ENTITIES = {
    '采购','公司','部门','单位','采购需求','供应商','采购部门','需求部门','采购人','采购项目',
    '采购结果','采购方案','采购文件','采购方式','采购执行','框架协议','采购订单','集中采购',
    '供应链管理部','采购预算','采购资金','合同','货物','工程','服务','招标','评审',
    '采购决策','需求','订单','采购活动','采购过程','采购业务','采购工作','公司分管领导',
    '采购计划','采购公告','评审报告','成交','采购结果确认','采购方案决策','非集中采购',
    '集中采购需求','采购决策形式','采购请示','采购类别','采购实施','采购组织','采购纪律',
    '采购建议','采购人员','采购委员会','采购办理','采购沟通','采购分工','采购任务',
    '采购状态','采购信息','供应商管理','采购成本','采购清单','集团','中国移动','上海公司',
    '上海','审批','决策','采购内容','采购数量','集中采购目录','单一来源','招标方式',
    '采购委员会成员','采购方案审批','采购报告','采购过程管理','采购工作小组','采购决策事项',
    '采购决策参与人员','采购决策监督','采购决策审批','采购决策会签','采购决策监督部门',
}


def core_name(fn):
    """提取文件名核心名（去版本号/编号），用于判断同族版本"""
    fn = re.sub(r'\.(docx|doc|pdf|xlsx|xls)$', '', fn)
    fn = re.sub(r'^[A-Z]+\d+[\d.]*', '', fn)
    fn = re.sub(r'（V[0-9.]+）', '', fn)
    fn = re.sub(r'^[，,\s]*\d+[年版，,]?', '', fn)
    fn = re.sub(r'^[A-Z]*\d+[\d.]*', '', fn)
    fn = re.sub(r'\d+[年版]', '', fn)
    fn = re.sub(r'[，,、\s]+', '', fn)
    fn = re.sub(r'附件\d?[：:]?', '', fn)
    fn = re.sub(r'（[^）]*）', '', fn)
    fn = re.sub(r'采购决策管理(实施)?细则', '采购决策管理细则', fn)
    fn = re.sub(r'采购需求管理实施细?则', '采购需求管理细则', fn)
    fn = re.sub(r'集中采购需求管理办法', '集中采购需求管理办法', fn)
    return fn.strip()


def gen_summary(n1, n2, biz):
    """根据共享业务实体数生成一句话总体关系（列表头用，不细讲实体）"""
    n1s = re.sub(r'\.(docx|doc|pdf|xlsx|xls)$', '', n1)
    n2s = re.sub(r'\.(docx|doc|pdf|xlsx|xls)$', '', n2)

    def short(fn):
        fn = re.sub(r'\.(docx|doc|pdf|xlsx|xls)$', '', fn)
        fn = fn.replace('中国移动通信集团上海有限公司', '').replace('实施细则', '细则')
        fn = re.sub(r'^[A-Z]+[\d.]+', '', fn)
        fn = re.sub(r'（V[0-9.]+）', '', fn)
        return fn[:14]
    s1, s2 = short(n1), short(n2)
    if core_name(n1) == core_name(n2):
        return f"{s1}与{s2}属同一制度家族的不同版本/附件，概念与规则体系高度一致，共有{len(biz)}个重叠业务概念。"
    return f"{s1}与{s2}存在跨制度隐性关联，共有{len(biz)}个重叠业务概念。"


def load_docs_and_pages(kb):
    doc_map = {}
    pw = 1
    while True:
        r = wr.list_docs(page=pw, page_size=20)
        data = r.get('data', [])
        if not data:
            break
        for d in data:
            doc_map[d['id']] = d.get('file_name', '')
        if len(data) < 20:
            break
        pw += 1

    wiki_pages = []
    p2 = 1
    while True:
        r = wr.tool_call('list_wiki_pages', {"kb_id": kb, "page": p2, "page_size": 100})
        data = r.get('pages') or r.get('data') or []
        if not data:
            break
        wiki_pages.extend(data)
        if len(data) < 100:
            break
        p2 += 1
    return doc_map, wiki_pages


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--kb', default='349f7223-2a8a-4b9e-ae6b-95565fd93d06')
    ap.add_argument('-o', '--output', default='/tmp/hidden_relations.json')
    ap.add_argument('--threshold', type=int, default=2)
    args = ap.parse_args()

    wr.load_config()
    wr.mcp_init()
    KB = args.kb
    TH = args.threshold

    doc_map, wiki_pages = load_docs_and_pages(KB)

    # 1. 收集跨文档【业务实体】(entity-b-，source_refs > 1)，排除泛化实体
    entity_docs = defaultdict(set)  # title -> set(docs)
    for p in wiki_pages:
        slug = p.get('slug', '')
        if not slug.startswith('entity-b-'):
            continue  # 只依赖业务实体
        refs = p.get('source_refs', []) or []
        if len(refs) < 2:
            continue
        title = p.get('title', '').strip()
        if not title or title in BROAD_ENTITIES:
            continue
        entity_docs[title] |= set(refs)

    # 只保留共享 2~12 个文档的业务实体（区分度合适）
    usable = {t: ds for t, ds in entity_docs.items() if 2 <= len(ds) <= 12}

    # 2. 构建文档对 → 共享业务实体列表
    pair_ents = defaultdict(list)  # (d1,d2) -> [title]
    for title, docset in usable.items():
        ds = list(docset)
        for i in range(len(ds)):
            for j in range(i+1, len(ds)):
                pair = tuple(sorted([ds[i], ds[j]]))
                pair_ents[pair].append(title)

    # 3. 输出：按源文档分组，每对关联含共享业务实体列表
    results = {}
    for (d1, d2), ents in pair_ents.items():
        n1, n2 = doc_map.get(d1, d1[:8]), doc_map.get(d2, d2[:8])
        count = len(ents)
        if count < TH:
            continue
        level = '★★★' if count >= 5 else ('★★' if count >= 3 else '★')
        same = core_name(n1) == core_name(n2)
        entry = {
            'doc_name': n2, 'same_family': same, 'level': level,
            'entities': sorted(ents), 'count': count,
            'summary': gen_summary(n1, n2, sorted(ents)),
        }
        results.setdefault(d1, {})[d2] = entry
        results.setdefault(d2, {})[d1] = {
            'doc_name': n1, 'same_family': same, 'level': level,
            'entities': sorted(ents), 'count': count,
            'summary': entry['summary'],
        }

    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    pairs = sum(len(v) for v in results.values()) // 2
    print(f"=== 隐性关联挖掘完成 (仅业务实体) ===")
    print(f"跨文档独特业务实体: {len(usable)} 个")
    print(f"有隐性关联的文档: {len(results)} 个")
    print(f"关联对: {pairs} 对")
    print(f"结果已保存: {args.output}")


if __name__ == '__main__':
    main()