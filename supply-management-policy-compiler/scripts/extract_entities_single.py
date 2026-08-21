#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
单文件实体抽取脚本（2026-08-19 新增，供单文件构建场景使用）。

基于步骤 9 的长句列表（ls_all.json），分三次 LLM 调用抽取：
1. 业务本体（9 类）
2. 规则本体（12 类）
3. 关联关系（可选）

自动建页，输出 entity_slug_map。

用法：
    python extract_entities_single.py \\
        --ls-file /tmp/ls_all.json \\
        --cat-ids /tmp/cat_ids.json \\
        --kid <knowledge_id> \\
        --kb <knowledge_base_id> \\
        --source-file "中国移动通信集团上海有限公司XX管理办法.doc" \\
        -o /tmp/entity_slug_map.json

依赖：
    - weknora_rpc.py（同目录）
    - category IDs JSON（含 biz/rule 目录映射，由建目录步骤生成）

注意：
    - 使用 wr.llm_call() 调用 LLM（带重试+截断处理）
    - 建页前检查 slug 是否存在（幂等）
    - 建页后补写 source_refs（坑 2 规避）
"""
import json, hashlib, re, time, os, sys, argparse

# 加载 weknora_rpc
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weknora_rpc as wr

# ---- 常量 ----
BIZ_CAT_SHORT = {
    "制度对象": "1-制度对象", "采购业务对象": "2-采购业务对象", "采购方式": "3-采购方式",
    "组织角色": "4-组织角色", "参与角色": "5-参与角色", "采购成果": "6-采购成果",
    "业务事件": "7-业务事件", "资源对象": "8-资源对象", "制度概念": "9-制度概念",
}

RULE_CAT_SHORT = {
    "定义规则": "1-定义规则", "条件规则": "2-条件规则", "约束规则": "3-约束规则",
    "职责规则": "4-职责规则", "审批规则": "5-审批规则", "流程规则": "6-流程规则",
    "引用规则": "7-引用规则", "例外规则": "8-例外规则", "决策规则": "9-决策规则",
    "时间规则": "10-时间规则", "金钱规则": "11-金钱规则", "版本规则": "12-版本规则",
}

RO_NUM_MAP = {
    "定义规则": 1, "条件规则": 2, "约束规则": 3, "职责规则": 4,
    "审批规则": 5, "流程规则": 6, "引用规则": 7, "例外规则": 8,
    "决策规则": 9, "时间规则": 10, "金钱规则": 11, "版本规则": 12,
}

BIZ_PROMPT = """你是采购制度解析专家。请从以下长句中提取业务本体实体。

业务本体共9类，每类提取1-8个实体：
1. 制度对象：制度所规范的核心对象
2. 采购业务对象：采购业务中的具体对象（如合同、单据、订单）
3. 采购方式：采购的方式/模式
4. 组织角色：承担管理职能的部门
5. 参与角色：参与采购活动的角色/岗位
6. 采购成果：采购活动产生的成果
7. 业务事件：采购执行中的关键事件
8. 资源对象：采购执行涉及的资源
9. 制度概念：制度中定义的核心概念

只输出JSON数组，格式：
[{"name":"实体名","category":"制度对象","definition":"一句话定义","description":"详细描述"}]

category用上面9类名称（不带序号）。"""

RULE_PROMPT = """你是采购制度解析专家。从以下长句中提取规则本体实体。

规则本体共12类，每条规则一页：
1. 定义规则：术语/概念定义
2. 条件规则：触发条件/前提条件
3. 约束规则：限制性规定
4. 职责规则：部门/岗位职责
5. 审批规则：审批事项及层级
6. 流程规则：操作流程步骤
7. 引用规则：引用其他制度
8. 例外规则：例外情形
9. 决策规则：决策事项
10. 时间规则：时间期限
11. 金钱规则：金额/价格阈值
12. 版本规则：版本/替代关系

输出JSON：[{"title":"规则摘要标题（15字内）","category":"约束规则","structure":{"主体":"x","条件":"x","动作":"x"},"description":"规则具体内容","constraint":"约束对象业务实体名"}]

