"""llm.py 穷尽测试：宽松解析、usage 归一化、清洗、Mock、OpenAI 客户端。"""
import json
import urllib.error

import pytest

from conftest import FakeHTTPResponse, RaisingLLM, http_error
from cici.core.llm import (
    LLMError, MockLLM, OpenAILLM, USAGE_FIELD_HINTS, _is_pure_call,
    _synth_id, _unwrap, answer, call, extract_usage, loose_json,
    parse_text_calls, sanitize, tool_calls_of,
)


# ============================================================ loose_json
class TestLooseJson:
    def test_dict_passthrough_identity(self):
        d = {"a": 1}
        val, err = loose_json(d)
        assert val is d and err is None

    def test_plain_json(self):
        assert loose_json('{"x": 1}') == ({"x": 1}, None)

    def test_fenced_json_lower(self):
        assert loose_json('```json\n{"x": 1}\n```') == ({"x": 1}, None)

    def test_fenced_json_upper(self):
        assert loose_json('```JSON\n{"x": 1}\n```') == ({"x": 1}, None)

    def test_fenced_json_no_lang(self):
        assert loose_json('```\n{"x": 1}\n```') == ({"x": 1}, None)

    def test_single_quotes(self):
        assert loose_json("{'x': 1}") == ({"x": 1}, None)

    def test_noise_before_after(self):
        assert loose_json('前缀 {"x": 1} 后缀') == ({"x": 1}, None)

    def test_nested_object(self):
        assert loose_json('{"a": {"b": [1, 2]}}') == ({"a": {"b": [1, 2]}}, None)

    def test_unicode_value(self):
        assert loose_json('{"内容": "中文"}') == ({"内容": "中文"}, None)

    def test_invalid_json(self):
        val, err = loose_json('{"x": ')
        assert val == {} and "JSON 解析失败" in err

    def test_non_dict_json_list(self):
        val, err = loose_json("[1, 2]")
        assert val == {} and "顶层不是对象" in err

    def test_non_dict_json_scalar(self):
        val, err = loose_json("42")
        assert val == {} and "顶层不是对象" in err

    def test_none(self):
        val, err = loose_json(None)
        assert val == {} and "为空" in err

    def test_empty_string(self):
        val, err = loose_json("")
        assert val == {} and err

    def test_non_str_non_dict_int(self):
        val, err = loose_json(123)
        assert val == {} and "类型异常" in err

    def test_non_str_non_dict_list(self):
        val, err = loose_json([1])
        assert val == {} and "类型异常" in err


class TestUnwrap:
    def test_strips_fence(self):
        assert _unwrap('```json\n{"x": 1}\n```') == '{"x": 1}'

    def test_extracts_braces(self):
        assert _unwrap('noise {"x": 1} tail') == '{"x": 1}'

    def test_passthrough_when_no_braces(self):
        assert _unwrap("hello") == "hello"

    def test_keeps_nested_braces(self):
        assert _unwrap('{"a": {"b": 1}}') == '{"a": {"b": 1}}'


# ======================================================== _is_pure_call
class TestIsPureCall:
    @pytest.mark.parametrize("content", [
        '<tool_call>{"name": "x", "arguments": {}}</tool_call>',
        '{"name": "x", "arguments": {}}',
        '```json\n{"name": "x", "arguments": {}}\n```',
        'Action: look\n{"path": "."}',
        '工具: look\n{"path": "."}',
    ])
    def test_pure_forms(self, content):
        assert _is_pure_call(content) is True

    @pytest.mark.parametrize("content", [
        "", "   ", "我先看看", '注意 {"name": "x"} 这段',
        '{"name": bad}', '```json\n{bad}\n```',
    ])
    def test_impure_forms(self, content):
        assert _is_pure_call(content) is False


