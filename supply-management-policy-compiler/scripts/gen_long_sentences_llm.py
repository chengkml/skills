#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
打样：A1 24 采购管理办法 —— LLM 整体理解 + 自包含长文句拆解 + 标题摘要
"""
import json, re, time, urllib.request

import yaml
_cfg = yaml.safe_load(open('/root/.hermes/config.yaml'))
_llm = _cfg.get('model', {})
BASE_URL = _llm.get('base_url', '').rstrip('/')
API_KEY = _llm.get('api_key', '')
MODEL = 'deepseek-v4-pro'

def llm(prompt, max_tokens=4000, retries=3):
    payload = {"model": MODEL, "messages": [{"role":"user","content":prompt}], "temperature":0.2, "max_tokens":max_tokens}
    req = urllib.request.Request(
        f"{BASE_URL}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type":"application/json","Authorization":f"Bearer {API_KEY}"},
        method="POST")
    last=None
    for a in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                body=json.loads(resp.read().decode())
            msg=body['choices'][0]['message']
            return (msg.get('content') or '').strip()
        except Exception as e:
            last=e; time.sleep(2*(a+1))
    print('LLM失败:', last); return None

# 读取全文
full = ''
import weknora_rpc as wr
wr.load_config(); wr.mcp_init(); KB=wr.KB
kid='89067dd8-970e-4716-a1a3-e6beb61292b2'
page=1
while True:
    r=wr.list_chunks(kid,kb_id=KB,page=page,page_size=100)
    data=r.get('data') or []
    for c in data:
        full += (c.get('content','') or '') + '\n'
    if len(data)<100: break
    page+=1

# 把全文发给 LLM，让它产出自包含长文句（分批，每批约 3000 字）
def split_full(text, size=2600):
    segs, cur = [], ''
    for line in text.splitlines():
        cur += line + '\n'
        if len(cur) >= size:
            segs.append(cur); cur=''
    if cur: segs.append(cur)
    return segs

segs = split_full(full)
print(f'全文分段: {len(segs)}段, 总长{len(full)}')

SYSTEM_PROMPT = """你是采购管理制度解析专家。我提供一篇《采购管理办法》的正文（可能被分成多段）。请你把这段文字切分成"自包含的长文句"。

一个长文句必须：
1. 语义完整：表述一条完整的条款/规则/定义/流程/事件；主谓宾齐全。
2. 自包含：脱离全文单独看也能理解，不依赖前后文指代。
3. 单一主题：只描述一个完整的事情或条款；不要把互不相关的内容拼在一起。
4. 适度合并：原文若把一条完整规则拆成多句碎片（并列款等），应合并为一个自包含长文句。

要求：
- 长文句正文使用原文逐字内容（不改写、不删减、不添油加醋）。
- 每句给一个 15 字左右的中文标题，概括该句核心内容；不含标点。。
- 若某行是章节标题（如"第一章 总则"）或目录/页码等无实质内容，跳过不计入。

只输出 JSON 数组，格式：
[{"title": "标题", "text": "长文句原文"}]"""