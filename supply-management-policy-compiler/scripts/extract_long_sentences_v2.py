#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""长句原文拆分 v2（LLM 语义拆分版）：切片+上下文+摘要 → LLM 按逻辑自包含拆最小单元 → LLM 摘要标题。

与 v1（extract_long_sentences.py，标点硬切+正则滤噪+keep 判定）的区别：
  1. 输入不再只有切片全文，而是 文章切片 + 前后文上下文 + 文档摘要 一起交给 LLM
  2. 拆分原则从"句末标点"改为"逻辑自包含"——LLM 理解语义后拆出最小自包含单元
     （一条完整规则/定义/流程/事件，主谓宾齐全，脱离上下文可独立理解）
  3. 标题从"句首 40 字截断"改为 LLM 依据单元内容生成摘要标题（15 字内，保留关键业务概念）

流程：
  1. 读取 chunks.json（兼容纯列表或 {chunks:[...]} 包装），按 chunk_index 排序，清洗噪音
  2. 拼接全文 → 分窗口（--window 字符数，--overlap 窗口间重叠，保证跨窗口句子不被截断）
  3. 每窗口 prompt = 文档摘要 + 前文上下文 + 窗口正文 + 后文上下文，LLM 只拆窗口正文内的
     逻辑自包含最小单元，输出 JSON [{title, text}]，text 必须原文逐字、title 内容摘要
  4. 后处理：JSON 解析容错 → title 清洗 → 原文包含校验（防 LLM 改写/编造）→ norm 去重
     → 噪音兜底过滤（复用 v1 规则）→ 输出 candidates.json（keep=true，可直接建页）

Usage:
    python extract_long_sentences_v2.py <chunks.json> -o candidates.json \
        [--summary-file <摘要.txt>] [--summary-slug <summary页slug>] \
        [--window 1800] [--overlap 300] [--max-tokens 4000] [--model flash|pro]

输出: candidates.json
    [{text, title, md5_text, len, keep: true}]
"""
import hashlib
import json
import os
import re
import sys
import time
import urllib.request

import yaml

# ---- LLM 配置（复用 Hermes config.yaml，与 batch 系列脚本一致）----
_cfg = yaml.safe_load(open(os.path.expanduser('~/.hermes/config.yaml')))
_llm = _cfg.get('model', {})
BASE_URL = _llm.get('base_url', 'https://lant.top/relay-api/v1').rstrip('/')
API_KEY = _llm.get('api_key', '')
# relay API flash/pro 默认带 reasoning，必须显式关掉（否则 reasoning 耗尽 max_tokens 致 content 空）
THINKING_FALSE = {'enable_thinking': False, 'thinking': {'type': 'disabled'}}

# 断句碎片前缀（doc 解析拦腰截断残留，与 v1 一致）
FRAGMENT_PREFIXES = [
    '何改变、细化', '子文件与纸质文件不一致', '购活动的采购需求', '的供应商信息',
    '（二）发布采购信息', '行采购结果确认', '《中共中国移动通信集团', '的潜在供应商信息',
    '的采购需求。', '的采购活动。',
]

SYSTEM_PROMPT = """你是采购管理制度解析专家。我会提供一份采购制度文档的【文档摘要】和【正文切片】。你的任务：把正文拆分为"逻辑自包含的最小单元"。

一个最小单元必须同时满足：
1. 语义完整：表述一条完整的规则/定义/流程/事件；主谓宾齐全。
2. 逻辑自包含：脱离全文单独看也能理解，不依赖前后文指代（"上述""其""本办法"等指代要能落到单元内或从上下文可明确理解）。
3. 最小化：拆到不能再拆——一条条完整规定各自成单元，不要把多个并列事项拼在一起；但原文为表达一条完整规则而拆成的碎片句（如"（一）……。（二）……。"是同一规则的并列条件）应合并为同一单元。
4. 只描述一个完整的事情：不要把互不相关的内容拼在一起。

拆分要求：
- 单元正文使用原文逐字内容（不改写、不删减、不添油加醋、不补写原文没有的字）。
- 章节标题（"第一章 总则"）、目录、页码、纯编号残留（"1." "（一）"）、无实义碎片、以连接词结尾的残句（"根据""按照""以及""的""和"结尾）一律不输出。
- 只输出【正文】标记范围内的内容；【前文上下文】【后文上下文】仅用于理解语境，不得输出其中的句子。
- 正文边界处若句子不完整，不要勉强输出。