# ===================================================== parse_text_calls
class TestParseTextCalls:
    def test_tool_call_tag(self):
        content = '<tool_call>{"name": "look", "arguments": {"path": "."}}</tool_call>'
        found = parse_text_calls(content, valid_names={"look"})
        assert len(found) == 1
        assert found[0]["name"] == "look"
        assert found[0]["arguments"] == {"path": "."}
        assert found[0]["synthetic"] is True and not found[0]["parse_error"]

    def test_tool_call_tag_nested_args(self):
        content = ('<tool_call>{"name": "look", "arguments": '
                   '{"path": ".", "opts": {"deep": true}}}</tool_call>')
        found = parse_text_calls(content, valid_names={"look"})
        assert found[0]["arguments"] == {"path": ".", "opts": {"deep": True}}

    def test_tool_call_tag_custom_keys(self):
        content = '<tool_call>{"tool": "look", "args": {"p": 1}}</tool_call>'
        found = parse_text_calls(content, valid_names={"look"})
        assert found[0]["name"] == "look" and found[0]["arguments"] == {"p": 1}

    def test_tool_call_tag_tool_name_key(self):
        content = '<tool_call>{"tool_name": "look", "parameters": {"p": 1}}</tool_call>'
        found = parse_text_calls(content, valid_names={"look"})
        assert found[0]["arguments"] == {"p": 1}

    def test_fake_call_simple(self):
        found = parse_text_calls('{"name": "boom", "arguments": {}}',
                                 valid_names={"boom"})
        assert len(found) == 1 and found[0]["arguments"] == {}

    def test_fake_call_array_args(self):
        content = '{"name": "run", "arguments": {"cmds": ["a", "b"]}}'
        found = parse_text_calls(content, valid_names={"run"})
        assert found[0]["arguments"] == {"cmds": ["a", "b"]}
    def test_fake_call_nested_args_P1(self):
        content = '{"name": "look", "arguments": {"path": ".", "opts": {"deep": true}}}'
        found = parse_text_calls(content, valid_names={"look"})
        assert found[0]["parse_error"] is None
        assert found[0]["arguments"] == {"path": ".", "opts": {"deep": True}}
    def test_fake_call_deeply_nested_P1(self):
        content = '{"name": "x", "arguments": {"a": {"b": {"c": 1}}}}'
        found = parse_text_calls(content, valid_names={"x"})
        assert found[0]["arguments"] == {"a": {"b": {"c": 1}}}

    def test_action_line(self):
        found = parse_text_calls('Action: look\n{"path": "sub"}',
                                 valid_names={"look"})
        assert len(found) == 1
        assert found[0]["name"] == "look" and found[0]["arguments"] == {"path": "sub"}

    def test_action_line_colon_fullwidth(self):
        found = parse_text_calls('工具：look\n{"p": 1}', valid_names={"look"})
        assert found[0]["arguments"] == {"p": 1}

    def test_action_line_lowercase(self):
        found = parse_text_calls('action: look\n{"p": 1}', valid_names={"look"})
        assert found[0]["name"] == "look"

    def test_multi_action_lines(self):
        content = 'Action: a\n{"x": 1}\nAction: b\n{"y": 2}'
        found = parse_text_calls(content, valid_names={"a", "b"})
        assert [c["name"] for c in found] == ["a", "b"]

    def test_name_with_dot_and_hyphen(self):
        content = '<tool_call>{"name": "my.tool-v2", "arguments": {}}</tool_call>'
        found = parse_text_calls(content, valid_names={"my.tool-v2"})
        assert found[0]["name"] == "my.tool-v2"

    def test_require_pure_rejects_embedded(self):
        content = '我看了一下 {"name": "look", "arguments": {}} 结构'
        assert parse_text_calls(content, valid_names={"look"}) == []

    def test_require_pure_false_accepts_embedded(self):
        content = '注意 {"name": "look", "arguments": {"path": "."}} 这段'
        found = parse_text_calls(content, valid_names={"look"}, require_pure=False)
        assert any(c["name"] == "look" for c in found)

    def test_valid_names_filter(self):
        content = '<tool_call>{"name": "evil", "arguments": {}}</tool_call>'
        assert parse_text_calls(content, valid_names={"look"}) == []

    def test_valid_names_none_accepts_all(self):
        content = '<tool_call>{"name": "anything", "arguments": {}}</tool_call>'
        assert len(parse_text_calls(content, valid_names=None)) == 1

    def test_empty_content(self):
        assert parse_text_calls("") == []

    def test_missing_arguments_defaults_empty(self):
        content = '<tool_call>{"name": "look"}</tool_call>'
        found = parse_text_calls(content, valid_names={"look"})
        assert found[0]["arguments"] == {}

    def test_invalid_arguments_flagged(self):
        content = '<tool_call>{"name": "look", "arguments": "{bad"}</tool_call>'
        found = parse_text_calls(content, valid_names={"look"})
        assert found[0]["parse_error"]

    def test_ids_are_unique(self):
        content = ('<tool_call>{"name": "a", "arguments": {}}</tool_call>'
                   '<tool_call>{"name": "b", "arguments": {}}</tool_call>')
        found = parse_text_calls(content, valid_names={"a", "b"})
        ids = [c["id"] for c in found]
        assert len(ids) == len(set(ids))


