#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""长句原文拆分（语义版）：合并换行 → 只按标点切分 → 无长度阈值。

规则（2026-08-13 修订，含自动噪音过滤）：
  1. 先合并换行（\n 不是句子边界，避免把长句拦腰截断）
  2. 只按句末标点 [。！？；;] 切分（保留标点）
  3. 不做长度过滤——由 LLM 基于语义完整性/有意义性筛选：
     - 保留：语义完整（主谓宾完整、有明确表述）且有信息量的句子
     - 剔除：章节标题、目录行、以连接词/助词结尾的残句、
       纯编号残留（"1." "（一）" 等）、无实义片段
  4. 脚本输出候选句 + 元信息，供 LLM 逐句判定（keep: true/false）
  5. --auto-filter 可自动预标噪音（keep=false + reason），
     规则来自 2026-08-13 批量重建 f03/f05 实测沉淀：
     - 封面/章节标题混合行（** 开头且含章字且短）
     - 纯编号枚举项（"2.询比；" "1.招标；" 等 ≤8 字）
     - 标题混合短行（** 开头且 <30 字）
     - 断句碎片（已知碎片前缀，如"何改变、细化"）
     - 单字符/纯标点
     - 重复段（norm 去空白/标记后相同，保留第一条）

Usage:
    python extract_long_sentences.py <kid>_chunks.json [-o candidates.json] [--min-len 0] [--auto-filter]
    # --min-len 可设软下限（如 50）过滤明显碎片，默认 0 不过滤
    # --auto-filter 自动预标噪音（推荐；LLM 判定时只处理 keep=None 的）

输出: candidates.json
    [{text, md5_text, len, has_ending_punct, lead_no, keep, reason}]
    keep: true/false（--auto-filter 预标）/ None（待 LLM 判定）
"""
import hashlib
import json
import re
import sys

ENDING = '。！？；;'

# 断句碎片前缀（doc 解析把长段落拦腰截断的已知残留，2026-08-13 f03/f05 实测）
FRAGMENT_PREFIXES = [
    '何改变、细化', '子文件与纸质文件不一致', '购活动的采购需求', '的供应商信息',
    '（二）发布采购信息', '行采购结果确认', '《中共中国移动通信集团', '的潜在供应商信息',
    '的采购需求。', '的采购活动。',
]


def clean_chunk_text(text):
    """与 weknora_rpc.clean_chunk_text 一致的清洗。"""
    text = re.sub(r'\[([^\]]*)\]\(#[^)]*\)', r'\1', text)  # [..](#_Toc..) -> ..
    lines = [ln for ln in text.splitlines()
             if ln.strip() and not re.fullmatch(r'\[\d+\]', ln.strip())]
    return '\n'.join(lines)


def split_sentences(full_text, min_len=0):
    """合并换行后按句末标点切分。"""
    text = re.sub(r'\s+', '', full_text)   # 合并所有换行/空白（含标点后空格）
    parts = re.split(r'(?<=[。！？；;])', text)
    out = []
    for p in parts:
        s = p.strip()
        if not s:
            continue
        if len(s) < min_len:
            continue
        out.append(s)
    return out


def lead_no(s):
    """提取句首序号（1. / （一） / 第一条 等），无则返回 ''。"""
    m = re.match(r'^(\d+[\.、．]|（[一二三四五六七八九十\d]+）|第[一二三四五六七八九十百千\d]+[章节条款])', s)
    return m.group(1) if m else ''


def md5(s):
    return hashlib.md5(s.encode('utf-8')).hexdigest()


def norm(t):
    """归一化：去 markdown 标记、书名号、空白。"""
    return re.sub(r'[*#\s《》|—-]', '', t)


def auto_noise_reason(s):
    """自动判定候选句是否噪音。返回 reason 字符串；非噪音返回 None。
    规则沉淀自 2026-08-13 f03/f05 批量重建（274→261 / 304→284）。"""
    t = s
    nt = norm(t)
    # 单字符/纯标点
    if len(nt) <= 1:
        return '单字符/纯标点'
    # 封面/章节标题混合行（** 开头且含章字且短）
    if t.startswith('**') and ('章' in t[:20]) and len(nt) < 60:
        return '章节标题/封面混合行'
    # 纯章节标题行
    if t.strip().startswith('#') and len(nt) < 30:
        return '章节标题'
    # 纯编号枚举项（如 "2.询比；" "1.招标；"，≤8 字）
    if re.fullmatch(r'\d+[\.、．]?[一二三四五六七八九十]?[\u4e00-\u9fff]{0,6}[。；;]?', nt) and len(nt) <= 8:
        return '纯编号枚举项'
    # 标题混合短行（** 开头且 <30 字）
    if t.strip().startswith('**') and len(nt) < 30:
        return '标题混合短行'
    # 断句碎片
    for frag in FRAGMENT_PREFIXES:
        if t.strip().startswith(frag) or nt == frag:
            return '断句碎片'
    # 残句：短且无句末标点
    if len(t) < 15 and not re.search(r'[。！？；;]$', t):
        return '残句（短且无句末标点）'
    # 以连接词/助词结尾的残句
    if re.search(r'(的|了|在|与|和|或|等|为|以|按|按照|根据)$', nt) and len(t) < 30:
        return '连接词结尾残句'
    return None


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    chunks_path = sys.argv[1]
    out_path = sys.argv[3] if len(sys.argv) > 3 and sys.argv[2] == '-o' else 'candidates.json'
    min_len = 0
    auto_filter = False
    for i, a in enumerate(sys.argv):
        if a == '--min-len':
            min_len = int(sys.argv[i + 1])
        if a == '--auto-filter':
            auto_filter = True

    # 兼容 chunks 输入：纯列表 或 {chunks: [...]} 包装
    data = json.load(open(chunks_path, encoding='utf-8'))
    if isinstance(data, dict):
        data = data.get('chunks', [])
    full = '\n'.join(clean_chunk_text(c['content']) for c in data)

    candidates = []
    seen = set()
    seen_norm = {}
    for s in split_sentences(full, min_len):
        h = md5(s)
        if h in seen:
            continue
        seen.add(h)
        cand = {
            'text': s,
            'md5_text': h[:8],
            'len': len(s),
            'has_ending_punct': bool(re.search(r'[。！？；;]$', s)),
            'lead_no': lead_no(s),
            'keep': None,      # LLM 判定: true/false（--auto-filter 时噪音预标 false）
            'reason': '',      # 判定理由
        }
        if auto_filter:
            reason = auto_noise_reason(s)
            if reason:
                cand['keep'] = False
                cand['reason'] = reason
            else:
                # 重复段（norm 后相同，保留第一条）
                nt = norm(s)
                if nt in seen_norm:
                    cand['keep'] = False
                    cand['reason'] = f'与 #{seen_norm[nt]} 重复'
                else:
                    seen_norm[nt] = len(candidates)
        candidates.append(cand)

    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(candidates, f, ensure_ascii=False, indent=2)
    n_auto = sum(1 for c in candidates if c['keep'] is False)
    print(f'chunks={len(data)} -> candidates={len(candidates)} (min_len={min_len}, auto_filter={auto_filter})')
    if auto_filter:
        print(f'自动预标噪音 {n_auto} 条（keep=false），其余 keep=None 待 LLM 判定')
    print(f'saved: {out_path}')
    print('下一步：LLM 逐句判定语义完整性/有意义性，keep=true 的用于建页')


if __name__ == '__main__':
    main()