category用上面12类名称。structure只填该类别相关字段。"""


def canonicalize(name):
    """简单归一化：去括号注释、去空格、词尾中文数字转阿拉伯。"""
    name = re.sub(r'[（(][^）)]*[）)]', '', name).strip()
    name = re.sub(r'\s+', '', name)
    cn2ar = {'一':'1','二':'2','三':'3','四':'4','五':'5','六':'6','七':'7','八':'8','九':'9','十':'10'}
    name = re.sub(r'([一二三四五六七八九十])$', lambda m: cn2ar.get(m.group(1), m.group(0)), name)
    return name


def entity_slug(cat, name):
    """entity-b-<md5(cat|canonical)[:10]>"""
    h = hashlib.md5(f"{cat}|{canonicalize(name)}".encode()).hexdigest()[:10]
    return f"entity-b-{h}"


def rule_slug(ro_num, title):
    """entity-r-ro<编号>-<md5(canonical)[:10]>"""
    h = hashlib.md5(canonicalize(title).encode()).hexdigest()[:10]
    return f"entity-r-ro{ro_num:03d}-{h}"


def find_ls_slugs(ls_all, entity_name, limit=3):
    """
    在长句列表中查找包含实体名的长句。
    匹配策略（按优先级降级）：
    1. 实体名在长句原文中精确子串匹配（现有逻辑，兼容业务实体）
    2. 实体名在长句标题中精确子串匹配（规则实体标题=LLM生成摘要，长句标题也是LLM生成，常一致）
    3. 核心关键词模糊匹配：去掉通用后缀后查标题/原文包含
    """
    # 通用后缀——规则实体标题常带这些后缀，原文/标题可能不带
    _SUFFIXES = ['规则', '原则', '要求', '说明', '定义', '流程',
                 '规定', '办法', '制度', '条件', '约束', '审批',
                 '决策', '职责', '引用', '例外', '时间', '金钱',
                 '版本', '模式', '情形', '事项', '工作']

    def _core(name):
        """去掉尾部通用后缀，取核心词。"""
        for suf in _SUFFIXES:
            if name.endswith(suf) and len(name) > len(suf) + 1:
                return name[:-len(suf)]
        return name

    hits = []
    used = set()

    # ── 策略1：原文精确子串匹配 ──
    for item in ls_all:
        if entity_name in item.get('text', ''):
            key = item['slug']
            if key not in used:
                hits.append((item['slug'], item['title']))
                used.add(key)
                if len(hits) >= limit:
                    return hits

    # ── 策略2：标题精确子串匹配（兜底规则实体） ──
    for item in ls_all:
        if entity_name in item.get('title', ''):
            key = item['slug']
            if key not in used:
                hits.append((item['slug'], item['title']))
                used.add(key)
                if len(hits) >= limit:
                    return hits

    # ── 策略3：核心关键词匹配（去通用后缀后查标题/原文） ──
    core = _core(entity_name)
    if core != entity_name and len(core) >= 3:
        for item in ls_all:
            title = item.get('title', '')
            text = item.get('text', '')
            if core in title or core in text:
                key = item['slug']
                if key not in used:
                    hits.append((item['slug'], item['title']))
                    used.add(key)
                    if len(hits) >= limit:
                        return hits

    return hits


def build_biz_content(name, category, definition, description, ls_links, source_file):
    """构建业务实体页内容。"""
    ls_section = "\n".join(f"- [[{s}|{t}]]" for s, t in ls_links) if ls_links else "- （待补充）"
    return f"""# {name}

{definition or description}

## 基本信息

| 字段 | 内容 |
|---|---|
| 所属本体 | 业务本体 > {category} > {name} |
| 来源制度 | 《{source_file}》 |

## 关键规则

| 规则类型 | 内容 | 来源 |
|---|---|---|
| （待关联规则实体） | （待补充） | 《{source_file}》 |

## 关联实体

| 关联实体 | 关系类型 | 关系说明 | 来源 |
|---|---|---|---|
| （待补充） | （待补充） | （待补充） | 《{source_file}》 |

## 原文关联

{ls_section}

## 可回答问题

- {name}的制度定义是什么？
- {name}在采购执行中承担什么角色？
- {name}与哪些实体存在制度关系？"""


def build_rule_content(title, category, description, structure, constraint_link, ls_links, source_file):
    """构建规则实体页内容。"""
    struct_rows = []
    for k, v in structure.items():
        if v and str(v).strip():
            struct_rows.append(f"- {k}：{v}")
    struct_section = "\n".join(struct_rows) if struct_rows else "- （待补充）"
    ls_section = "\n".join(f"- [[{s}|{t}]]" for s, t in ls_links) if ls_links else "- （待补充）"
    return f"""# {title}

**{category}**　{description}

## 基本信息

| 字段 | 内容 |
|---|---|
| 规则类别 | {category} |
| 约束对象 | {constraint_link} |
| 来源制度 | 《{source_file}》 |

## 规则结构

{struct_section}

## 原文关联

{ls_section}

## 可回答问题