# =========================================================== tool_calls_of
class TestToolCallsOf:
    def test_proper_tool_calls(self):
        calls = tool_calls_of(call("look", {"path": "."}))
        assert len(calls) == 1
        assert calls[0]["name"] == "look"
        assert calls[0]["arguments"] == {"path": "."}
        assert calls[0]["synthetic"] is False

    def test_multiple_tool_calls(self):
        msg = {"role": "assistant", "tool_calls": [
            {"id": "a", "function": {"name": "a", "arguments": "{}"}},
            {"id": "b", "function": {"name": "b", "arguments": "{}"}},
        ]}
        calls = tool_calls_of(msg)
        assert [c["name"] for c in calls] == ["a", "b"]

    def test_missing_id_generated(self):
        msg = {"role": "assistant", "tool_calls": [
            {"function": {"name": "a", "arguments": "{}"}}]}
        assert tool_calls_of(msg)[0]["id"] == "call_0"

    def test_invalid_arguments_flagged(self):
        calls = tool_calls_of(call("look", "{bad"))
        assert calls[0]["parse_error"]

    def test_falls_back_to_text(self):
        msg = {"role": "assistant", "content":
               '<tool_call>{"name": "look", "arguments": {}}</tool_call>'}
        calls = tool_calls_of(msg, valid_names={"look"})
        assert calls and calls[0]["synthetic"] is True

    def test_proper_takes_precedence_over_text(self):
        msg = call("real", {})
        msg["content"] = '<tool_call>{"name": "fake", "arguments": {}}</tool_call>'
        calls = tool_calls_of(msg, valid_names={"fake"})
        assert [c["name"] for c in calls] == ["real"]

    def test_no_calls_empty_content(self):
        assert tool_calls_of({"role": "assistant", "content": "hello"}) == []


