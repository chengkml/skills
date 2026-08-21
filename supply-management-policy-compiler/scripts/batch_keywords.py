#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量生成高频关键词（32文件：15正文+14通知+3附件）
严格按 keyword-page.md 模板
"""
import weknora_rpc as wr
import json, re, time, sys

wr.load_config()
wr.mcp_init()
KB = wr.KB

# 日志
LOG_PATH = '/tmp/batch_keywords.log'

def log(msg):
    with open(LOG_PATH, 'a', encoding='utf-8') as f:
        f.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")} {msg}\n')
    print(msg)

# 读取目录映射
with open('/tmp/family_folder_ids.json') as f:
    family_map = json.load(f)
with open('/tmp/version_folder_ids.json') as f:
    version_map = json.load(f)
with open('/tmp/leaf_folder_ids.json') as f:
    leaf_map = json.load(f)

# 32个文件清单：(kid, filename, family, version, version_code)
# version_code 用于 slug（如 A1-24、B1-18）
DOCS = [
    # 制度正文 15
    ("89067dd8-970e-4716-a1a3-e6beb61292b2", "A1 24 中国移动通信集团上海有限公司采购管理办法.docx", "中国移动通信集团上海有限公司采购管理办法", "A1 24版", "A1-24"),
    ("18af5267-9b73-4e2d-9e67-3e698920f28c", "A1 19 中国移动通信集团上海有限公司采购管理办法.docx", "中国移动通信集团上海有限公司采购管理办法", "A1 19版", "A1-19"),
    ("fa21ae91-f66c-47db-bdad-c93e5f8f3529", "B1 18 中国移动通信集团上海有限公司集中采购需求管理办法.doc", "中国移动通信集团上海有限公司集中采购需求管理办法", "B1 18版", "B1-18"),
    ("5d5cda82-929d-4ecf-8cf2-daa5a085cb21", "A2 24.9中国移动通信集团上海有限公司采购决策管理实施细则.doc", "中国移动通信集团上海有限公司采购决策管理实施细则", "A2 24.9版", "A2-24-9"),
    ("7342da79-1d2a-4692-8de1-6beaa7ce677e", "A2 18年，中国移动通信集团上海有限公司采购决策管理细则.doc", "中国移动通信集团上海有限公司采购决策管理实施细则", "A2 18年版", "A2-18"),
    ("efa8c52b-e728-47f1-bd77-9b46d1df05cb", "沪移供管部〔2025〕55号关于印发《中国移动通信集团上海有限公司采购决策管理实施细则》的通知.docx", "中国移动通信集团上海有限公司采购决策管理实施细则", "2025版", "2025"),
    ("767c0c88-68e4-495b-ae52-80a07e19d89b", "沪移供管部〔2025〕55号关于印发《中国移动通信集团上海有限公司采购决策管理实施细则》的通知.pdf", "中国移动通信集团上海有限公司采购决策管理实施细则", "2025版", "2025"),
    ("4356ee92-e156-43e0-a869-c432ef073a41", "中国移动通信集团上海有限公司采购决策管理实施细则.doc", "中国移动通信集团上海有限公司采购决策管理实施细则", "现行版", "现行"),
    ("265897db-0a6b-4e40-8a15-25ec152955db", "A2 附件1：中国移动通信集团上海有限公司采购决策管理细则（V2.0）.doc", "附件1：中国移动通信集团上海有限公司采购决策管理细则（V2.0）", "A2版", "A2"),
    ("fa03b64e-0d64-4158-b80e-49fa563d7d95", "中国移动通信集团上海有限公司采购需求管理实施细则.doc", "中国移动通信集团上海有限公司采购需求管理实施细则", "现行版", "现行"),
    ("54d6a1d5-c0fc-43e1-9bea-986ede2caba8", "沪移供管部〔2025〕89号关于修订印发《中国移动通信集团上海有限公司采购需求管理实施细则》的通知.docx", "中国移动通信集团上海有限公司采购需求管理实施细则", "2025版", "2025"),
    ("1fd8c389-1ba0-4a09-8a86-e5293c02446a", "沪移供管部〔2025〕89号关于修订印发《中国移动通信集团上海有限公司采购需求管理实施细则》的通知.pdf", "中国移动通信集团上海有限公司采购需求管理实施细则", "2025版", "2025"),
    ("8db53da1-de01-43f4-a84f-fc79003f2d85", "中国移动通信集团上海有限公司采购实施管理办法.docx", "中国移动通信集团上海有限公司采购实施管理办法", "现行版", "现行"),
    ("a48ca9fe-301b-45a6-b534-db620865bf77", "沪移供管部〔2025〕45号关于印发《中国移动通信集团上海有限公司采购实施管理办法》的通知.docx", "中国移动通信集团上海有限公司采购实施管理办法", "2025版", "2025"),
    ("04c29c9a-55f2-4637-8da3-bf8502014a9d", "沪移供管部〔2025〕45号关于印发《中国移动通信集团上海有限公司采购实施管理办法》的通知.pdf", "中国移动通信集团上海有限公司采购实施管理办法", "2025版", "2025"),
    # 通知 14
    ("16476789-4b89-471e-a548-9043a7cc003a", "中国移动通信集团上海有限公司集中采购执行管理细则.doc", "中国移动通信集团上海有限公司集中采购执行管理细则", "现行版", "现行"),
    ("b5d66639-25b5-474c-a9cb-6beaec550c15", "中国移动通信集团上海有限公司集中采购执行管理细则.doc", "中国移动通信集团上海有限公司集中采购执行管理细则", "现行版-2", "现行-2"),
    ("2348333a-d96e-44c5-ac03-a78b52945c87", "关于修订《中国移动通信集团上海有限公司集中采购执行管理细则》的通知.doc", "中国移动通信集团上海有限公司集中采购执行管理细则", "现行版", "现行"),
    ("e41ee033-e522-4497-aa62-a957591599f9", "关于修订《中国移动通信集团上海有限公司集中采购执行管理细则》的通知.pdf", "中国移动通信集团上海有限公司集中采购执行管理细则", "现行版", "现行"),
    ("20892454-5564-4346-ae6d-7b54cdca2a75", "中国移动通信集团上海有限公司框架协议订单管理细则.doc", "中国移动通信集团上海有限公司框架协议订单管理细则", "现行版", "现行"),
    ("46df549f-7e60-4bb9-b5d8-6bf3797acc3e", "中国移动通信集团上海有限公司框架协议订单管理细则.doc", "中国移动通信集团上海有限公司框架协议订单管理细则", "现行版-2", "现行-2"),
    ("eab25172-7768-41da-86fe-4da7ba175675", "关于修订《中国移动通信集团上海有限公司框架协议订单管理细则》的通知.doc", "中国移动通信集团上海有限公司框架协议订单管理细则", "现行版", "现行"),
    ("53268890-03e7-41bc-9c3b-9ef4644add41", "关于修订《中国移动通信集团上海有限公司框架协议订单管理细则》的通知.pdf", "中国移动通信集团上海有限公司框架协议订单管理细则", "现行版", "现行"),
    ("efd2bd8c-a5d6-4b89-b33a-5c857d5f6cc6", "中国移动通信集团上海有限公司集中采购实施细则.docx", "中国移动通信集团上海有限公司集中采购实施细则", "现行版", "现行"),
    ("bee66d83-2b41-4409-bcbc-348f4dad06aa", "C9 18 中国移动通信集团上海有限公司简易采购实施细则.docx", "中国移动通信集团上海有限公司简易采购实施细则", "C9 18版", "C9-18"),
    ("fd5dd1e6-a666-4c7b-bd26-1f6ef0cf81ef", "关于印发《中国移动通信集团上海有限公司采购需求管理实施细则》的通知.pdf", "中国移动通信集团上海有限公司采购需求管理实施细则", "现行版", "现行"),
    ("2040c6e4-8ba2-41e5-ace3-0af77be1379c", "关于印发《中国移动通信集团上海有限公司采购需求管理实施细则》的通知.doc", "中国移动通信集团上海有限公司采购需求管理实施细则", "现行版", "现行"),
    ("f0b1a8b2-a99e-444b-be54-31e37f7ab97e", "供管通〔2025〕72号关于明确部分不纳入采购管理范围的事项的通知.pdf", "供管通〔2025〕72号关于明确部分不纳入采购管理范围的事项的通知", "2025版", "2025"),
    ("14bc0931-628c-415c-a343-8b01bbba998d", "供管通〔2025〕72号关于明确部分不纳入采购管理范围的事项的通知.doc", "供管通〔2025〕72号关于明确部分不纳入采购管理范围的事项的通知", "2025版", "2025"),
    # 附件 3
    ("c7850d99-ec29-4a62-a2aa-76064aca5261", "附件.采购方案决策应包含的内容.docx", "附件.采购方案决策应包含的内容", "现行", "现行"),
    ("ee6a5c8b-69ce-4333-a273-7d1320a6292c", "附件1.直接采购方式适用条件和适用场景.docx", "附件1.直接采购方式适用条件和适用场景", "现行", "现行"),
    ("ec43999f-98c2-4228-8f0d-5c73f93a425d", "附件2.领导人员违规干预采购情况记录表.docx", "附件2.领导人员违规干预采购情况记录表", "现行", "现行"),
]

# 停用词表（来自 extract_keywords.py）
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

def clean_chunk_text(text):
    text = re.sub(r'\[([^\]]*)\]\(#[^)]*\)', r'\1', text)
    lines = [ln for ln in text.splitlines() if ln.strip() and not re.fullmatch(r'\d+', ln.strip())]
    return '\n'.join(lines)

def extract_keywords(text, top_n=15):
    """用正则提取高频中文词（替代jieba）"""
    # 提取连续中文词（2-8字）
    words = re.findall(r'[\u4e00-\u9fff]{2,8}', text)
    # 过滤停用词
    words = [w for w in words if w not in STOPWORDS]
    # 频次统计
    from collections import Counter
    freq = Counter(words)
    # 取 Top N，频次>=2
    keywords = []
    for w, c in freq.most_common():
        if c < 2:
            break
        keywords.append((w, c))
        if len(keywords) >= top_n:
            break
    return keywords

def find_longsentences_for_keyword(kid, keyword, ls_id):
    """查找包含关键词的长句页"""
    try:
        r = wr.tool_call('list_wiki_pages', {"kb_id": KB, "page": 1, "page_size": 100, "folder_id": ls_id})
        pages = r.get('pages') or []
        matches = []
        for p in pages:
            content = p.get('content', '') or ''
            if keyword in content:
                # 提取关键词上下文（前后各30字）
                idx = content.find(keyword)
                context = content[max(0, idx-30): idx + len(keyword) + 30]
                matches.append({
                    'slug': p.get('slug'),
                    'title': p.get('title'),
                    'context': context,
                })
            if len(matches) >= 5:
                break
        return matches
    except Exception as e:
        return []

def process_file(kid, fname, family, version, version_code):
    fam_id = family_map.get(family)
    ver_id = version_map.get(family, {}).get(version)
    if not fam_id or not ver_id:
        log(f'  跳过 {fname}: 找不到目录映射 fam={family} ver={version}')
        return 0
    kw_id = leaf_map.get(fam_id, {}).get(ver_id, {}).get('高频关键词')
    ls_id = leaf_map.get(fam_id, {}).get(ver_id, {}).get('长句原文')
    if not kw_id:
        log(f'  跳过 {fname}: 找不到高频关键词目录')
        return 0

    # 拉取chunks
    chunks = []
    page = 1
    while True:
        r = wr.list_chunks(kid, kb_id=KB, page=page, page_size=100)
        data = r.get('data') or []
        chunks.extend(data)
        if len(data) < 100:
            break
        page += 1

    if not chunks:
        log(f'  跳过 {fname}: 无chunks')
        return 0

    # 清洗合并
    texts = []
    for c in chunks:
        t = c.get('content','') or ''
        t = clean_chunk_text(t)
        if t.strip():
            texts.append(t)
    full = '\n'.join(texts)

    # 提取关键词
    keywords = extract_keywords(full, top_n=15)
    log(f'  {fname}: chunks={len(chunks)}, 关键词={len(keywords)}')

    # 批量创建关键词页
    created = 0
    failed = []
    for idx, (word, freq) in enumerate(keywords, 1):
        # slug: keyword/<版本标识>-<关键词>
        slug = f'keyword/{version_code}-{word}'
        
        # title: 关键词
        title = word
        
        # 查找关联长句
        matches = find_longsentences_for_keyword(kid, word, ls_id) if ls_id else []
        
        # 构建原文出现位置表格
        if matches:
            rows = []
            for i, m in enumerate(matches, 1):
                rows.append(f'| {i} | [[{m["slug"]}|{m["context"]}**{word}**]] |')
            table = '\n'.join(rows)
        else:
            table = '| - | 暂无关联长句 |'
        
        content = f'''# {word}

`slug: {slug}`

本关键词出现在该版本长句原文中 **{freq}** 次。

## 原文出现位置

| 序号 | 关联原文 |
|------|----------|
{table}
'''
        
        try:
            res = wr.tool_call('create_wiki_page', {
                "kb_id": KB,
                "slug": slug,
                "title": title,
                "content": content,
                "page_type": "concept",
                "folder_id": kw_id,
                "source_refs": [kid],
            })
            if res.get('isError') or 'error' in str(res).lower():
                failed.append((slug, str(res)[:100]))
            else:
                created += 1
        except Exception as e:
            failed.append((slug, str(e)[:100]))
        
        if idx % 5 == 0:
            time.sleep(0.2)
    
    if failed:
        log(f'  失败 {len(failed)} 条: {failed[:3]}')
    log(f'  成功创建 {created}/{len(keywords)} 个关键词')
    return created

# 主流程
if __name__ == '__main__':
    start = time.time()
    total_created = 0
    
    for kid, fname, family, version, version_code in DOCS:
        log(f'\n处理: {family}/{version} - {fname}')
        try:
            n = process_file(kid, fname, family, version, version_code)
            total_created += n
        except Exception as e:
            log(f'  异常: {e}')
        time.sleep(0.5)
    
    elapsed = time.time() - start
    log(f'\n全部完成: 共创建 {total_created} 个关键词，耗时 {elapsed:.1f}s')
    print(f'\n日志: {LOG_PATH}')
