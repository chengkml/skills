#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""填充实体页占位符（2026-08-19 新增，供管新 KB 实测沉淀）。

背景：重建完成后，entity-b 页的「关键规则」「关联实体」常为占位符
（`（待关联规则实体）` / `（待补充）`），entity-r 页可能缺「所属文档」反向链接。
现成的 rebuild_key_rules.py 解析旧版 `## 规则明细` 表，与 2026-08-19 新模板
`## 规则结构`（结构化字段）不匹配，故新增本脚本。

功能（按 2026-08-19 模板规范）：
1. 解析全部 entity-r 页的「约束对象」字段（`[[entity-b-xxx|对象名]]` 或纯文本）
   与「规则结构」节内容
2. 对每个 entity-b 页：
   - 「关键规则」表：由约束对象==本实体的规则实体反向推导填充
     （`| [[entity-r-xxx|规则名]] | 规则结构内容 | 《文件》 |`，规则结构内容取
     主体/条件/动作等字段拼接，去掉重复书名号/来源）
   - 「关联实体」表：**移除规则实体行**（规则关系已由关键规则表承载，坑 27；
     业务实体间 26 类关系需 LLM 抽取，脚本不自动编造），占位符行删除，
     保留表头
   - 末尾追加 `**所属文档**：[[summary/xxx|文档摘要]]`（缺失时）
3. 对每个 entity-r 页：追加所属文档（缺失时）
4. 幂等：已有真实内容的表/链接不重复处理

用法：
    python fill_entity_placeholders.py <kid> --kb <kb_id> \
        --summary-slug summary/<md5(kid)> --summary-title <文档摘要标题>

