#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量生成长句原文（32文件：15正文+14通知+3附件）
严格按 longsentence-page.md 模板
"""
import weknora_rpc as wr
import json, re, hashlib, time, sys, os

wr.load_config()
wr.mcp_init()
KB = wr.KB

# 日志
LOG_PATH = '/tmp/batch_longsentences.log'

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

# 32个文件清单：(kid, filename, family, version)
DOCS = [
    # 制度正文 15
    ("89067dd8-970e-4716-a1a3-e6beb61292b2", "A1 24 中国移动通信集团上海有限公司采购管理办法.docx", "中国移动通信集团上海有限公司采购管理办法", "A1 24版"),
    ("18af5267-9b73-4e2d-9e67-3e698920f28c", "A1 19 中国移动通信集团上海有限公司采购管理办法.docx", "中国移动通信集团上海有限公司采购管理办法", "A1 19版"),
    ("fa21ae91-f66c-47db-bdad-c93e5f8f3529", "B1 18 中国移动通信集团上海有限公司集中采购需求管理办法.doc", "中国移动通信集团上海有限公司集中采购需求管理办法", "B1 18版"),
    ("5d5cda82-929d-4ecf-8cf2-daa5a085cb21", "A2 24.9中国移动通信集团上海有限公司采购决策管理实施细则.doc", "中国移动通信集团上海有限公司采购决策管理实施细则", "A2 24.9版"),
    ("7342da79-1d2a-4692-8de1-6beaa7ce677e", "A2 18年，中国移动通信集团上海有限公司采购决策管理细则.doc", "中国移动通信集团上海有限公司采购决策管理实施细则", "A2 18年版"),
    ("efa8c52b-e728-47f1-bd77-9b46d1df05cb", "沪移供管部〔2025〕55号关于印发《中国移动通信集团上海有限公司采购决策管理实施细则》的通知.docx", "中国移动通信集团上海有限公司采购决策管理实施细则", "2025版"),
    ("767c0c88-68e4-495b-ae52-80a07e19d89b", "沪移供管部〔2025〕55号关于印发《中国移动通信集团上海有限公司采购决策管理实施细则》的通知.pdf", "中国移动通信集团上海有限公司采购决策管理实施细则", "2025版"),
    ("4356ee92-e156-43e0-a869-c432ef073a41", "中国移动通信集团上海有限公司采购决策管理实施细则.doc", "中国移动通信集团上海有限公司采购决策管理实施细则", "现行版"),
    ("265897db-0a6b-4e40-8a15-25ec152955db", "A2 附件1：中国移动通信集团上海有限公司采购决策管理细则（V2.0）.doc", "附件1：中国移动通信集团上海有限公司采购决策管理细则（V2.0）", "A2版"),
    ("fa03b64e-0d64-4158-b80e-49fa563d7d95", "中国移动通信集团上海有限公司采购需求管理实施细则.doc", "中国移动通信集团上海有限公司采购需求管理细则", "现行版"),
    ("54d6a1d5-c0fc-43e1-9bea-986ede2caba8", "沪移供管部〔2025〕89号关于修订印发《中国移动通信集团上海有限公司采购需求管理实施细则》的通知.docx", "中国移动通信集团上海有限公司采购需求管理细则", "2025版"),
    ("1fd8c389-1ba0-4a09-8a86-e5293c02446a", "沪移供管部〔2025〕89号关于修订印发《中国移动通信集团上海有限公司采购需求管理实施细则》的通知.pdf", "中国移动通信集团上海有限公司采购需求管理细则", "2025版"),
    ("8db53da1-de01-43f4-a84f-fc79003f2d85", "中国移动通信集团上海有限公司采购实施管理办法.docx", "中国移动通信集团上海有限公司采购实施管理办法", "现行版"),
    ("a48ca9fe-301b-45a6-b534-db620865bf77", "沪移供管部〔2025〕45号关于印发《中国移动通信集团上海有限公司采购实施管理办法》的通知.docx", "中国移动通信集团上海有限公司采购实施管理办法", "2025版"),
    ("04c29c9a-55f2-4637-8da3-bf8502014a9d", "沪移供管部〔2025〕45号关于印发《中国移动通信集团上海有限公司采购实施管理办法》的通知.pdf", "中国移动通信集团上海有限公司采购实施管理办法", "2025版"),
    # 通知 14
    ("16476789-4b89-471e-a548-9043a7cc003a", "中国移动通信集团上海有限公司集中采购执行管理细则.doc", "中国移动通信集团上海有限公司集中采购执行管理细则", "现行版"),
    ("b5d66639-25b5-474c-a9cb-6beaec550c15", "中国移动通信集团上海有限公司集中采购执行管理细则.doc", "中国移动通信集团上海有限公司集中采购执行管理细则", "现行版-2"),
    ("2348333a-d96e-44c5-ac03-a78b52945c87", "关于修订《中国移动通信集团上海有限公司集中采购执行管理细则》的通知.doc", "中国移动通信集团上海有限公司集中采购执行管理细则", "现行版"),
    ("e41ee033-e522-4497-aa62-a957591599f9", "关于修订《中国移动通信集团上海有限公司集中采购执行管理细则》的通知.pdf", "中国移动通信集团上海有限公司集中采购执行管理细则", "现行版"),
    ("20892454-5564-4346-ae6d-7b54cdca2a75", "中国移动通信集团上海有限公司框架协议订单管理细则.doc", "中国移动通信集团上海有限公司框架协议订单管理细则", "现行版"),
    ("46df549f-7e60-4bb9-b5d8-6bf3797acc3e", "中国移动通信集团上海有限公司框架协议订单管理细则.doc", "中国移动通信集团上海有限公司框架协议订单管理细则", "现行版-2"),
    ("eab25172-7768-41da-86fe-4da7ba175675", "关于修订《中国移动通信集团上海有限公司框架协议订单管理细则》的通知.doc", "中国移动通信集团上海有限公司框架协议订单管理细则", "现行版"),
    ("53268890-03e7-41bc-9c3b-9ef4644add41", "关于修订《中国移动通信集团上海有限公司框架协议订单管理细则》的通知.pdf", "中国移动通信集团上海有限公司框架协议订单管理细则", "现行版"),
    ("efd2bd8c-a5d6-4b89-b33a-5c857d5f6cc6", "中国移动通信集团上海有限公司集中采购实施细则.docx", "中国移动通信集团上海有限公司集中采购实施细则", "现行版"),
    ("bee66d83-2b41-4409-bcbc-348f4dad06aa", "C9 18 中国移动通信集团上海有限公司简易采购实施细则.docx", "中国移动通信集团上海有限公司简易采购实施细则", "C9 18版"),
    ("fd5dd1e6-a666-4c7b-bd26-1f6ef0cf81ef", "关于印发《中国移动通信集团上海有限公司采购需求管理实施细则》的通知.pdf", "中国移动通信集团上海有限公司采购需求管理细则", "现行版"),
    ("2040c6e4-8ba2-41e5-ace3-0af77be1379c", "关于印发《中国移动通信集团上海有限公司采购需求管理实施细则》的通知.doc", "中国移动通信集团上海有限公司采购需求管理细则", "现行版"),
    ("f0b1a8b2-a99e-444b-be54-31e37f7ab97e", "供管通〔2025〕72号关于明确部分不纳入采购管理范围的事项的通知.pdf", "供管通〔2025〕72号关于明确部分不纳入采购管理范围的事项的通知", "2025版"),
    ("14bc0931-628c-415c-a343-8b01bbba998d", "供管通〔2025〕72号关于明确部分不纳入采购管理范围的事项的通知.doc", "供管通〔2025〕72号关于明确部分不纳入采购管理范围的事项的通知", "2025版"),
    # 附件 3
    ("c7850d99-ec29-4a62-a2aa-76064aca5261", "附件.采购方案决策应包含的内容.docx", "附件.采购方案决策应包含的内容", "现行"),
    ("ee6a5c8b-69ce-4333-a273-7d1320a6292c", "附件1.直接采购方式适用条件和适用场景.docx", "附件1.直接采购方式适用条件和适用场景", "现行"),
    ("ec43999f-98c2-4228-8f0d-5c73f93a425d", "附件2.领导人员违规干预采购情况记录表.docx", "附件2.领导人员违规干预采购情况记录表", "现行"),
]

# 噪音过滤规则（与 extract_long_sentences.py 一致）
ENDING_WEAK = re.compile(r'(的|了|在|与|和|或|等|为|以|按|按照|根据)$')
FRAGMENT_PREFIXES = [
    '何改变、细化', '子文件与纸质文件不一致', '购活动的采购需求', '的供应商信息',
    '（二）发布采购信息', '行采购结果确认', '《中共中国移动通信集团', '的潜在供应商信息',
    '的采购需求。', '的采购活动。',
]

def clean_chunk_text(text):
    text = re.sub(r'\[([^\]]*)\]\(#[^)]*\)', r'\1', text)
    lines = [ln for ln in text.splitlines() if ln.strip() and not re.fullmatch(r'\d+', ln.strip())]
    return '\n'.join(lines)

def auto_noise_reason(s):
    t = s.strip()
    nt = re.sub(r'[*#\s《》|—-]', '', t)
    if len(nt) <= 1:
        return '单字符/纯标点'
    if t.startswith('**') and ('章' in t[:20]) and len(nt) < 60:
        return '章节标题/封面混合行'
    if t.strip().startswith('#') and len(nt) < 30:
        return '章节标题'
    if re.fullmatch(r'\d+[\.、．]?[一二三四五六七八九十]?[\u4e00-\u9fff]{0,6}[。；;]?', nt) and len(nt) <= 8:
        return '纯编号枚举项'
    if t.strip().startswith('**') and len(nt) < 30:
        return '标题混合短行'
    for frag in FRAGMENT_PREFIXES:
        if t.strip().startswith(frag) or nt == frag:
            return '断句碎片'
    if len(t) < 15 and not re.search(r'[。！？；;]$', t):
        return '残句（短且无句末标点）'
    if ENDING_WEAK.search(nt) and len(t) < 30:
        return '连接词结尾残句'
    return None

def split_sentences(full_text):
    text = re.sub(r'\s+', '', full_text)
    parts = re.split(r'(?<=[。！？；;])', text)
    return [p.strip() for p in parts if p.strip()]

def process_file(kid, fname, family, version, candidates_dir=None):
    # 获取目录ID
    fam_id = family_map.get(family)
    ver_id = version_map.get(family, {}).get(version)
    if not fam_id or not ver_id:
        log(f'  跳过 {fname}: 找不到目录映射 fam={family} ver={version}')
        return 0
    ls_id = leaf_map.get(fam_id, {}).get(ver_id, {}).get('长句原文')
    if not ls_id:
        log(f'  跳过 {fname}: 找不到长句原文目录')
        return 0

    # 拉取chunks（v2 模式只需要 chunks 数量统计；候选来自 v2 脚本输出）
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

    # v2 模式：从 candidates.json 读（text + LLM title）
    if candidates_dir:
        cand_path = os.path.join(candidates_dir, f'{kid}.candidates.json')
        if not os.path.exists(cand_path):
            log(f'  跳过 {fname}: v2 候选不存在 {cand_path}')
            return 0
        with open(cand_path, encoding='utf-8') as f:
            cands = json.load(f)
        kept = [(c['text'], c.get('title') or c['text'][:40]) for c in cands]
        log(f'  {fname}: v2 候选={len(cands)} 条（含 LLM 标题）')
    else:
        # 旧模式：内部切分 + 噪音过滤
        texts = []
        for c in chunks:
            t = c.get('content','') or ''
            t = clean_chunk_text(t)
            if t.strip():
                texts.append(t)
        full = '\n'.join(texts)
        sentences = split_sentences(full)
        seen = set()
        kept = []
        for s in sentences:
            norm = re.sub(r'[*#\s《》|—-]', '', s)
            if norm in seen:
                continue
            reason = auto_noise_reason(s)
            if reason:
                continue
            seen.add(norm)
            kept.append((s, s[:40].replace('\n', '').replace('**', '')))
        log(f'  {fname}: chunks={len(chunks)}, 长句候选={len(sentences)}, 保留={len(kept)}')

    # 批量创建
    created = 0
    failed = []
    for idx, (text, title) in enumerate(kept, 1):
        # slug: longsentence/<md5(kid)[:10]>-<md5(text)[:8]>
        kid_prefix = hashlib.md5(kid.encode()).hexdigest()[:10]
        text_prefix = hashlib.md5(text.encode()).hexdigest()[:8]
        slug = f'longsentence/{kid_prefix}-{text_prefix}'
        title = title.replace('\n', '').replace('**', '')

        # content: 标题 + 原文全文 + 相关关键词占位
        content = f'# {title}\n\n{text}\n\n**相关关键词**：（待补）'

        try:
            res = wr.tool_call('create_wiki_page', {
                "kb_id": KB,
                "slug": slug,
                "title": title,
                "content": content,
                "page_type": "original_sentence",
                "folder_id": ls_id,
                "source_refs": [kid],
            })
            if res.get('isError') or 'error' in str(res).lower():
                failed.append((slug, str(res)[:100]))
            else:
                created += 1
        except Exception as e:
            failed.append((slug, str(e)[:100]))

        # 避免请求过快
        if idx % 10 == 0:
            time.sleep(0.3)
    
    if failed:
        log(f'  失败 {len(failed)} 条: {failed[:3]}')
    log(f'  成功创建 {created}/{len(kept)} 条长句')
    return created

# 主流程
if __name__ == '__main__':
    # --candidates-dir <目录>：v2 模式，从该目录读 <kid>.candidates.json（含 LLM 标题）
    candidates_dir = None
    if '--candidates-dir' in sys.argv:
        candidates_dir = sys.argv[sys.argv.index('--candidates-dir') + 1]
        print(f'v2 模式：候选目录 {candidates_dir}')
    start = time.time()
    total_created = 0
    
    for kid, fname, family, version in DOCS:
        log(f'\n处理: {family}/{version} - {fname}')
        try:
            n = process_file(kid, fname, family, version, candidates_dir)
            total_created += n
        except Exception as e:
            log(f'  异常: {e}')
        time.sleep(0.5)
    
    elapsed = time.time() - start
    log(f'\n全部完成: 共创建 {total_created} 条长句，耗时 {elapsed:.1f}s')
    print(f'\n日志: {LOG_PATH}')