# =========================================================== extract_usage
class TestExtractUsage:
    def test_deepseek_style(self):
        u = extract_usage({
            "prompt_tokens": 1000, "completion_tokens": 200,
            "prompt_cache_hit_tokens": 600, "prompt_cache_miss_tokens": 400,
            "completion_tokens_details": {"reasoning_tokens": 50},
        })
        assert u["prompt_tokens"] == 1000 and u["completion_tokens"] == 200
        assert u["cache_hit_tokens"] == 600 and u["cache_miss_tokens"] == 400
        assert u["reasoning_tokens"] == 50 and u["total_tokens"] == 1200
        assert u["anomalies"] == []

    def test_openai_alternate_names(self):
        u = extract_usage({
            "input_tokens": 30, "output_tokens": 10,
            "input_tokens_details": {"cached_tokens": 5, "uncached_tokens": 25},
            "completion_tokens_details": {"reasoning_tokens": 3},
        })
        assert u["prompt_tokens"] == 30 and u["completion_tokens"] == 10
        assert u["cache_hit_tokens"] == 5 and u["cache_miss_tokens"] == 25
        assert u["reasoning_tokens"] == 3

    def test_total_tokens_given(self):
        u = extract_usage({"prompt_tokens": 1, "completion_tokens": 1,
                           "total_tokens": 999})
        assert u["total_tokens"] == 999

    def test_total_tokens_derived(self):
        u = extract_usage({"prompt_tokens": 3, "completion_tokens": 4})
        assert u["total_tokens"] == 7

    def test_cache_hit_above_prompt_clamped(self):
        u = extract_usage({"prompt_tokens": 10, "cache_hit_tokens": 99})
        assert u["cache_hit_tokens"] == 0
        assert u["anomalies"] and "错配" in u["anomalies"][0]
        assert u["cache_miss_tokens"] == 10

    def test_negative_cache_hit_clamped(self):
        u = extract_usage({"prompt_tokens": 10, "cache_hit_tokens": -5})
        assert u["cache_hit_tokens"] == 0
        assert any("<0" in a for a in u["anomalies"])

    def test_cache_miss_derived(self):
        u = extract_usage({"prompt_tokens": 100, "cache_hit_tokens": 40})
        assert u["cache_miss_tokens"] == 60

    def test_cache_miss_zero_clamped_to_derived(self):
        u = extract_usage({"prompt_tokens": 100, "cache_hit_tokens": 40,
                           "prompt_cache_miss_tokens": -1})
        assert u["cache_miss_tokens"] == 60

    def test_empty_dict(self):
        u = extract_usage({})
        assert u["prompt_tokens"] == 0 and u["anomalies"] == []

    def test_none(self):
        assert extract_usage(None)["total_tokens"] == 0

    def test_string_numbers(self):
        u = extract_usage({"prompt_tokens": "12", "completion_tokens": "8"})
        assert u["prompt_tokens"] == 12 and u["completion_tokens"] == 8

    def test_reasoning_top_level(self):
        u = extract_usage({"reasoning_tokens": 7})
        assert u["reasoning_tokens"] == 7

    def test_kimi_style_cached_tokens(self):
        u = extract_usage({"prompt_tokens": 10, "cached_tokens": 4})
        assert u["cache_hit_tokens"] == 4

    def test_minimax_style_cache_hit(self):
        u = extract_usage({"prompt_tokens": 10, "cache_hit_tokens": 4})
        assert u["cache_hit_tokens"] == 4


class TestUsageFieldHints:
    def test_all_vendors_present(self):
        assert {"deepseek", "glm", "qwen", "kimi", "minimax", "bailian"} <= set(USAGE_FIELD_HINTS)

    def test_each_has_cache_hit_and_reasoning(self):
        for name, hints in USAGE_FIELD_HINTS.items():
            assert "cache_hit" in hints and "reasoning" in hints, name


# ============================================================== sanitize
class TestSanitize:
    def test_drops_internal_fields(self):
        msg = {"role": "assistant", "content": "ok", "reasoning": "secret",
               "_usage": {"x": 1}, "foo": "bar"}
        assert sanitize(msg) == {"role": "assistant", "content": "ok"}

    def test_content_none_with_calls(self):
        clean = sanitize({"role": "assistant", "content": None,
                          "tool_calls": [{"id": "c", "function": {"name": "a", "arguments": "{}"}}]})
        assert clean["content"] is None and "tool_calls" in clean

    def test_content_none_without_calls(self):
        assert sanitize({"role": "assistant", "content": None})["content"] == ""

    def test_default_role(self):
        assert sanitize({})["role"] == "assistant"

    def test_keeps_tool_call_structure(self):
        clean = sanitize(call("look", {"path": "."}))
        tc = clean["tool_calls"][0]
        assert tc["id"] == "call_look" and tc["type"] == "function"
        assert tc["function"]["name"] == "look"
        assert json.loads(tc["function"]["arguments"]) == {"path": "."}

    def test_missing_id_generated(self):
        clean = sanitize({"tool_calls": [{"function": {"name": "a", "arguments": ""}}]})
        assert clean["tool_calls"][0]["id"] == "call_0"
        assert clean["tool_calls"][0]["function"]["arguments"] == "{}"

    def test_returns_new_dict(self):
        msg = {"role": "assistant", "content": "x"}
        assert sanitize(msg) is not msg


