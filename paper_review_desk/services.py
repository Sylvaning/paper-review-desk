"""填写 API 密钥就能用的 AI 服务，不需要安装任何 AI 程序。

使用各家通用的 /chat/completions 接口。密钥只存在稿件库的 services.json 中（仅本人可读），
不进入论文目录和备份，也不会发回网页。
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import secrets
import socket
import threading
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from .library import Library, NotFound, write_atomic

PRESETS = [
    dict(id='deepseek', name='DeepSeek', url='https://api.deepseek.com', model='deepseek-v4-pro', keys='https://platform.deepseek.com/api_keys'),
    dict(id='qwen', name='通义千问', url='https://dashscope.aliyuncs.com/compatible-mode/v1', model='qwen-plus', keys='https://bailian.console.aliyun.com/'),
    dict(id='kimi', name='Kimi', url='https://api.moonshot.cn/v1', model='kimi-k3.1-pro', keys='https://platform.moonshot.cn/console/api-keys'),
    dict(id='zhipu', name='智谱 GLM', url='https://open.bigmodel.cn/api/paas/v4', model='glm-5.4', keys='https://open.bigmodel.cn/usercenter/apikeys'),
    dict(id='other', name='其他服务', url='', model='', keys=''),
]
REASONS = {401: '密钥不正确或已失效', 402: '账户余额不足', 403: '这个密钥没有权限', 404: '接口地址或模型名称不正确', 413: '稿件太长，超过了这个模型的上限',
           429: '请求太频繁，或额度已用完'}
QUIET = 180  # 多少秒收不到任何内容就放弃


class Failed(Exception):
    pass


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # 不跟随跳转，避免把密钥带到别的网站


def _records(library: Library) -> list[dict]:
    try:
        found = json.loads((library.home / 'services.json').read_text(encoding='utf-8'))
        return [item for item in found if isinstance(item, dict) and item.get('id')]
    except (OSError, ValueError, TypeError):
        return []


def _write(library: Library, records: list[dict]) -> None:
    path = library.home / 'services.json'
    write_atomic(path, json.dumps(records, ensure_ascii=False, indent=1).encode())
    os.chmod(path, 0o600)


def tools(library: Library) -> list[dict]:
    return [dict(id=item['id'], name=item['name'], service=item) for item in _records(library)]


def public(library: Library) -> list[dict]:
    """给网页看的清单；密钥只显示末四位。"""
    return [dict(id=item['id'], name=item['name'], url=item['url'], model=item['model'], key='…' + item['key'][-4:] if len(item['key']) > 8 else '')
            for item in _records(library)]


def _address(raw: str) -> str:
    url = re.sub(r'(/chat/completions)?/*$', '', str(raw or '').strip())
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.query:
        raise ValueError('接口地址应以 https:// 开头')
    if parts.scheme == 'http':
        try:
            near = parts.hostname == 'localhost' or ipaddress.ip_address(parts.hostname).is_private
        except ValueError:
            near = False
        if not near:
            raise ValueError('接口地址须用 https，否则密钥和稿件可能被他人看到；只有本机或内网的服务可以用 http')
    return url


def check(library: Library, request: dict) -> dict:
    """整理网页提交的内容；修改已有服务而没有重填密钥时，仅在地址不变时沿用原来的。"""
    old = next((item for item in _records(library) if item['id'] == request.get('id')), None)
    url, key = _address(request.get('url')), str(request.get('key') or '').strip()
    if not key and old and old['url'] == url:
        key = old['key']
    near = urlsplit(url).scheme == 'http'
    if not key and not near:
        raise ValueError('请填写 API 密钥')
    if re.search(r'[^\x21-\x7e]', key):
        raise ValueError('密钥中有空格或中文，请重新复制')
    return dict(id=old['id'] if old else f'svc-{secrets.token_hex(4)}', name=str(request.get('name') or '').strip()[:40] or urlsplit(url).hostname,
                url=url, model=str(request.get('model') or '').strip()[:120], key=key)


def save(library: Library, service: dict) -> None:
    if not service['model']:
        raise ValueError('请填写模型名称')
    with library.lock:
        records = _records(library)
        if any(item['id'] == service['id'] for item in records):
            records = [service if item['id'] == service['id'] else item for item in records]
        else:
            records.append(service)
        _write(library, records)


def remove(library: Library, identifier: str) -> None:
    with library.lock:
        records = _records(library)
        if not any(item['id'] == identifier for item in records):
            raise NotFound(identifier)
        _write(library, [item for item in records if item['id'] != identifier])


# 调用

def _open(service: dict, path: str, body: dict | None = None, timeout: float = QUIET):
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream', 'User-Agent': 'paper-review-desk'}
    if service['key']:
        headers['Authorization'] = 'Bearer ' + service['key']
    request = urllib.request.Request(service['url'] + path, None if body is None else json.dumps(body, ensure_ascii=False).encode(), headers)
    try:
        return urllib.request.build_opener(_Stay).open(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read(20000))
            detail = detail.get('error', detail)
            detail = detail.get('message') if isinstance(detail, dict) else detail
        except (ValueError, OSError, AttributeError):
            detail = ''
        detail = re.sub(r'\s+', ' ', str(detail or ''))[:300]
        if service['key']:
            detail = detail.replace(service['key'], '***')
        reason = REASONS.get(error.code, f'服务返回错误 {error.code}')
        problem = Failed(f'{service["name"]}：{reason}' + (f'（{detail}）' if detail else ''))
        problem.code, problem.detail = error.code, detail
        raise problem from None
    except (urllib.error.URLError, OSError) as error:
        reason = getattr(error, 'reason', error)
        slow = isinstance(reason, (TimeoutError, socket.timeout))
        raise Failed(f'连接不上 {service["name"]}：{"等待超时" if slow else reason}') from None


def models(service: dict) -> list[str]:
    """这个密钥可用的模型；服务不提供清单时为空。"""
    try:
        with _open(service, '/models', timeout=20) as response:
            found = json.loads(response.read(4_000_000)).get('data')
        return sorted({str(item['id']) for item in found})[:300]
    except Failed as error:
        if getattr(error, 'code', 0) in (401, 402, 403):
            raise
        return []
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        return []


def _read(service: dict, body: dict, stopped) -> str:
    try:
        response = _open(service, '/chat/completions', body)
    except Failed as error:
        # 少数服务不支持指定 JSON 格式，去掉后再试
        if getattr(error, 'code', 0) not in (400, 422) or 'response_format' not in error.detail:
            raise
        response = _open(service, '/chat/completions', {name: value for name, value in body.items() if name != 'response_format'})
    text, end = [], ''
    with response:
        if 'event-stream' in (response.headers.get('Content-Type') or ''):
            for line in response:
                if stopped():
                    return ''
                if not line.startswith(b'data:') or line[5:].strip() in (b'', b'[DONE]'):
                    continue
                part = json.loads(line[5:])
                if part.get('error'):
                    raise Failed(f'{service["name"]}：{str(part["error"])[:300]}')
                for choice in part.get('choices') or []:
                    text.append((choice.get('delta') or {}).get('content') or '')
                    end = choice.get('finish_reason') or end
        else:
            choice = json.loads(response.read())['choices'][0]
            text, end = [choice['message'].get('content') or ''], choice.get('finish_reason') or ''
    if end == 'length':
        raise Failed(f'{service["name"]} 的回答太长，被截断了。请少选几条批注，分几次修改')
    if end == 'content_filter':
        raise Failed(f'{service["name"]} 的内容审查拦下了这次回答')
    if not ''.join(text).strip():
        raise Failed(f'{service["name"]} 没有返回内容，可再试一次')
    return ''.join(text)


def chat(service: dict, messages: list[dict], stop: threading.Event | None = None, limit: float = 1200) -> str:
    """发出对话并等待完整回答。stop 置位后立即返回，不等网络。"""
    stop, done, box = stop or threading.Event(), threading.Event(), {}
    ended = threading.Event()

    def work():
        try:
            box['text'] = _read(service, dict(model=service['model'], messages=messages, stream=True, response_format={'type': 'json_object'}),
                                lambda: stop.is_set() or ended.is_set())
        except Failed as error:
            box['error'] = error
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
            box['error'] = Failed(f'{service["name"]} 的回答没有收完整，可再试一次（{type(error).__name__}）')
        finally:
            done.set()

    threading.Thread(target=work, daemon=True).start()
    waited = 0.0
    while not done.wait(.2):
        waited += .2
        if stop.is_set():
            raise Failed('已取消')
        if waited > limit:
            ended.set()
            raise Failed(f'超过 {limit // 60:.0f} 分钟没有完成，已停止')
    if stop.is_set():
        raise Failed('已取消')
    if 'error' in box:
        raise box['error']
    return box['text']


def test(service: dict) -> None:
    """发一句很短的话，确认地址、密钥和模型都可用。不发送任何稿件内容。"""
    if not service['model']:
        raise ValueError('请填写模型名称')
    chat(service, [dict(role='user', content='连接测试。请只返回 JSON：{"ok": true}')], limit=90)