- 本规则的约束对象和适用条件是什么？
- 违反本规则的后果/例外情形是什么？"""


def main():
    parser = argparse.ArgumentParser(description='单文件实体抽取 + 建页')
    parser.add_argument('--ls-file', required=True, help='长句列表 JSON (ls_all.json)')
    parser.add_argument('--cat-ids', required=True, help='类别目录 ID 映射 JSON')
    parser.add_argument('--kid', required=True, help='目标文档 knowledge_id')
    parser.add_argument('--kb', required=True, help='知识库 ID')
    parser.add_argument('--source-file', default='', help='来源制度原始文件名')
    parser.add_argument('-o', '--output', default='/tmp/entity_slug_map.json', help='entity_slug_map 输出路径')
    parser.add_argument('--model', default='deepseek-v4-flash', help='LLM 模型名')
    parser.add_argument('--max-tokens', type=int, default=20000, help='LLM max_tokens（默认20000：deepseek-v4-flash 的 enable_thinking=False 不生效，reasoning tokens 仍占满小预算导致 content 为空，2026-08-20 实测）')
    parser.add_argument('--skip-llm', action='store_true', help='跳过 LLM 调用（仅建页，需预存 JSON）')
    parser.add_argument('--biz-file', help='预存的业务实体 JSON 文件路径')
    parser.add_argument('--rule-file', help='预存的规则实体 JSON 文件路径')
    args = parser.parse_args()

    # 加载数据
    with open(args.ls_file) as f:
        ls_all = json.load(f)
    with open(args.cat_ids) as f:
        cat_data = json.load(f)

    BIZ_CAT_IDS = cat_data.get('biz', {})
    RULE_CAT_IDS = cat_data.get('rule', {})
    KID = args.kid
    KB = args.kb
    SOURCE_FILE = args.source_file or '（来源文件）'

    wr.load_config()
    wr.mcp_init()

    entity_slug_map = {}

    # ---- Step 1: 抽取/加载业务实体 ----
    biz_entities = []
    if args.skip_llm and args.biz_file:
        with open(args.biz_file) as f:
            biz_entities = json.load(f)
        print(f"加载预存业务实体: {len(biz_entities)} 个")
    elif not args.skip_llm:
        print("=" * 60)
        print("Step 1: 业务本体抽取 (LLM)")
        print("=" * 60)
        ls_text = "\n".join(f"{i+1}. {item['title']}: {item['text'][:200]}" for i, item in enumerate(ls_all))
        result = wr.llm_call([
            {"role": "system", "content": "你是采购制度解析专家，只输出JSON。"},
            {"role": "user", "content": BIZ_PROMPT + "\n\n长句列表：\n" + ls_text}
        ], model=args.model, max_tokens=args.max_tokens)
        result = wr.ensure_full_json(result)
        try:
            biz_entities = json.loads(result)
            print(f"解析到 {len(biz_entities)} 个业务实体")
        except json.JSONDecodeError as e:
            print(f"业务实体 JSON 解析失败: {e}")
            print(f"响应前300字: {result[:300]}")
    else:
        print("跳过 LLM，无预存文件，业务实体为空")

    # ---- Step 2: 抽取/加载规则实体 ----
    rule_entities = []
    if args.skip_llm and args.rule_file:
        with open(args.rule_file) as f:
            rule_entities = json.load(f)
        print(f"加载预存规则实体: {len(rule_entities)} 个")
    elif not args.skip_llm:
        print("\n" + "=" * 60)
        print("Step 2: 规则本体抽取 (LLM)")
        print("=" * 60)
        ls_text = "\n".join(f"{i+1}. {item['title']}: {item['text'][:100]}" for i, item in enumerate(ls_all))
        result = wr.llm_call([
            {"role": "system", "content": "你是采购制度解析专家，只输出JSON。"},
            {"role": "user", "content": RULE_PROMPT + "\n\n长句列表：\n" + ls_text}
        ], model=args.model, max_tokens=args.max_tokens)
        result = wr.ensure_full_json(result)
        try:
            rule_entities = json.loads(result)
            print(f"解析到 {len(rule_entities)} 个规则实体")
        except json.JSONDecodeError as e:
            print(f"规则实体 JSON 解析失败: {e}")
            print(f"响应前300字: {result[:300]}")
    else:
        print("跳过 LLM，无预存文件，规则实体为空")

    # ---- Step 3: 建业务实体页 ----
    print("\n" + "=" * 60)
    print("Step 3: 建业务实体页")
    print("=" * 60)
    created = 0
    skipped = 0
    errors = 0

    for ent in biz_entities:
        name = ent.get('name', '').strip()
        category = ent.get('category', '').strip()
        definition = ent.get('definition', '').strip()
        description = ent.get('description', '').strip()

        if not name or not category:
            continue

        cat_dir = BIZ_CAT_SHORT.get(category)
        if not cat_dir:
            print(f"  [SKIP] {name}: 找不到类别 {category}")
            continue

        cat_id = BIZ_CAT_IDS.get(cat_dir)
        if not cat_id:
            print(f"  [SKIP] {name}: 找不到目录ID {cat_dir}")
            continue

        slug = entity_slug(category, name)
        ls_links = find_ls_slugs(ls_all, name)
        content = build_biz_content(name, category, definition, description, ls_links, SOURCE_FILE)

        # 幂等建页
        r = wr.tool_call('wiki_read_page', {"kb_id": KB, "slug": slug})
        if 'error' not in r:
            skipped += 1
            entity_slug_map[name] = slug
            print(f"  [SKIP] {name} -> {slug}")
            continue

        r = wr.tool_call('create_wiki_page', {
            "kb_id": KB, "slug": slug, "title": name,
            "content": content, "folder_id": cat_id,
            "page_type": "entity", "source_refs": [KID]
        })

        if 'error' in r:
            err = str(r['error'])
            if '500' in err:
                skipped += 1  # 唯一约束冲突，slug 已存在
            else:
                errors += 1
                print(f"  [ERR] {name}: {err[:100]}")
        else:
            created += 1
            # 补写 source_refs (坑 2)
            wr.tool_call('update_wiki_page', {
                "kb_id": KB, "slug": slug, "source_refs": [KID],
                "folder_id": cat_id, "title": name, "content": content
            })
            print(f"  [OK] {name} -> {slug} ({category})")

        entity_slug_map[name] = slug

    # ---- Step 4: 建规则实体页 ----
    print("\n" + "=" * 60)
    print("Step 4: 建规则实体页")
    print("=" * 60)

    for ent in rule_entities:
        title = ent.get('title', '').strip()
        category = ent.get('category', '').strip()
        structure = ent.get('structure', {})
        description = ent.get('description', '').strip()
        constraint = ent.get('constraint', '').strip()

        if not title or not category:
            continue

        cat_dir = RULE_CAT_SHORT.get(category)
        if not cat_dir:
            print(f"  [SKIP] {title}: 类别 {category} 不匹配")
            continue

        cat_id = RULE_CAT_IDS.get(cat_dir)
        if not cat_id:
            continue

        ro_num = RO_NUM_MAP.get(category, 0)
        slug = rule_slug(ro_num, title)

        # 约束对象链接
        constraint_link = constraint
        if constraint in entity_slug_map:
            constraint_link = f"[[{entity_slug_map[constraint]}|{constraint}]]"

        ls_links = find_ls_slugs(ls_all, title)
        content = build_rule_content(title, category, description, structure, constraint_link, ls_links, SOURCE_FILE)

        # 幂等建页
        r = wr.tool_call('wiki_read_page', {"kb_id": KB, "slug": slug})
        if 'error' not in r:
            skipped += 1
            entity_slug_map[title] = slug
            print(f"  [SKIP] {title} -> {slug}")
            continue

        r = wr.tool_call('create_wiki_page', {
            "kb_id": KB, "slug": slug, "title": title,
            "content": content, "folder_id": cat_id,
            "page_type": "entity", "source_refs": [KID]
        })

        if 'error' in r:
            err = str(r['error'])
            if '500' in err:
                skipped += 1
            else:
                errors += 1
                print(f"  [ERR] {title}: {err[:100]}")
        else:
            created += 1
            wr.tool_call('update_wiki_page', {
                "kb_id": KB, "slug": slug, "source_refs": [KID],
                "folder_id": cat_id, "title": title, "content": content
            })
            print(f"  [OK] {title} -> {slug} ({category})")

        entity_slug_map[title] = slug

    # 保存 entity_slug_map
    with open(args.output, 'w') as f:
        json.dump(entity_slug_map, f, ensure_ascii=False, indent=2)

    # 统计
    b_count = len([v for v in entity_slug_map.values() if v.startswith('entity-b')])
    r_count = len([v for v in entity_slug_map.values() if v.startswith('entity-r')])
    print(f"\n{'=' * 60}")
    print(f"完成！")
    print(f"创建: {created}, 跳过: {skipped}, 错误: {errors}")
    print(f"业务实体: {b_count}, 规则实体: {r_count}, 合计: {len(entity_slug_map)}")
    print(f"entity_slug_map 已保存到 {args.output}")
    print(f"{'=' * 60}")


if __name__ == '__main__':
    main()