# ============================================================ MockLLM etc
class TestMockLLM:
    def test_script_order(self):
        a, b = answer("a"), answer("b")
        m = MockLLM([a, b])
        assert m.chat([], []) == {**a, "_usage": m.usage}
        assert m.chat([], []) == {**b, "_usage": m.usage}

    def test_exhausted_raises(self):
        m = MockLLM([])
        with pytest.raises(LLMError, match="脚本已用尽"):
            m.chat([], [])

    def test_calls_counter(self):
        m = MockLLM([answer("a"), answer("b"), answer("c")])
        m.chat([], []); m.chat([], [])
        assert m.calls == 2

    def test_seen_history(self):
        m = MockLLM([answer("a")])
        msgs = [{"role": "user", "content": "hi"}]
        m.chat(msgs, [])
        assert m.seen == [msgs]

    def test_custom_usage(self):
        m = MockLLM([answer("a")], usage={"prompt_tokens": 7})
        assert m.chat([], [])["_usage"] == {"prompt_tokens": 7}

    def test_custom_model(self):
        assert MockLLM([], model="m2").model == "m2"


class TestHelpers:
    def test_call_with_dict(self):
        m = call("look", {"path": "."})
        assert json.loads(m["tool_calls"][0]["function"]["arguments"]) == {"path": "."}

    def test_call_with_str(self):
        m = call("look", '{"raw": 1}')
        assert m["tool_calls"][0]["function"]["arguments"] == '{"raw": 1}'

    def test_call_custom_id(self):
        assert call("a", {}, id="myid")["tool_calls"][0]["id"] == "myid"

    def test_answer(self):
        assert answer("hi") == {"role": "assistant", "content": "hi"}

    def test_synth_id_unique(self):
        assert _synth_id("x") != _synth_id("x")

    def test_llm_error_is_exception(self):
        assert issubclass(LLMError, Exception)


