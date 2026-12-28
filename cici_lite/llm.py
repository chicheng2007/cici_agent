from typing import Protocol
class LLMError(Exception):
    def __init__(self, message: str='', *, retryable: bool=True) -> None: super().__init__(message); self.retryable = retryable
class LLM(Protocol):
    def chat(self, messages: list[dict], tools: list[dict]) -> dict: ...
__all__ = ['LLM', 'LLMError']
'LLM 后端：OpenAI 兼容客户端（零依赖）+ 离线 Mock。\n\n宽松解析在 `parsing.py`，用量解析在 `usage.py`；这里只留「发请求」「造消息」。\n'
import gzip,json,os
import urllib.error
import urllib.request
from typing import Any
class ConfigError(ValueError):
    pass
def load_env(*,base_url:str|None=None,api_key:str|None=None,model:str|None=None)->dict:
    key=api_key or os.environ.get('CICI_API_KEY') or os.environ.get('DEEPSEEK_API_KEY')
    if not key:
        raise ConfigError('缺少 API key：请设置 CICI_API_KEY 或 DEEPSEEK_API_KEY')
    return {'base_url':(base_url or os.environ.get('CICI_BASE_URL','https://api.deepseek.com')).rstrip('/'),
        'api_key':key,'model':model or os.environ.get('CICI_MODEL','deepseek-flash')}
