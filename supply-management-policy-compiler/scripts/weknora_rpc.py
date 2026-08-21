#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WeKnora MCP gateway RPC helper — reuse for single-file wiki build.
环境信息（网关地址/API Key/知识库 id）不写死在脚本里：
  - 从技能根目录 config.yaml 读取（相对路径，技能自包含；复制 config.example.yaml 为 config.yaml）
    回退：Hermes 本机 config.yaml 的 mcp_servers.weknora（mcp_servers 结构兼容）
  - 知识库: wr.load_kb() 自动读取 config 的 weknora.kb_id；或调用时显式传 load_kb('<uuid>')

Usage:
    import weknora_rpc as wr
    wr.load_config()          # 自动定位技能 config.yaml 读取 URL/KEY（rpc 首次调用会自动触发）
    KB = wr.load_kb()         # 读取知识库 id（或 wr.KB = '<kb_id>' 手动设置）
    wr.mcp_init()
    res = wr.tool_call('list_wiki_pages', {"kb_id": wr.KB, "page": 1, "page_size": 100})
    data = wr.parse_text(res['content'][0]['text'])   # Python repr -> dict
"""
import json
import os
import time
import ast
import urllib.request
import urllib.error

KEY = None
URL = None
KB = None  # 调用前设置：wr.KB = '<目标知识库 id>'；或从技能 config.yaml 的 weknora.kb_id 自动读取

_ID = [0]
SESSION = {'id': None}


def _skill_dir():
    """技能 scripts/ 目录（本文件所在目录）。"""
    return os.path.dirname(os.path.abspath(__file__))


def _candidate_configs(config_path=None):
    """候选配置文件列表（按优先级）：
    1. 显式传入的 config_path
    2. 技能根目录 config.yaml（脚本同级的父目录，技能自包含分发用）
    3. 脚本同目录 config.yaml
    4. 回退：Hermes config.yaml（mcp_servers.weknora 结构）
    """
    if config_path:
        return [config_path]
    home = os.path.expanduser('~')
    skill_root = os.path.dirname(_skill_dir())   # scripts/ 的父目录 = 技能根
    return [
        os.path.join(skill_root, 'config.yaml'),
        os.path.join(_skill_dir(), 'config.yaml'),
        os.path.join(home, 'AppData', 'Local', 'hermes', 'config.yaml'),
    ]


def load_config(config_path=None):
    """读取 WeKnora MCP 配置（URL / API Key / kb_id）。

    配置来源（相对路径优先，技能自包含）：
      - 技能根目录 config.yaml（推荐，结构见 config.example.yaml）
      - 回退 Hermes config.yaml 的 mcp_servers.weknora（本机兼容）

    技能 config.yaml 结构：
      weknora:
        url: http://<host>:8001/mcp/
        api_key: <X-API-Key>
        kb_id: <知识库 UUID>
    """
    global KEY, URL, KB
    errors = []
    for path in _candidate_configs(config_path):
        if not os.path.exists(path):
            continue
        try:
            import yaml
            with open(path, encoding='utf-8') as f:
                cfg = yaml.safe_load(f) or {}
            if 'weknora' in cfg:
                wk = cfg['weknora']
                URL = wk.get('url') or wk.get('endpoint')
                KEY = (wk.get('api_key') or wk.get('apiKey') or '').strip().strip('"').strip("'")
                if wk.get('kb_id'):
                    KB = wk['kb_id']
            else:
                wk = cfg.get('mcp_servers', {}).get('weknora', {})
                URL = wk.get('url') or wk.get('endpoint')
                headers = wk.get('headers') or {}
                KEY = headers.get('X-API-Key')
            if URL and not URL.endswith('/'):
                URL = URL + '/'   # MCP 网关必须带尾斜杠，否则 307
            if URL and KEY:
                return
        except Exception as e:
            errors.append(f'{path}: {e}')
            continue
    raise RuntimeError(
        '无法读取 weknora 配置。请创建技能根目录 config.yaml（参照 config.example.yaml）'
        f' 或检查 Hermes config.yaml。已尝试: {_candidate_configs(config_path)}；错误: {errors}')


def load_kb(kb_id=None):
    """返回知识库 id：显式传参 > 技能 config.yaml 的 weknora.kb_id > 报错。"""
    global KB
    if kb_id:
        KB = kb_id
    if KB is None:
        load_config()
    if KB is None:
        raise RuntimeError('未配置知识库 id：请在技能 config.yaml 设置 weknora.kb_id，或调用 load_kb("<uuid>")')
    return KB


def rpc(method, params, retries=5):
    if URL is None or KEY is None:
        load_config()
    if KB is None and method == 'tools/call':
        # 工具调用需要 kb_id 时由调用方显式传入 arguments，这里不自动填充
        pass
    _ID[0] += 1
    payload = {"jsonrpc": "2.0", "id": _ID[0], "method": method, "params": params}
    req = urllib.request.Request(URL, data=json.dumps(payload).encode(), method='POST')
    req.add_header('Content-Type', 'application/json')
    req.add_header('Accept', 'application/json, text/event-stream')
    req.add_header('X-API-Key', KEY)
    if SESSION['id']:
        req.add_header('Mcp-Session-Id', SESSION['id'])
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                if not SESSION['id'] and resp.headers.get('Mcp-Session-Id'):
                    SESSION['id'] = resp.headers['Mcp-Session-Id']
                body = resp.read().decode()
            for line in body.splitlines():
                if line.startswith('data:'):
                    msg = json.loads(line[5:].strip())
                    if 'result' in msg:
                        return msg['result']
                    if 'error' in msg:
                        raise RuntimeError(f"MCP error: {msg['error']}")
            raise RuntimeError('no data line in response')
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError,
                ConnectionResetError, ConnectionAbortedError, OSError) as e:
            if attempt == retries - 1:
                raise
            time.sleep(2 * (attempt + 1))


def mcp_init():
    rpc('initialize', {"protocolVersion": "2024-11-05", "capabilities": {},
                       "clientInfo": {"name": "hermes-single-build", "version": "1.0"}})


def parse_result(res):
    """MCP result is '{"result": "<python-dict-as-string>"}' -> unwrap once."""
    if isinstance(res, dict) and 'result' in res and isinstance(res['result'], str):
        return json.loads(res['result'])
    return res


def parse_text(data):
    """MCP text payload is Python repr (single quotes) — NOT JSON."""
    return ast.literal_eval(data)


def tool_text(res):
    txt = res.get('content', [{}])[0].get('text', '{}')
    try:
        return parse_text(txt)
    except Exception:
        return {'error': txt}


def tool_call(name, arguments):
    """Call any weknora MCP tool. Returns parsed dict.
    ALWAYS check isError + success — absence of exception is NOT success."""
    res = parse_result(rpc('tools/call', {"name": name, "arguments": arguments}))
    if res.get('isError'):
        return {'error': tool_text(res)}
    return tool_text(res)


def _kb():
    if KB is None:
        raise RuntimeError('请先设置 wr.KB = <目标知识库 id>')
    return KB


# ---- 常用工具快捷函数（kb 用模块级 KB，或显式传参覆盖）----
def list_docs(kb_id=None, page=1, page_size=100):
    return tool_call('list_documents', {"kb_id": kb_id or _kb(), "page": page, "page_size": page_size})


def list_chunks(kid, kb_id=None, page=1, page_size=100):
    return tool_call('list_chunks', {"kb_id": kb_id or _kb(), "knowledge_id": kid,
                                     "page": page, "page_size": page_size})


def list_folders(kb_id=None, parent_id=''):
    return tool_call('list_wiki_folders', {"kb_id": kb_id or _kb(), "parent_id": parent_id})


def walk_folders(kb_id=None, parent_id='', collect=None):
    """递归遍历目录树（MCP 可能漏子目录，逐层展开交叉核对）。
    collect: dict 用于收集 {folder_id: name}，默认内部累积。
    注意：全库遍历较慢（数百目录可能耗时 1 分钟+），验证时优先从
    目标文件目录 id 作为 parent_id 局部遍历。"""
    if collect is None:
        collect = {}
    r = list_folders(kb_id=kb_id, parent_id=parent_id)
    for f in r.get('folders', []):
        collect[f['id']] = f['name']
        walk_folders(kb_id=kb_id, parent_id=f['id'], collect=collect)
    return collect


def create_folder(name, parent_id='', kb_id=None):
    """建目录。注意参数顺序：parent_id 在第二位（kb_id 用关键字或模块 KB）。"""
    return tool_call('create_wiki_folder', {"kb_id": kb_id or _kb(), "name": name, "parent_id": parent_id})


def delete_folder(folder_id, kb_id=None):
    return tool_call('delete_wiki_folder', {"kb_id": kb_id or _kb(), "folder_id": folder_id})


def move_page(slug, kb_id=None, folder_id=''):
    return tool_call('move_wiki_page', {"kb_id": kb_id or _kb(), "slug": slug, "folder_id": folder_id})


def create_page(slug, title, content, folder_id, kb_id=None, page_type='entity',
                summary='', source_refs=None):
    args = {"kb_id": kb_id or _kb(), "slug": slug, "title": title, "content": content,
            "folder_id": folder_id, "page_type": page_type, "summary": summary}
    if source_refs:
        args['source_refs'] = source_refs
    return tool_call('create_wiki_page', args)


def update_page(slug, kb_id=None, content=None, folder_id=None, summary=None, source_refs=None):
    """CRITICAL: always pass folder_id — omitting it RESETS the page to root!"""
    args = {"kb_id": kb_id or _kb(), "slug": slug}
    if content is not None:
        args['content'] = content
    if folder_id is not None:
        args['folder_id'] = folder_id
    if summary is not None:
        args['summary'] = summary
    if source_refs is not None:
        args['source_refs'] = source_refs
    return tool_call('update_wiki_page', args)


def read_page(slug, kb_id=None):
    return tool_call('wiki_read_page', {"kb_id": kb_id or _kb(), "slug": slug})


def delete_page(slug, kb_id=None):
    return tool_call('delete_wiki_page', {"kb_id": kb_id or _kb(), "slug": slug})


def rebuild_links(kb_id=None):
    return tool_call('wiki_rebuild_links', {"kb_id": kb_id or _kb()})


def find_file(file_name, kb_id=None):
    """按 file_name 找文件，返回 doc dict 或 None（支持精确/包含匹配）。"""
    kb = kb_id or _kb()
    page = 1
    while True:
        r = list_docs(kb_id=kb, page=page)
        data = r.get('data') or []
        for d in data:
            if d.get('file_name') == file_name:
                return d
        if len(data) < 100:
            break
        page += 1
    page = 1
    while True:
        r = list_docs(kb_id=kb, page=page)
        data = r.get('data') or []
        for d in data:
            if file_name in (d.get('file_name') or ''):
                return d
        if len(data) < 100:
            break
        page += 1
    return None


def fetch_all_chunks(kid, kb_id=None):
    """分页拉全切片，按 chunk_index 排序，返回 [{'content','chunk_index'}, ...]"""
    chunks, page = [], 1
    while True:
        r = list_chunks(kid, kb_id=kb_id, page=page)
        data = r.get('data') or []
        chunks.extend([{'content': c.get('content', ''), 'chunk_index': c.get('chunk_index', 0)}
                       for c in data])
        if len(data) < 100:
            break
        page += 1
    chunks.sort(key=lambda c: c['chunk_index'])
    return chunks


def clean_chunk_text(text):
    """清洗切片：去 markdown 锚点链接与纯页码行。"""
    import re
    text = re.sub(r'\[([^\]]*)\]\(#[^)]*\)', r'\1', text)  # [..](#_Toc..) -> ..
    lines = [ln for ln in text.splitlines() if ln.strip() and not re.fullmatch(r'\[\d+\]', ln.strip())]
    return '\n'.join(lines)


# ---- LLM 调用工具（2026-08-19 新增，统一重试+截断处理）----

def llm_call(messages, model='deepseek-v4-flash', max_tokens=4096, temperature=0.1,
             retries=5, base_delay=3):
    """调用 LLM API 的通用函数，带重试和 JSON 截断处理。

    参数:
        messages: [{"role":"user","content":"..."}]
        model: 模型名，默认 deepseek-v4-flash
        max_tokens: 最大输出 token，默认 4096
        temperature: 温度，默认 0.1
        retries: 最大重试次数，默认 5
        base_delay: 初始退避秒数，默认 3
    返回:
        content: LLM 输出的文本字符串
    异常:
        RuntimeError: 所有重试均失败后抛出

    注意:
        - 自动处理 403 (rate limit) 退避重试
        - 自动检测 finish_reason=length 并打印警告
        - 使用 enable_thinking=false 避免 reasoning 耗尽 max_tokens
    """
    import yaml, urllib.request, time, json
    _cfg = yaml.safe_load(open(os.path.expanduser('~/.hermes/config.yaml')))
    _llm = _cfg.get('model', {})
    base_url = _llm.get('base_url', 'https://lant.top/relay-api/v1').rstrip('/')
    api_key = _llm.get('api_key', '')

    url = f"{base_url}/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "enable_thinking": False,
    }
    data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data, {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}"
    })

    last_err = None
    for attempt in range(retries):
        try:
            resp = json.loads(urllib.request.urlopen(req, timeout=120).read().decode())
            choice = resp['choices'][0]
            content = (choice['message'].get('content') or '').strip()
            finish = choice.get('finish_reason', '')

            if finish == 'length':
                print(f'  ⚠️ LLM 输出被截断 (finish_reason=length, {len(content)} chars)')

            return content

        except urllib.error.HTTPError as e:
            code = e.code
            if code == 403:
                delay = min(base_delay * (2 ** attempt), 60)
                print(f'  ⏳ LLM 403 (rate limit), 等待 {delay}s 重试 ({attempt+1}/{retries})')
                time.sleep(delay)
                last_err = e
                continue
            elif code == 429:
                delay = min(base_delay * (2 ** attempt), 30)
                print(f'  ⏳ LLM 429 (rate limit), 等待 {delay}s 重试 ({attempt+1}/{retries})')
                time.sleep(delay)
                last_err = e
                continue
            else:
                raise  # 其他 HTTP 错误直接抛出

        except (urllib.error.URLError, TimeoutError, ConnectionResetError) as e:
            delay = base_delay * (attempt + 1)
            print(f'  ⏳ LLM 网络错误: {e}, 等待 {delay}s 重试 ({attempt+1}/{retries})')
            time.sleep(delay)
            last_err = e
            continue

        except json.JSONDecodeError as e:
            delay = base_delay * (attempt + 1)
            print(f'  ⏳ LLM 响应解析失败: {e}, 等待 {delay}s 重试 ({attempt+1}/{retries})')
            time.sleep(delay)
            last_err = e
            continue

    raise RuntimeError(f'LLM 调用失败，已重试 {retries} 次: {last_err}')


def ensure_full_json(text):
    """尝试修复截断的 JSON 数组（LLM 输出被 max_tokens 截断时使用）。

    策略：
    1. 去掉 markdown 代码块标记
    2. 找到最后一个完整的 JSON 对象
    3. 补全闭合括号
    """
    import re
    text = text.strip()
    # 去 markdown 代码块
    if '```json' in text:
        text = text.split('```json')[1].split('```')[0].strip()
    elif '```' in text:
        text = text.split('```')[1].split('```')[0].strip()

    # 尝试直接解析
    try:
        json.loads(text)
        return text  # 完整有效
    except json.JSONDecodeError:
        pass

    # 找到最后一个完整对象
    depth = 0
    last_complete = 0
    for i, ch in enumerate(text):
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                last_complete = i + 1

    if last_complete > 0:
        candidate = text[:last_complete]
        if not candidate.endswith(']'):
            # 尝试补全数组
            if candidate.rstrip().endswith(','):
                candidate = candidate.rstrip()[:-1]
            candidate += '\n]'
        try:
            json.loads(candidate)
            return candidate
        except json.JSONDecodeError:
            pass

    return text  # 无法修复，返回原文


if __name__ == '__main__':
    load_config()
    mcp_init()
    if KB is None:
        print('请先设置 wr.KB = <目标知识库 id> 再运行')
    else:
        r = tool_call('list_knowledge_bases', {})
        print(str(r)[:200])
