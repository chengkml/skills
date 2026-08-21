#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
业务本体 + 规则本体批量抽取
基于 extraction-rules.md 规范
"""
import json, re, time, os, sys, urllib.request

import yaml
_cfg = yaml.safe_load(open('/root/.hermes/config.yaml'))
_llm = _cfg.get('model', {})
BASE_URL = _llm.get('base_url', 'https://lant.top/relay-api/v1').rstrip('/')
API_KEY = _llm.get('api_key', '')
MODEL = 'deepseek-v4-pro'

# 读取目录映射
with open('/tmp/family_folder_ids.json') as f:
    family_map = json.load(f)
with open('/tmp/version_folder_ids.json') as f:
    version_map = json.load(f)
with open('/tmp/leaf_folder_ids.json') as f:
    leaf_map = json.load(f)

# 业务本体 9 类
BIZ_CATEGORIES = [
    "制度对象", "采购业务对象", "采购方式", "组织角色",
    "参与角色", "采购成果", "业务事件", "资源对象", "制度概念"
]

# 规则本体 12 类
RULE_CATEGORIES = [
    "RO-001 定义规则", "RO-002 条件规则", "RO-003 约束规则", "RO-004 职责规则",
    "RO-005 审批规则", "RO-006 流程规则", "RO-007 引用规则", "RO-008 例外规则",
    "RO-009 决策规则", "RO-010 时间规则", "RO-011 金钱规则", "RO-012 版本规则"
]

# 目录名映射：RO-005 审批规则 → 5-审批规则（2026-08-19 目录新规，带固定序号前缀）
# 用于建页时查找正确的类别子目录
CAT_NORM = {
    "RO-001 定义规则": "1-定义规则",
    "RO-002 条件规则": "2-条件规则",
    "RO-003 约束规则": "3-约束规则",
    "RO-004 职责规则": "4-职责规则",
    "RO-005 审批规则": "5-审批规则",
    "RO-006 流程规则": "6-流程规则",
    "RO-007 引用规则": "7-引用规则",
    "RO-008 例外规则": "8-例外规则",
    "RO-009 决策规则": "9-决策规则",
    "RO-010 时间规则": "10-时间规则",
    "RO-011 金钱规则": "11-金钱规则",
    "RO-012 版本规则": "12-版本规则",
}
# 业务本体 9 类目录名映射
BIZ_CAT_NORM = {
    "制度对象": "1-制度对象", "采购业务对象": "2-采购业务对象", "采购方式": "3-采购方式",
    "组织角色": "4-组织角色", "参与角色": "5-参与角色", "采购成果": "6-采购成果",
    "业务事件": "7-业务事件", "资源对象": "8-资源对象", "制度概念": "9-制度概念",
}

# 停用词
STOPWORDS = {
    '的', '了', '应', '采购', '公司', '管理', '事项', '相关', '进行', '以及',
    '或者', '对', '在', '与', '和', '等', '应当', '必须', '不得', '按照',
    '根据', '通过', '对于', '可以', '应当', '单位', '项目', '情况',
    '有限公司', '以上', '特定', '实施', '文件', '方式', '以下', '规定',
    '要求', '中国移动', '集团', '办法', '采购人', '供应商', '采购工作',
    '部门', '工作', '负责', '结果', '采用', '活动', '服务', '工程', '合同',
    '需求', '项目', '单位', '相关', '应当', '可以', '进行',
    '内容', '其他', '依法', '有关', '流程', '货物', '方案',
    '工作', '情况', '实施', '规定', '按照',
}

# 26 类谓词中文映射
PREDICATE_CN = {
    'is_a': '分类关系', 'has_child': '子类关系', 'has_component': '组成关系',
    'hasRule': '规则绑定', 'based_on': '引用依据', 'references': '引用关系',
    'redirects_to': '重定向关系', 'excludes': '排除关系', 'supersedes': '替代废止',
    'overrides': '优先适用', 'before': '流程前置', 'after': '流程后置',
    'depends_on': '依赖关系', 'triggers': '触发关系', 'convert_to': '转化关系',
    'similar_to': '相似关系', 'differs_from': '差异关系', 'opposite_of': '相反关系',
    'manages': '管理职责', 'reviews': '审核职责', 'supervises': '监督职责',
    'explains': '解释权', 'violates': '违规关系', 'governs': '适用治理',
    'evidence_for': '证据关系', 'specializes': '细化关系'
}

def llm_extract_entities(long_sentences, retries=3):
    """调用 LLM 从长句列表中抽取业务实体和规则实体"""
    # 构建 prompt
    prompt = """你是采购管理制度知识抽取专家。请从以下制度长句中抽取业务本体和规则本体实体。

**业务本体（Business Ontology）**：稳定、不含规则的业务概念，分9类：
1.制度对象 2.采购业务对象 3.采购方式 4.组织角色 5.参与角色 6.采购成果 7.业务事件 8.资源对象 9.制度概念

**规则本体（Rule Ontology）**：制度对业务对象施加的约束，分12类：
RO-001定义规则 RO-002条件规则 RO-003约束规则 RO-004职责规则 RO-005审批规则 RO-006流程规则 RO-007引用规则 RO-008例外规则 RO-009决策规则 RO-010时间规则 RO-011金钱规则 RO-012版本规则