每单元给一个 15 字以内的中文标题，概括该单元核心语义，保留关键业务概念（决策层级、采购方式、审批权限、金额阈值等），不要用"关于""规定""要求"等泛化开头，不带标点符号和引号。

只输出 JSON 数组，格式（不要任何其他文字/代码块标记）：
[{"title": "标题", "text": "单元原文"}]"""


def clean_chunk_text(text):
    """与 weknora_rpc.clean_chunk_text 一致的清洗。"""
    text = re.sub(r'\[([^\]]*)\]\(#[^)]*\)', r'\1', text)  # [..](#_Toc..) -> ..
    lines = [ln for ln in text.splitlines()
             if ln.strip() and not re.fullmatch(r'\[\d+\]', ln.strip())]
    return '\n'.join(lines)


def load_chunks(path):
    data = json.load(open(path, encoding='utf-8'))
    if isinstance(data, dict):
        data = data.get('chunks', [])
    # 按 chunk_index 排序（缺字段按 0）
    for i, c in enumerate(data):
        c.setdefault('chunk_index', c.get('seq_id', i))
    data.sort(key=lambda c: c.get('chunk_index', 0))
    return data


def md5(s):
    return hashlib.md5(s.encode('utf-8')).hexdigest()


def norm(t):
    """归一化：去 markdown 标记、书名号、空白、标点。
    注意：字符类里 — 和 - 必须分开写（[—\-]），连写成 [—-] 会被 Python re
    解释为范围 U+2014..U+002D（覆盖全部汉字），导致整句被删空。"""
    t = re.sub(r'[*#\s《》|—\-，。；;：:、（）()]', '', t)
    for ch in '""''“”‘’"\'':
        t = t.replace(ch, '')
    return t


def auto_noise_reason(s):
    """噪音兜底（复用 v1 规则，LLM 漏网的再滤一遍）。"""
    t = s.strip()
    nt = norm(t)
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
    if re.search(r'(的|了|在|与|和|或|等|为|以|按|按照|根据)$', nt) and len(t) < 30:
        return '连接词结尾残句'
    return None


def clean_title(t):
    """标题清洗：去引号/标点/超长。"""
    t = re.sub(r'[\n\r"\'《》【】#*“”‘’]', '', t or '').strip()
    t = re.sub(r'\s+', ' ', t)
    if len(t) > 30:
        t = t[:30]
    return t


def llm_split(batch_text, summary, model='flash', max_tokens=4000, retries=3):
    """调用 LLM 拆分一段正文（带摘要+前后文）。
    返回 (items, truncated)：items=[{title,text}] 或 None；truncated=输出是否被 max_tokens 截断。
    """
    user_msg = ''
    if summary:
        user_msg += f'【文档摘要】\n{summary}\n\n'
    user_msg += batch_text
    payload = {
        "model": f'deepseek-v4-{model}',
        "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                     {"role": "user", "content": user_msg}],
        "temperature": 0.2,
        "max_tokens": max_tokens,
        **THINKING_FALSE,
    }
    req = urllib.request.Request(
        f"{BASE_URL}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {API_KEY}"},
        method="POST")
    last = None
    for a in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                body = json.loads(resp.read().decode())
            finish = body['choices'][0].get('finish_reason', '')
            content = (body['choices'][0]['message'].get('content') or '').strip()
            if not content:
                content = (body['choices'][0]['message'].get('reasoning_content') or '').strip()
            # 容错解析：剥 markdown 代码块，兼容 {sentences:[...]} 包装
            if '```json' in content:
                content = content.split('```json')[1].split('```')[0].strip()
            elif '```' in content:
                content = content.split('```')[1].split('```')[0].strip()
            content = content.strip()
            if content.startswith('{'):
                content = re.sub(r'^\{[^{]*?\[', '[', content, count=1)
                content = re.sub(r'\][^]]*\}$', ']', content, count=1)
            items = json.loads(content)
            if not isinstance(items, list):
                return None, finish == 'length'
            return items, finish == 'length'
        except Exception as e:
            last = e
            time.sleep(2 * (a + 1))
    print(f'LLM失败: {last}')
    return None, False


def split_windows_recursive(body, summary, model, max_tokens,
                            min_window=300, depth=0):
    """窗口拆分，带半窗降级重试：LLM 输出被截断（finish_reason=length）时，
    把窗口对半切再递归处理，直到输出不再截断或窗口小于 min_window。
    截断的原始输出会被丢弃，只保留递归切半后的完整结果。"""
    if len(body) <= min_window:
        items, truncated = llm_split(body, summary, model=model, max_tokens=max_tokens)
        return (items or []), truncated
    items, truncated = llm_split(body, summary, model=model, max_tokens=max_tokens)
    if items is not None and not truncated:
        return items, False
    # 输出截断或失败 → 丢弃原始结果，对半切递归
    prefix = '  ' * depth
    print(f'{prefix}  窗口 {len(body)} 字 → 输出截断，对半切重试...')
    if depth > 3:
        return [], True
    mid = len(body) // 2
    cut = max(body.rfind('。', 0, mid), body.rfind('；', 0, mid),
              body.rfind('\n', 0, mid))
    if cut < len(body) // 4:
        cut = mid
    left_items, left_trunc = split_windows_recursive(
        body[:cut + 1], summary, model, max_tokens, min_window, depth + 1)
    right_items, right_trunc = split_windows_recursive(
        body[cut + 1:], summary, model, max_tokens, min_window, depth + 1)
    print(f'{prefix}  左 {len(left_items)} 条, 右 {len(right_items)} 条')
    return left_items + right_items, (left_trunc or right_trunc)


def split_windows(full_text, window=1800, overlap=300):
    """按字符数分窗口，窗口间重叠 overlap 字符（跨窗口句子不截断）。"""
    if len(full_text) <= window:
        return [(full_text, '')]
    windows = []
    start = 0
    while start < len(full_text):
        end = min(start + window, len(full_text))
        # 不在句子中间截断：优先回退到最近的句末标点
        if end < len(full_text):
            cut = max(full_text.rfind('。', start, end),
                      full_text.rfind('；', start, end),
                      full_text.rfind('\n', start, end))
            if cut > start + window // 2:
                end = cut + 1
        windows.append((full_text[start:end], full_text[end:end + overlap]))
        if end >= len(full_text):
            break
        start = end - overlap if end - overlap > start else end
    return windows


def verify_in_original(text, full_norm):
    """原文包含校验：LLM 输出的 text 必须能在原文中找到（防改写/编造）。
    返回 True/False；对首尾 5 字放宽（容忍 LLM 剥掉编号前缀）。"""
    nt = norm(text)
    if not nt:
        return False
    if nt in full_norm:
        return True
    # 放宽：去掉首尾最多 5 字再试
    for k in range(1, 6):
        if len(nt) > k * 2 and nt[k:-k] in full_norm:
            return True
    return False


def _read_summary_by_slug(slug):
    """读 wiki summary 页内容作为拆分输入。
    优先 psql 直连本机 WeKnora-postgres（MCP 网关后端 REST 指向容器内 app:8080
    时本机无法通过网关读页面）；失败回退 weknora_rpc。
    注意：查询必须带 knowledge_base_id 过滤——历史库被替换后旧库 wiki_pages
    数据仍留在表里，不带过滤会命中旧库的同名页面（2026-08-19 实测）。"""
    import shutil
    # 1. psql 直连（本机 docker 部署场景）
    if shutil.which('docker') and shutil.which('psql') is None:
        try:
            import subprocess
            kb = _KB_ID_FROM_CONFIG()
            q = ("SELECT content FROM wiki_pages "
                 "WHERE slug='%s' AND deleted_at IS NULL%s LIMIT 1;"
                 % (slug.replace("'", "''"),
                    f" AND knowledge_base_id='{kb}'" if kb else ""))
            r = subprocess.run(['docker', 'exec', 'WeKnora-postgres', 'psql',
                                '-U', 'weknora', '-d', 'weknora', '-t', '-A', '-c', q],
                               capture_output=True, text=True, timeout=30)
            if r.returncode == 0 and r.stdout.strip() and 'ERROR' not in r.stdout:
                content = r.stdout.strip()
                print(f'摘要: psql summary页 {slug} ({len(content)} 字 → 取前 1200, kb={kb})')
                return content[:1200]
        except Exception as e:
            print(f'  摘要 psql 读取失败: {e}')
    # 2. weknora_rpc 回退
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import weknora_rpc as wr
        wr.load_config()
        wr.mcp_init()
        KB = wr.load_kb()
        p = wr.read_page(slug, kb_id=KB)
        if 'error' not in p:
            content = p.get('content', '') or ''
            print(f'摘要: wr summary页 {slug} ({len(content)} 字 → 取前 1200)')
            return content[:1200]
    except Exception:
        pass
    return ''


def _KB_ID_FROM_CONFIG():
    """从技能 config.yaml 读当前 kb_id（避免查询命中历史库的同名页面）。"""
    try:
        import yaml as _y
        skill_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for path in (os.path.join(skill_root, 'config.yaml'),
                     os.path.expanduser('~/.hermes/config.yaml')):
            if os.path.exists(path):
                cfg = _y.safe_load(open(path, encoding='utf-8'))
                if cfg and 'weknora' in cfg and cfg['weknora'].get('kb_id'):
                    return cfg['weknora']['kb_id']
                if cfg and cfg.get('mcp_servers', {}).get('weknora', {}).get('kb_id'):
                    return cfg['mcp_servers']['weknora']['kb_id']
    except Exception:
        pass
    return ''


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    chunks_path = sys.argv[1]
    out_path = 'candidates.json'
    summary_file = None
    summary_slug = None
    window = 1800
    overlap = 300
    max_tokens = 4000
    model = 'flash'
    args = sys.argv[2:]
    i = 0
    while i < len(args):
        if args[i] == '-o' and i + 1 < len(args):
            out_path = args[i + 1]
        elif args[i] == '--summary-file' and i + 1 < len(args):
            summary_file = args[i + 1]
        elif args[i] == '--summary-slug' and i + 1 < len(args):
            summary_slug = args[i + 1]
        elif args[i] == '--window' and i + 1 < len(args):
            window = int(args[i + 1])
        elif args[i] == '--overlap' and i + 1 < len(args):
            overlap = int(args[i + 1])
        elif args[i] == '--max-tokens' and i + 1 < len(args):
            max_tokens = int(args[i + 1])
        elif args[i] == '--model' and i + 1 < len(args):
            model = args[i + 1]
        i += 1

    # 摘要输入：优先文件，其次 wiki summary 页（读 slug）——_read_summary_by_slug 走 psql 直连或 wr
    summary = ''
    if summary_file and os.path.exists(summary_file):
        summary = open(summary_file, encoding='utf-8').read().strip()
        print(f'摘要: {summary_file} ({len(summary)} 字)')
    elif summary_slug:
        summary = _read_summary_by_slug(summary_slug)
        if not summary:
            print('警告: 读 summary 页失败，将无摘要输入')

    chunks = load_chunks(chunks_path)
    print(f'chunks={len(chunks)}')
    cleaned = [clean_chunk_text(c.get('content', '')) for c in chunks]
    full = '\n'.join(x for x in cleaned if x.strip())
    full_norm = norm(full)
    print(f'全文 {len(full)} 字')

    windows = split_windows(full, window=window, overlap=overlap)
    print(f'窗口数: {len(windows)}')

    results = []
    seen = set()          # norm 去重
    discarded = []        # 校验失败记录
    for wi, (body, ctx_after) in enumerate(windows, 1):
        # 组装带上下文标记的正文
        batch = f'【正文】\n{body}\n'
        if ctx_after:
            batch += f'\n【后文上下文】\n{ctx_after}\n'
        items, truncated = split_windows_recursive(
            batch, summary, model=model, max_tokens=max_tokens)
        if truncated:
            print(f'  警告: 窗口 {wi}/{len(windows)} 仍存在输出截断（可能丢句）')
        if not items:
            print(f'  窗口 {wi}/{len(windows)} 失败')
            continue
        for it in items:
            text = (it.get('text') or '').strip()
            title = clean_title(it.get('title') or '')
            if not text:
                continue
            # 去掉 LLM 可能加的编号前缀
            text = re.sub(r'^\d+[\.、．]\s*', '', text)
            if not verify_in_original(text, full_norm):
                discarded.append((text[:40], title))
                continue
            nt = norm(text)
            if nt in seen:
                continue
            seen.add(nt)
            reason = auto_noise_reason(text)
            if reason:
                continue
            if not title:
                title = text[:15]
            results.append({
                'text': text,
                'title': title,
                'md5_text': md5(text)[:8],
                'len': len(text),
                'keep': True,
            })
        print(f'  窗口 {wi}/{len(windows)}: LLM 输出 {len(items)} 条 → 保留 {sum(1 for r in results)} 条累计')
        time.sleep(0.3)

    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f'\n完成: 窗口={len(windows)}, 最终候选={len(results)}')
    if discarded:
        print(f'原文校验丢弃 {len(discarded)} 条（LLM 改写/编造，前 5 条）:')
        for t, ti in discarded[:5]:
            print(f'  - [{ti}] {t}')
    print(f'saved: {out_path}')
    print('下一步：直接按 longsentence/<md5(kid)[:10]>-<md5(text)[:8]> 建页，title 用 LLM 标题')


if __name__ == '__main__':
    main()
