#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量用 LLM 为长句生成标题摘要，并更新 wiki 页面 title。
策略：<40字 直接用前15字；>=40字 调用 LLM。
分批调用，带进度和断点续跑。
"""
import json, re, time, os, sys, urllib.request

# LLM API 配置
import yaml
_cfg = yaml.safe_load(open('/root/.hermes/config.yaml'))
_llm = _cfg.get('model', {})
BASE_URL = _llm.get('base_url', 'https://lant.top/relay-api/v1').rstrip('/')
API_KEY = _llm.get('api_key', '')
MODEL = 'deepseek-v4-pro'

PROGRESS = '/tmp/ls_title_progress.json'
OUT_CSV = '/tmp/ls_titles.csv'

def llm_summarize(text, retries=3):
    prompt = (
        "你是采购管理制度文档编辑。请为下面这条制度长句生成一个简洁的中文标题（15字以内），"
        "要求：概括句子核心语义，保留关键业务概念（如决策层级、采购方式、审批权限等），"
        "不要用'关于''规定''要求'等泛化开头，不要带标点符号和引号。只输出标题本身，不要其他内容。\n\n"
        f"长句：{text}"
    )
    payload = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "max_tokens": 300,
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
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = json.loads(resp.read().decode())
            msg = body['choices'][0]['message']
            title = (msg.get('content') or '').strip()
            if not title:
                title = (msg.get('reasoning_content') or '')
                lines = [l.strip() for l in title.splitlines() if l.strip()]
                if lines:
                    m = re.findall(r'[“"]([^”"]+)[”"]', ' '.join(lines[-3:]))
                    if m:
                        title = m[-1]
                    else:
                        title = lines[-1]
            title = re.sub(r'[\n\r"\'《》【】#*]', '', title).strip()
            if title and len(title) <= 30:
                return title
            return title[:30]
        except Exception as e:
            last_err = e
            time.sleep(2 * (attempt + 1))
    print(f'LLM失败: {last_err}')
    return None

def load_progress():
    if os.path.exists(PROGRESS):
        return set(json.load(open(PROGRESS)))
    return set()

def save_progress(done):
    json.dump(sorted(done), open(PROGRESS, 'w'))

def main():
    data = json.load(open('/tmp/ls_all.json', encoding='utf-8'))
    done = load_progress()
    print(f'总长句: {len(data)}, 已完成: {len(done)}')

    results = []
    ok = fail = skip = 0
    
    for i, item in enumerate(data):
        if item['slug'] in done:
            continue
        
        body = item.get('body', '')
        text = body.strip()
        
        # 清理正文：去掉开头的 markdown 标题符号、编号等
        text = re.sub(r'^#+\s*', '', text)
        text = re.sub(r'^\d+[\.、]?\s*', '', text)
        text = text.strip()
        
        if len(text) < 40:
            # 直接用前15字
            title = text[:15]
            skip += 1
        else:
            # 调用 LLM
            title = llm_summarize(text)
            if title:
                ok += 1
            else:
                fail += 1
                # 失败则用前15字兜底
                title = text[:15]
        
        if title:
            results.append((item['slug'], title))
        
        done.add(item['slug'])
        
        # 每 30 条保存一次进度
        if len(results) >= 30:
            with open(OUT_CSV, 'a', encoding='utf-8') as f:
                for slug, t in results:
                    f.write(f'{slug}\t{t}\n')
            save_progress(done)
            results = []
            print(f'进度: {len(done)}/{len(data)} (skip={skip}, ok={ok}, fail={fail})')
            time.sleep(0.5)
    
    # 保存剩余
    if results:
        with open(OUT_CSV, 'a', encoding='utf-8') as f:
            for slug, t in results:
                f.write(f'{slug}\t{t}\n')
        save_progress(done)
    
    print(f'\n完成: skip={skip}, ok={ok}, fail={fail}, 总计={len(done)}')
    print(f'结果: {OUT_CSV}')

if __name__ == '__main__':
    main()