请对每条长句：
1. 识别其中的业务实体（实体名、本体类别）
2. 识别其中的规则实体（规则类别、规则摘要、约束对象、结构化字段）
3. 识别实体间关系（主体、谓词、客体、来源）

输出 JSON 格式：
{
  "business_entities": [{"name": "实体名", "category": "本体类别", "source": "来源条款"}],
  "rule_entities": [{"rule_type": "规则类别", "summary": "规则摘要", "constraint": "约束对象", "fields": {}, "source": "来源条款"}],
  "relations": [{"subject": "主体", "predicate": "谓词", "object": "客体", "source": "来源条款"}]
}

只输出 JSON，不要其他内容。

长句列表：
"""
    for i, ls in enumerate(long_sentences[:10], 1):  # 每次最多10条
        prompt += f"\n{i}. {ls[:200]}\n"

    payload = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "max_tokens": 2000,
    }
    req = urllib.request.Request(
        f"{BASE_URL}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {API_KEY}"},
        method="POST",
    )
    last_err = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                body = json.loads(resp.read().decode())
            msg = body['choices'][0]['message']
            content = (msg.get('content') or '').strip()
            if not content:
                content = (msg.get('reasoning_content') or '').strip()
            # 尝试解析 JSON
            # 清理 markdown 代码块
            if '```json' in content:
                content = content.split('```json')[1].split('```')[0].strip()
            elif '```' in content:
                content = content.split('```')[1].split('```')[0].strip()
            return json.loads(content)
        except Exception as e:
            last_err = e
            time.sleep(2 * (attempt + 1))
    print(f'LLM失败: {last_err}')
    return None

def canonicalize(name):
    """实体名归一化"""
    import unicodedata
    name = unicodedata.normalize('NFKC', name)
    name = re.sub(r'[（(][^）)]*[）)]', '', name)  # 去括号注释
    name = re.sub(r'《|》', '', name)  # 去书名号
    name = re.sub(r'["""''`]', '', name)  # 去引号
    name = re.sub(r'\s+', '', name)  # 去空格
    # 词尾中文数字 -> 阿拉伯（简单映射）
    cn2ar = {'一':'1','二':'2','三':'3','四':'4','五':'5','六':'6','七':'7','八':'8','九':'9','十':'10'}
    def replace_cn(m):
        return cn2ar.get(m.group(1), m.group(0))
    name = re.sub(r'([一二三四五六七八九十])$', replace_cn, name)
    return name.strip()

def main():
    # 加载长句数据
    data = json.load(open('/tmp/ls_all.json', encoding='utf-8'))
    print(f'长句总数: {len(data)}')

    # 按 kid 分组
    kid_to_sentences = {}
    for item in data:
        for kid in item.get('source_refs', []):
            kid_to_sentences.setdefault(kid, []).append(item)

    print(f'文档数: {len(kid_to_sentences)}')

    # 实体注册表
    biz_registry = {}  # canonical_name -> {name, category, slug, folder_id, source_refs}
    rule_registry = {}  # canonical_summary -> {summary, rule_type, slug, folder_id, source_refs}

    # 处理每个文档
    for kid, sentences in kid_to_sentences.items():
        print(f'\n处理文档: {kid[:16]}... ({len(sentences)} 长句)')

        # 分批处理（每批10条）
        batch_size = 10
        for i in range(0, len(sentences), batch_size):
            batch = sentences[i:i+batch_size]
            texts = [s['body'][:200] for s in batch]

            result = llm_extract_entities(texts)
            if not result:
                print(f'  批次 {i//batch_size + 1} 失败')
                continue

            # 处理业务实体
            for ent in result.get('business_entities', []):
                name = ent.get('name', '').strip()
                if not name or len(name) < 2:
                    continue
                canonical = canonicalize(name)
                if canonical in STOPWORDS:
                    continue
                if canonical not in biz_registry:
                    biz_registry[canonical] = {
                        'name': name,
                        'category': ent.get('category', '制度概念'),
                        'source': ent.get('source', ''),
                        'kids': set(),
                    }
                biz_registry[canonical]['kids'].add(kid)

            # 处理规则实体
            for rule in result.get('rule_entities', []):
                summary = rule.get('summary', '').strip()
                if not summary or len(summary) < 2:
                    continue
                canonical = canonicalize(summary)
                if canonical not in rule_registry:
                    rule_registry[canonical] = {
                        'summary': summary,
                        'rule_type': rule.get('rule_type', 'RO-001 定义规则'),
                        'constraint': rule.get('constraint', ''),
                        'fields': rule.get('fields', {}),
                        'source': rule.get('source', ''),
                        'kids': set(),
                    }
                rule_registry[canonical]['kids'].add(kid)

            time.sleep(0.5)
            print(f'  批次 {i//batch_size + 1} 完成')

    print(f'\n抽取完成:')
    print(f'  业务实体: {len(biz_registry)}')
    print(f'  规则实体: {len(rule_registry)}')

    # 保存注册表
    with open('/tmp/biz_registry.json', 'w', encoding='utf-8') as f:
        json.dump(biz_registry, f, ensure_ascii=False, indent=1)
    with open('/tmp/rule_registry.json', 'w', encoding='utf-8') as f:
        json.dump(rule_registry, f, ensure_ascii=False, indent=1)
    print('注册表已保存')

if __name__ == '__main__':
    main()