# =========================================================== OpenAILLM
class TestOpenAILLM:
    def test_defaults_from_env(self, monkeypatch):
        monkeypatch.setenv("CICI_BASE_URL", "https://env.example/")
        monkeypatch.setenv("CICI_API_KEY", "envkey")
        monkeypatch.setenv("CICI_MODEL", "envmodel")
        llm = OpenAILLM()
        assert llm.base_url == "https://env.example"
        assert llm.api_key == "envkey" and llm.model == "envmodel"

    def test_explicit_args_override_env(self, monkeypatch):
        monkeypatch.setenv("CICI_MODEL", "envmodel")
        llm = OpenAILLM(model="explicit", base_url="http://x/", api_key="k")
        assert llm.model == "explicit" and llm.base_url == "http://x"

    def test_chat_success_payload(self, monkeypatch):
        captured = {}

        class Resp(FakeHTTPResponse):
            def __enter__(self):
                return self

        def fake_urlopen(req, timeout):
            captured["url"] = req.full_url
            captured["headers"] = dict(req.headers)
            captured["data"] = json.loads(req.data.decode())
            captured["timeout"] = timeout
            return Resp({"choices": [{"message": {"role": "assistant", "content": "hi"}}],
                         "usage": {"prompt_tokens": 5}})

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        llm = OpenAILLM(base_url="http://api", api_key="KEY", model="m",
                        temperature=0.5, timeout=9)
        msg = llm.chat([{"role": "user", "content": "q"}], [])
        assert msg["content"] == "hi"
        assert msg["_usage"] == {"prompt_tokens": 5}
        assert captured["url"] == "http://api/chat/completions"
        assert captured["timeout"] == 9
        assert captured["headers"]["Authorization"] == "Bearer KEY"
        assert captured["data"]["model"] == "m"
        assert captured["data"]["temperature"] == 0.5
        assert "tools" not in captured["data"]

    def test_chat_with_tools(self, monkeypatch):
        captured = {}

        def fake_urlopen(req, timeout):
            captured["data"] = json.loads(req.data.decode())
            return FakeHTTPResponse({"choices": [{"message": {}}]})

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        tools = [{"type": "function", "function": {"name": "a"}}]
        OpenAILLM().chat([], tools)
        assert captured["data"]["tools"] == tools
        assert captured["data"]["tool_choice"] == "auto"

    def test_extra_body_override(self, monkeypatch):
        captured = {}

        def fake_urlopen(req, timeout):
            captured["data"] = json.loads(req.data.decode())
            return FakeHTTPResponse({"choices": [{"message": {}}]})

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        OpenAILLM(model="orig", extra_body={"model": "override", "top_p": 0.9}).chat([], [])
        assert captured["data"]["model"] == "override"
        assert captured["data"]["top_p"] == 0.9

    def test_no_temperature_key_when_none(self, monkeypatch):
        captured = {}

        def fake_urlopen(req, timeout):
            captured["data"] = json.loads(req.data.decode())
            return FakeHTTPResponse({"choices": [{"message": {}}]})

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        OpenAILLM().chat([], [])
        assert "temperature" not in captured["data"]

    def test_http_error_to_llm_error(self, monkeypatch):
        monkeypatch.setattr("urllib.request.urlopen",
                            lambda *a, **k: (_ for _ in ()).throw(http_error(429, b'rate')))
        with pytest.raises(LLMError, match="HTTP 429"):
            OpenAILLM().chat([], [])

    def test_http_error_body_included(self, monkeypatch):
        monkeypatch.setattr("urllib.request.urlopen",
                            lambda *a, **k: (_ for _ in ()).throw(
                                http_error(500, b'server exploded')))
        with pytest.raises(LLMError, match="server exploded"):
            OpenAILLM().chat([], [])

    def test_url_error_to_llm_error(self, monkeypatch):
        err = urllib.error.URLError("no network")
        monkeypatch.setattr("urllib.request.urlopen",
                            lambda *a, **k: (_ for _ in ()).throw(err))
        with pytest.raises(LLMError, match="URLError"):
            OpenAILLM().chat([], [])

    def test_timeout_to_llm_error(self, monkeypatch):
        monkeypatch.setattr("urllib.request.urlopen",
                            lambda *a, **k: (_ for _ in ()).throw(TimeoutError("slow")))
        with pytest.raises(LLMError, match="TimeoutError"):
            OpenAILLM().chat([], [])

    def test_bad_json_response_to_llm_error(self, monkeypatch):
        monkeypatch.setattr("urllib.request.urlopen",
                            lambda *a, **k: FakeHTTPResponse("not json"))
        with pytest.raises(LLMError, match="JSONDecodeError"):
            OpenAILLM().chat([], [])

    def test_missing_choices_to_llm_error(self, monkeypatch):
        monkeypatch.setattr("urllib.request.urlopen",
                            lambda *a, **k: FakeHTTPResponse({"foo": "bar"}))
        with pytest.raises(LLMError, match="响应结构异常"):
            OpenAILLM().chat([], [])

    def test_empty_choices_to_llm_error(self, monkeypatch):
        monkeypatch.setattr("urllib.request.urlopen",
                            lambda *a, **k: FakeHTTPResponse({"choices": []}))
        with pytest.raises(LLMError, match="响应结构异常"):
            OpenAILLM().chat([], [])

    def test_usage_missing_defaults_empty(self, monkeypatch):
        monkeypatch.setattr("urllib.request.urlopen",
                            lambda *a, **k: FakeHTTPResponse(
                                {"choices": [{"message": {"content": "x"}}]}))
        msg = OpenAILLM().chat([], [])
        assert msg["_usage"] == {}

    def test_ensure_ascii_false_in_payload(self, monkeypatch):
        captured = {}

        def fake_urlopen(req, timeout):
            captured["raw"] = req.data.decode()
            return FakeHTTPResponse({"choices": [{"message": {}}]})

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        OpenAILLM().chat([{"role": "user", "content": "中文"}], [])
        assert "中文" in captured["raw"]
