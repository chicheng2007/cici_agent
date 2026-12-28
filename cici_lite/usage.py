from __future__ import annotations
USAGE_FIELD_HINTS = {'deepseek': {'cache_hit': ['prompt_cache_hit_tokens', 'prompt_tokens_details.cached_tokens'], 'cache_miss': ['prompt_cache_miss_tokens'], 'reasoning': ['completion_tokens_details.reasoning_tokens']}, 'glm': {'cache_hit': ['prompt_tokens_details.cached_tokens'], 'reasoning': ['completion_tokens_details.reasoning_tokens']}, 'qwen': {'cache_hit': ['prompt_tokens_details.cached_tokens'], 'reasoning': ['completion_tokens_details.reasoning_tokens']}, 'kimi': {'cache_hit': ['prompt_tokens_details.cached_tokens', 'cached_tokens'], 'reasoning': ['reasoning_tokens']}, 'minimax': {'cache_hit': ['cache_hit_tokens', 'cached_tokens'], 'reasoning': ['reasoning_tokens']}, 'bailian': {'cache_hit': ['prompt_tokens_details.cached_tokens'], 'reasoning': ['completion_tokens_details.reasoning_tokens']}}
def _as_int(value) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return 0
    return 0
def _dict_of(*values) -> dict:
    for v in values:
        if isinstance(v, dict):
            return v
    return {}
def extract_usage(raw: dict | None) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    details = _dict_of(raw.get('prompt_tokens_details'), raw.get('input_tokens_details'))
    rdetails = _dict_of(raw.get('completion_tokens_details'))
    prompt = max(0, _as_int(raw.get('prompt_tokens') or raw.get('input_tokens') or 0))
    completion = max(0, _as_int(raw.get('completion_tokens') or raw.get('output_tokens') or 0))
    cache_hit = _as_int(raw.get('prompt_cache_hit_tokens') or details.get('cached_tokens') or raw.get('cache_hit_tokens') or raw.get('cached_tokens') or 0)
    reasoning = max(0, _as_int(rdetails.get('reasoning_tokens') or raw.get('reasoning_tokens') or 0))
    cache_miss_raw = _as_int(raw.get('prompt_cache_miss_tokens') or details.get('uncached_tokens') or 0)
    anomalies: list[str] = []
    if cache_hit < 0:
        anomalies.append(f'cache_hit<0 ({cache_hit})')
        cache_hit = 0
    elif cache_hit > prompt:
        anomalies.append(f'cache_hit({cache_hit}) > prompt({prompt})，字段语义可能错配')
        cache_hit = 0
    miss = int(cache_miss_raw or 0)
    if miss <= 0:
        miss = max(prompt - cache_hit, 0)
    return {'prompt_tokens': prompt, 'completion_tokens': completion, 'cache_hit_tokens': cache_hit, 'cache_miss_tokens': miss, 'reasoning_tokens': reasoning, 'total_tokens': _as_int(raw.get('total_tokens') or prompt + completion), 'anomalies': anomalies}
__all__ = ['USAGE_FIELD_HINTS', 'extract_usage']