依赖：weknora_rpc.py（同目录）。注意 update_wiki_page 必须带
folder_id + source_refs + aliases（坑 1），status/page_type 读回原值带上（坑 1 补充）。
"""
import sys
import re
import os
import argparse
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weknora_rpc as wr


KEYRULE_RE = re.compile(r'## 关键规则\n+(.*?)(?=\n## |\Z)', re.S)
REL_RE = re.compile(r'## 关联实体\n+(.*?)(?=\n## |\Z)', re.S)


def fetch_all_pages(kb):
    pages, page = [], 1
    while True:
        r = wr.tool_call('list_wiki_pages', {'kb_id': kb, 'page': page, 'page_size': 100})
        ps = r.get('pages') or []
        pages.extend(ps)
        if len(ps) < 100:
            break
        page += 1
    return pages


def parse_rule(rp):
    """解析规则实体页 → (约束对象名, 规则结构文本, 原文关联文本)。"""
    c = rp.get('content') or ''
    obj = ''
    m = re.search(r'\| 约束对象 \| (.*?) \|', c)
    if m:
        raw = m.group(1).strip()
        lm = re.search(r'\[\[([^|\]]+)\|([^\]]+)\]\]', raw)
        obj = lm.group(2) if lm else raw
    struct_m = re.search(r'## 规则结构\n+(.*?)(?=\n## |\Z)', c, re.S)
    struct_text = ''
    if struct_m:
        parts = []
        for line in struct_m.group(1).strip().split('\n'):
            line = line.strip().lstrip('-').strip()
            if line and not line.startswith('##'):
                parts.append(line)
        struct_text = '；'.join(parts)
    return obj, struct_text


def build_key_rules_table(rule_rows, file_cn):
    lines = ['## 关键规则', '', '| 规则类型 | 内容 | 来源 |', '|---|---|---|']
    for r_slug, r_title, struct_text in rule_rows:
        lines.append('| [[%s|%s]] | %s | %s |' % (r_slug, r_title, struct_text, file_cn))
    return '\n'.join(lines) + '\n'


def update_page(kb, p, new_content):
    args = {
        'kb_id': kb, 'slug': p.get('slug'), 'title': p.get('title'),
        'content': new_content,
        'folder_id': p.get('folder_id'),
        'folder_ids': p.get('folder_ids') or [p.get('folder_id')],
        'source_refs': p.get('source_refs') or [],
        'aliases': p.get('aliases') or [],
        'status': p.get('status') or 'published',
        'page_type': p.get('page_type') or p.get('slug', '').split('/')[0],
    }
    u = wr.tool_call('update_wiki_page', args)
    return not u.get('isError'), u


def main():
    ap = argparse.ArgumentParser(description='填充实体页占位符 + 追加所属文档')
    ap.add_argument('kid', help='目标文档 knowledge_id（完整 UUID）')
    ap.add_argument('--kb', default=None, help='知识库 id（默认 wr.KB）')
    ap.add_argument('--summary-slug', required=True, help='所属文档摘要页 slug，如 summary/<md5(kid)>')
    ap.add_argument('--summary-title', default='文档摘要', help='所属文档摘要页标题（链接显示名）')
    ap.add_argument('--no-remove-rule-rel', action='store_true',
                    help='不从关联实体表移除规则实体行（默认移除，坑 27）')
    args = ap.parse_args()

    wr.load_config()
    kb = args.kb or wr.KB
    if not kb:
        print('请设置 --kb 或技能 config.yaml 的 weknora.kb_id')
        sys.exit(1)
    wr.KB = kb
    wr.mcp_init()

    pages = fetch_all_pages(kb)
    ents = {p['slug']: p for p in pages
            if (p.get('slug', '').startswith('entity-b-') or p.get('slug', '').startswith('entity-r-'))
            and not p.get('deleted_at')
            and p.get('source_refs') and args.kid in p['source_refs']}
    rules = {s: p for s, p in ents.items() if s.startswith('entity-r-')}
    bizs = {s: p for s, p in ents.items() if s.startswith('entity-b-')}
    print(f'本文件 规则实体: {len(rules)}, 业务实体: {len(bizs)}')

    # 规则实体 → (约束对象, 规则结构)
    rule_info = {s: parse_rule(p) for s, p in rules.items()}
    rules_by_biz = defaultdict(list)  # 对象名 -> [(rule_slug, rule_title, struct_text)]
    for r_slug, (obj, st) in rule_info.items():
        if obj:
            rules_by_biz[obj].append((r_slug, rules[r_slug].get('title', ''), st))

    backlink = '\n\n**所属文档**：[[%s|%s]]\n' % (args.summary_slug, args.summary_title)
    fixed_b, fixed_r = 0, 0

    for b_slug, bp in bizs.items():
        b_title = bp.get('title', '')
        c = bp.get('content') or ''
        changed = False

        # 1) 关键规则表（占位符才填）
        if '（待关联规则实体）' in c or '（待补充）' in c:
            rows = rules_by_biz.get(b_title, [])
            if rows:
                # 来源制度从页面基本信息表提取更稳
                m = re.search(r'\| 来源制度 \| (.*?) \|', c)
                file_cn = m.group(1).strip() if m else '《中国移动通信集团上海有限公司采购需求管理实施细则.doc》'
                new_table = build_key_rules_table(rows, file_cn)
                m2 = KEYRULE_RE.search(c)
                if m2:
                    c = c[:m2.start()] + new_table + c[m2.end():]
                else:
                    idx = c.find('## 关联实体')
                    if idx >= 0:
                        c = c[:idx] + new_table + '\n' + c[idx:]
                    else:
                        c = c.rstrip() + '\n\n' + new_table
                changed = True

        # 2) 关联实体表：移除规则实体行 + 占位符行（保留表头与标题）
        #    兼容两种情况：`## 关联实体` 标题存在 / 标题被误删只剩表头（补回标题）
        if not args.no_remove_rule_rel:
            m3 = REL_RE.search(c)
            had_title = True
            if not m3:
                # 标题缺失：从表头行开始匹配
                m3 = re.search(r'(\| 关联实体 \|.*\n\|[-| ]+\n.*?)(?=\n## |\Z)', c, re.S)
                had_title = False
            if m3:
                section = m3.group(1)
                new_lines = []
                for line in section.split('\n'):
                    stripped = line.strip()
                    if not stripped or stripped.startswith('| ---') or stripped.startswith('|--'):
                        new_lines.append(line)
                        continue
                    # 表格行：若包含 entity-r- 链接或占位符 → 跳过
                    if re.search(r'\[\[entity-r-', line) or '待补充' in line:
                        continue
                    new_lines.append(line)
                new_section = ('## 关联实体\n\n' if not had_title else '') + '\n'.join(new_lines).lstrip('\n')
                if new_section.strip() != section.strip():
                    c = c[:m3.start()] + new_section + c[m3.end():]
                    changed = True

        # 3) 所属文档
        if '**所属文档**' not in c:
            c = c.rstrip() + backlink
            changed = True

        if changed:
            ok, u = update_page(kb, bp, c)
            if not ok:
                print(f'  ❌ {b_slug}: {str(u)[:120]}')
            else:
                fixed_b += 1

    # 收集本文件长句页（用于补 entity-r 原文关联）
    ls_pages = {p['slug']: p for p in pages
                if p.get('slug', '').startswith('longsentence/')
                and not p.get('deleted_at')
                and p.get('source_refs') and args.kid in p['source_refs']}

    for r_slug, rp in rules.items():
        c = rp.get('content') or ''
        changed = False

        # 1) 原文关联：若有（待补充），按标题匹配长句
        if '（待补充）' in c:
            r_title = rp.get('title', '')
            # 策略：先精确匹配标题，再核心词匹配
            matched = []
            for ls_slug, lsp in ls_pages.items():
                ls_title = lsp.get('title', '')
                ls_text = lsp.get('content', '')
                # 去掉 markdown 标题
                ls_body = re.sub(r'^# .+\n\n', '', ls_text, count=1)
                if r_title in ls_title or r_title in ls_body:
                    matched.append((ls_slug, ls_title))
                elif len(matched) < 3:
                    # 核心词匹配：去掉实体名后缀查标题
                    for suf in ['规则', '原则', '要求', '说明', '定义', '流程',
                                '规定', '办法', '制度', '条件', '约束', '审批',
                                '决策', '职责', '引用', '例外', '时间', '金钱',
                                '版本', '模式', '情形', '事项', '工作']:
                        if r_title.endswith(suf) and len(r_title) > len(suf) + 1:
                            core = r_title[:-len(suf)]
                            if core in ls_title or core in ls_body:
                                matched.append((ls_slug, ls_title))
                                break
                if len(matched) >= 3:
                    break
            if matched:
                ls_section = '\n'.join(f'- [[{s}|{t}]]' for s, t in matched)
                # 替换原文关联节
                new_c = re.sub(
                    r'## 原文关联\n\n- （待补充）',
                    f'## 原文关联\n\n{ls_section}',
                    c
                )
                if new_c != c:
                    c = new_c
                    changed = True

        # 2) 所属文档
        if '**所属文档**' not in c:
            c = c.rstrip() + backlink
            changed = True

        if changed:
            ok, u = update_page(kb, rp, c)
            if not ok:
                print(f'  ❌ {r_slug}: {str(u)[:120]}')
            else:
                fixed_r += 1

    print(f'业务实体页完善: {fixed_b}/{len(bizs)}，规则实体页追加所属文档: {fixed_r}/{len(rules)}')
    print('完成。之后执行 wiki_rebuild_links + wiki_lint 验证。')


if __name__ == '__main__':
    main()