__all__ = ['LLMError', 'LLM', 'OpenAILLM', 'MockLLM', 'call', 'answer','ConfigError','load_env']
class OpenAILLM:
    def __init__(self, base_url: str | None=None, api_key: str | None=None, model: str | None=None, extra_body: dict | None=None, temperature: float | None=None, timeout: int=180) -> None: self.base_url = (base_url or os.environ.get('CICI_BASE_URL', 'https://api.deepseek.com')).rstrip('/'); self.api_key = api_key or os.environ.get('CICI_API_KEY', ''); self.model = model or os.environ.get('CICI_MODEL', 'deepseek-flash'); self.extra_body = extra_body or {}; self.temperature = temperature; self.timeout = timeout
    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        payload: dict[str, Any] = {'model': self.model, 'messages': messages}
        if self.temperature is not None:
            payload['temperature'] = self.temperature
        if tools:
            payload['tools'] = tools
            payload['tool_choice'] = 'auto'
        payload.update(self.extra_body)
        req = urllib.request.Request(f'{self.base_url}/chat/completions', data=json.dumps(payload, ensure_ascii=False).encode('utf-8'), headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {self.api_key}'}, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read()
                encoding = (r.headers.get('Content-Encoding') or '').lower()
        except urllib.error.HTTPError as e:
            try:
                body = e.read().decode('utf-8', 'replace')[:800]
            finally:
                try:
                    e.close()
                except Exception:
                    pass
            retryable = e.code in (408, 409, 425, 429) or e.code >= 500
            raise LLMError(f'HTTP {e.code}: {body}', retryable=retryable) from e
        except Exception as e:
            raise LLMError(f'{type(e).__name__}: {e}') from e
        if 'gzip' in encoding:
            try:
                raw = gzip.decompress(raw)
            except Exception as e:
                raise LLMError(f'gzip 解压失败: {type(e).__name__}: {e}') from e
        try:
            data = json.loads(raw.decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise LLMError(f'响应不是 UTF-8 JSON: {type(e).__name__}: {str(e)[:200]}') from e
        choices = data.get('choices') if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices:
            raise LLMError(f'响应结构异常: {str(data)[:300]}')
        msg = choices[0].get('message') if isinstance(choices[0], dict) else None
        if not isinstance(msg, dict):
            raise LLMError(f'响应结构异常: {str(choices[0])[:300]}')
        usage = data.get('usage')
        msg['_usage'] = usage if isinstance(usage, dict) else {}
        msg['_finish_reason'] = choices[0].get('finish_reason')
        return msg
    def chat_stream(self, messages: list[dict], tools: list[dict]):
        payload: dict[str, Any] = {'model': self.model, 'messages': messages, 'stream': True, 'stream_options': {'include_usage': True}}
        if self.temperature is not None:
            payload['temperature'] = self.temperature
        if tools:
            payload['tools'] = tools
            payload['tool_choice'] = 'auto'
        payload.update(self.extra_body)
        req = urllib.request.Request(f'{self.base_url}/chat/completions', data=json.dumps(payload, ensure_ascii=False).encode('utf-8'), headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {self.api_key}'}, method='POST')
        try:
            resp = urllib.request.urlopen(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            try:
                body = e.read().decode('utf-8', 'replace')[:800]
            finally:
                try:
                    e.close()
                except Exception:
                    pass
            retryable = e.code in (408, 409, 425, 429) or e.code >= 500
            raise LLMError(f'HTTP {e.code}: {body}', retryable=retryable) from e
        except Exception as e:
            raise LLMError(f'{type(e).__name__}: {e}') from e
        try:
            for raw in resp:
                line = raw.decode('utf-8', 'replace').strip()
                if not line or not line.startswith('data:'):
                    continue
                data = line[5:].strip()
                if data == '[DONE]':
                    return
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if not isinstance(chunk, dict):
                    continue
                usage = chunk.get('usage')
                if isinstance(usage, dict) and usage:
                    yield {'usage': usage}
                choices = chunk.get('choices')
                if not isinstance(choices, list) or not choices:
                    continue
                choice = choices[0]
                if not isinstance(choice, dict):
                    continue
                finish = choice.get('finish_reason')
                if finish:
                    yield {'finish_reason': finish}
                delta = choice.get('delta')
                if not isinstance(delta, dict):
                    continue
                content = delta.get('content')
                if isinstance(content, str) and content:
                    yield {'delta': content}
                tcs = delta.get('tool_calls')
                if isinstance(tcs, list) and tcs:
                    calls = []
                    for tc in tcs:
                        if not isinstance(tc, dict):
                            continue
                        fn = tc.get('function')
                        fn = fn if isinstance(fn, dict) else {}
                        calls.append({'index': tc.get('index', 0), 'id': tc.get('id'), 'function': {'name': fn.get('name'), 'arguments': fn.get('arguments')}})
                    if calls:
                        yield {'tool_calls': calls}
        except Exception as e:
            raise LLMError(f'stream interrupted: {type(e).__name__}: {e}') from e
        finally:
            try:
                resp.close()
            except Exception:
                pass
class MockLLM:
    def __init__(self, script: list[dict], usage: dict | None=None, model: str='mock-v1') -> None: self.script = list(script); self.model = model; self.usage = usage or {'prompt_tokens': 100, 'completion_tokens': 20}; self.calls = 0; self.seen: list[list[dict]] = []
    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        self.calls += 1
        self.seen.append([dict(m) for m in messages])
        if not self.script:
            raise LLMError('mock 脚本已用尽')
        msg = dict(self.script.pop(0))
        msg['_usage'] = self.usage
        return msg
    def chat_stream(self, messages: list[dict], tools: list[dict]):
        msg = self.chat(messages, tools)
        content = msg.get('content')
        if isinstance(content, str):
            for i in range(0, len(content), 4):
                yield {'delta': content[i:i + 4]}
        for j, c in enumerate(msg.get('tool_calls') or []):
            if not isinstance(c, dict):
                continue
            fn = c.get('function')
            fn = fn if isinstance(fn, dict) else {}
            yield {'tool_calls': [{'index': j, 'id': c.get('id'), 'function': {'name': fn.get('name'), 'arguments': fn.get('arguments')}}]}
        usage = msg.get('_usage')
        if usage:
            yield {'usage': usage}
        finish = msg.get('_finish_reason')
        if finish:
            yield {'finish_reason': finish}
def call(name: str, arguments: dict | str, id: str='') -> dict: return {'role': 'assistant', 'content': None, 'tool_calls': [{'id': id or f'call_{name}', 'type': 'function', 'function': {'name': name, 'arguments': arguments if isinstance(arguments, str) else json.dumps(arguments, ensure_ascii=False)}}]}
def answer(text: str) -> dict: return {'role': 'assistant', 'content': text}
