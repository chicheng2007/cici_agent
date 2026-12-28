from __future__ import annotations
import copy,itertools,json,time,uuid
from collections import deque
from functools import partial
from pathlib import Path
from typing import Any, Callable
from .dispatch import as_tool_call, dispatch_tool, sentinel
from .events import Event
from .invariants import check_rewrite, heal_orphan_tool_calls, units_of, verify_pairing
from .llm import LLM, LLMError
from .models import Budget, Result, Task, estimate_step_cost
from .parsing import sanitize, tool_calls_of
from .usage import extract_usage
from .record import FormatError, Recorder, load_state
__all__ = ['Kernel', 'LLM', 'Budget', 'Task', 'Result', 'check_rewrite', 'heal_orphan_tool_calls', 'units_of', 'verify_pairing']
def _deadline(start: float, seconds: float | None) -> float | None: return start + seconds if seconds else None
class Kernel:
    DEFAULT_SYSTEM = '你是 Cici，一个在本地工作区里干活的 agent。一次只做一件事：先看清楚，再动手；每次调用工具只解决一个问题。'
    def __init__(self, llm: LLM, dispatch: Callable[[str, dict], str], tools: list[dict] | None=None, system: str | None=None, recorder: Recorder | None=None, on_event: Callable[[Event], None] | None=None, max_retries: int=4, retry_base: float=1.0, before_call: Callable[[list[dict]], list[dict]] | None=None, max_calls_per_step: int | None=None, stagnation_window: int=0, strict_resume: bool=False, keep_last_units: int=0, stream: bool=False, recorder_factory: Callable[[Path], Recorder] | None=None) -> None:
        self.llm = llm
        self.dispatch = dispatch
        self.tools = tools or []
        self.system = system or self.DEFAULT_SYSTEM
        self.recorder = recorder
        self.on_event = on_event
        self.max_retries = max_retries
        self.retry_base = retry_base
        self.before_call = before_call
        self._before_trigger = getattr(before_call, 'trigger_msgs', 0) if before_call else 0
        self.max_calls_per_step = max_calls_per_step
        self.stagnation_window = stagnation_window
        self.strict_resume = strict_resume
        self.keep_last_units = keep_last_units
        self.stream = bool(stream)
        self.recorder_factory = recorder_factory or partial(Recorder, model=getattr(self.llm, 'model', None))
        self.tool_names: set[str] = set()
        for t in self.tools:
            fn = t.get('function') if isinstance(t, dict) else None
            name = fn.get('name') if isinstance(fn, dict) else None
            if isinstance(name, str) and name:
                self.tool_names.add(name)
        self._stop = False
        self._recent: deque[str] = deque(maxlen=max(1, stagnation_window or 0))
        self._meter_blind = 0
        self._pending_usage: list[tuple[str, dict]] = []
        self._last_step_cost = 0.0
        self._judge_history = False
        self._run_tail: list[dict] | None = None
        self._resume_run_tail: list[dict] | None = None
    def set_before_call(self, fn) -> None: self.before_call = fn; self._before_trigger = getattr(fn, 'trigger_msgs', 0) if fn is not None else 0
    def request_stop(self) -> None: self._stop = True
    def close(self) -> None:
        if self.recorder is not None:
            try:
                self.recorder.close()
            except Exception:
                pass
    def report_external_usage(self, source: str, usage: dict) -> None:
        if usage:
            self._pending_usage.append((source, extract_usage(usage)))
    def _emit(self, kind: str, step: int, **data: Any) -> None:
        if self.on_event:
            try:
                self.on_event(Event(kind, step, data))
            except Exception:
                pass
    def _record(self, kind: str, step: int, data: Any) -> None:
        if not self.recorder:
            return
        try:
            self.recorder.append(kind, step, data)
        except Exception as e:
            self._emit('record_error', step, record_kind=kind, error=f'{type(e).__name__}: {e}'[:200])
    def run(self, task: Task) -> Result:
        budget = task.budget
        self._recent.clear()
        self._last_step_cost = 0.0
        self._resume_run_tail = None
        self._judge_history = bool(task.judge_history)
        if budget.cost and (not (budget.price_in or budget.price_out)):
            self._emit('budget', 0, limit='cost', note='price_in/price_out 均为 0：cost 预算不会生效')
            self._record('budget', 0, {'limit': 'cost', 'note': 'price_in/price_out are zero; cost budget is inert'})
        try:
            msgs = self._initial_messages(task)
        except FormatError as e:
            self._emit('fatal', 0, error=str(e))
            return Result(reason='fatal', answer=None, messages=[], error=str(e))
        healed = heal_orphan_tool_calls(msgs)
        for m in healed:
            self._record('message', 0, m)
        if task.judge_history:
            seed = self._resume_run_tail or msgs
            run_tail = [copy.deepcopy(m) for m in seed]
        else:
            run_tail = [copy.deepcopy(m) for m in healed]
        self._run_tail = run_tail
        if healed:
            self._emit('healed', 0, count=len(healed))
            self._record('healed', 0, {'count': len(healed)})
        self._synth_salt = uuid.uuid4().hex[:8]
        self._call_uid = itertools.count(1)
        start = time.monotonic()
        usage_total = {'prompt_tokens': 0, 'completion_tokens': 0, 'cache_hit_tokens': 0, 'cache_miss_tokens': 0, 'reasoning_tokens': 0, 'total_tokens': 0}
        cost = 0.0
        est_cost = 0.0
        step = 0
        self._meter_blind = 0
        try:
            total_steps = max(0, int(budget.steps or 0))
        except (TypeError, ValueError):
            total_steps = 0
        for step in range(1, total_steps + 1):
            if self._stop:
                return self._finish('interrupted', None, msgs, step - 1, usage_total, cost)
            if self.before_call:
                msgs = self._apply_before_call(msgs, step)
            while self._pending_usage:
                src, u = self._pending_usage.pop(0)
                for k in usage_total:
                    usage_total[k] += u.get(k, 0) or 0
                charged = budget.charge(u)
                cost += charged
                self._emit('external_usage', step, source=src, cost=round(charged, 6), cache_hit_tokens=u.get('cache_hit_tokens', 0), reasoning_tokens=u.get('reasoning_tokens', 0))
                self._record('external_usage', step, {'source': src, 'usage': u, 'cost': round(charged, 6)})
            if budget.cost and cost > budget.cost:
                self._emit('budget', step, limit='cost', used=round(cost, 4), source='compaction')
                return self._finish('budget', None, msgs, step - 1, usage_total, cost, error='cost exceeded after compaction')
            if budget.seconds and time.monotonic() - start > budget.seconds:
                self._emit('budget', step, limit='seconds')
                return self._finish('budget', None, msgs, step - 1, usage_total, cost)
            self._emit('step_start', step)
            try:
                msg = self._chat_with_retry(msgs, step, deadline=_deadline(start, budget.seconds))
            except LLMError as e:
                self._emit('fatal', step, error=str(e))
                self._record('fatal', step, {'error': str(e)})
                return self._finish('fatal', None, msgs, step - 1, usage_total, cost, error=str(e))
            finish_reason = msg.pop('_finish_reason', None)
            raw_usage = msg.pop('_usage', {}) or {}
            if finish_reason == 'length':
                self._emit('llm_truncated', step, model=getattr(self.llm, 'model', None))
                self._record('llm_truncated', step, {'model': getattr(self.llm, 'model', None)})
            blind_exceeded = False
            if not raw_usage:
                self._meter_blind += 1
                est = self._estimate_step_cost(budget, cost, step, msgs)
                cost += est
                est_cost += est
                self._emit('metering_gap', step, model=getattr(self.llm, 'model', None), streak=self._meter_blind, estimated_cost=round(est, 6))
                self._record('metering_gap', step, {'model': getattr(self.llm, 'model', None), 'streak': self._meter_blind, 'estimated_cost': round(est, 6)})
                blind_exceeded = bool(budget.meter_blind_limit and self._meter_blind >= budget.meter_blind_limit)
            else:
                self._meter_blind = 0
                usage = extract_usage(raw_usage)
                if usage.get('anomalies'):
                    detail = '; '.join(usage['anomalies'])
                    self._emit('metering_gap', step, reason=detail)
                    self._record('metering_gap', step, {'anomalies': usage['anomalies']})
                for k in usage_total:
                    usage_total[k] += usage.get(k, 0) or 0
                charged = budget.charge(usage)
                cost += charged
                self._last_step_cost = charged
            clean = sanitize(msg, salt=f'{self._synth_salt}_{next(self._call_uid)}_')
            calls = tool_calls_of(clean, valid_names=self.tool_names)
            if calls and (not clean.get('tool_calls')):
                for c in calls:
                    if c.get('synthetic'):
                        c['id'] = f"{c['id']}-{self._synth_salt}"
                clean['tool_calls'] = [as_tool_call(c) for c in calls]
            self._record('message', step, clean)
            msgs.append(clean)
            run_tail.append(copy.deepcopy(clean))
            self._emit('assistant', step, content=clean.get('content'), tool_calls=[c['name'] for c in calls], synthetic=any((c['synthetic'] for c in calls)))
            if blind_exceeded:
                return self._finish('budget', None, msgs, step, usage_total, cost, error=f'metering blind: 连续 {self._meter_blind} 步没有 usage，停止以免超支')
            if usage_total['prompt_tokens'] and cost > 0 and (est_cost > budget.meter_blind_ratio * cost):
                return self._finish('budget', None, msgs, step, usage_total, cost, error=f'metering unreliable: 估算成本占比 {est_cost / cost:.0%} 过高')
            if not calls:
                text = clean.get('content') or ''
                if self._check_success(task, run_tail, step):
                    return self._finish('success', text, msgs, step, usage_total, cost)
                return self._finish('answer', text, msgs, step, usage_total, cost)
            for i, c in enumerate(calls):
                if self._stop or (self.max_calls_per_step and i >= self.max_calls_per_step):
                    for rest in calls[i:]:
                        tmsg = sentinel(rest)
                        self._record('message', step, tmsg)
                        msgs.append(tmsg)
                        run_tail.append(copy.deepcopy(tmsg))
                    break
                self._emit('tool_start', step, name=c['name'], arguments=c['arguments'])
                result = dispatch_tool(self.dispatch, c)
                repeat = self._track_repeat(c, result)
                self._emit('tool_end', step, name=c['name'], chars=len(result), error=c.get('parse_error'), repeat_count=repeat)
                tmsg = {'role': 'tool', 'tool_call_id': c['id'], 'name': c['name'], 'content': result}
                self._record('message', step, tmsg)
                msgs.append(tmsg)
                run_tail.append(copy.deepcopy(tmsg))
            if self._check_success(task, run_tail, step):
                return self._finish('success', None, msgs, step, usage_total, cost)
            total_tokens = usage_total['prompt_tokens'] + usage_total['completion_tokens']
            if budget.tokens and total_tokens > budget.tokens:
                self._emit('budget', step, limit='tokens', used=total_tokens)
                return self._finish('budget', None, msgs, step, usage_total, cost)
            if budget.cost and cost > budget.cost:
                self._emit('budget', step, limit='cost', used=round(cost, 4))
                return self._finish('budget', None, msgs, step, usage_total, cost)
            if budget.seconds and time.monotonic() - start > budget.seconds:
                self._emit('budget', step, limit='seconds', used=round(time.monotonic() - start, 1))
                return self._finish('budget', None, msgs, step, usage_total, cost)
        return self._finish('steps', None, msgs, step, usage_total, cost)
    def resume(self, path: str | Path, task: Task | None=None, instruction: str | None=None, strict: bool | None=None) -> Result:
        try:
            state = load_state(path)
        except FormatError as e:
            self._emit('fatal', 0, error=str(e))
            return Result(reason='fatal', answer=None, messages=[], error=str(e))
        msgs = state['messages']
        if not msgs:
            err = f'没有可续跑的历史: {path}'
            self._emit('fatal', 0, error=err)
            self._record('fatal', 0, {'error': err})
            return Result(reason='fatal', answer=None, messages=[], error=err)
        if self.recorder is None:
            try:
                self.recorder = self.recorder_factory(path)
            except Exception as e:
                err = f'续跑的记录不可写: {type(e).__name__}: {e}'
                self._emit('fatal', 0, error=err)
                self._record('fatal', 0, {'error': err})
                return Result(reason='fatal', answer=None, messages=msgs, error=err)
        strict = self.strict_resume if strict is None else strict
        problems: list[str] = []
        meta = state['meta']
        llm_model = getattr(self.llm, 'model', None)
        if meta.get('model') and llm_model and (meta['model'] != llm_model):
            problems.append(f"model {meta['model']} -> {llm_model}")
        hist_instr = next((m.get('content') for m in msgs if m.get('role') == 'user'), None)
        new_instr = (task.instruction if task else instruction) or ''
        if new_instr and hist_instr and (str(new_instr).strip() != str(hist_instr).strip()):
            problems.append('instruction 与历史不一致（可能接错了题）')
        if problems:
            self._emit('resume_mismatch', 0, problems=problems, strict=strict)
            self._record('resume_mismatch', 0, {'problems': problems, 'strict': strict})
            if strict:
                return Result(reason='fatal', answer=None, messages=msgs, error='续跑校验失败: ' + '; '.join(problems))
        t = task or Task(instruction='', resume_from=Path(path))
        t.resume_from = Path(path)
        self._emit('step_start', 0, resumed_from=str(path), messages=len(msgs))
        return self.run(t)
    def _initial_messages(self, task: Task) -> list[dict]:
        if task.history:
            msgs = [dict(m) for m in task.history]
            if msgs and msgs[0].get('role') != 'system':
                msgs.insert(0, {'role': 'system', 'content': self.system})
            if not msgs:
                msgs = [{'role': 'system', 'content': self.system}]
            return msgs
        if task.resume_from:
            state = load_state(task.resume_from)
            self._resume_run_tail = state.get('run_tail')
            msgs = state['messages']
            if msgs:
                if msgs[0].get('role') != 'system':
                    msgs.insert(0, {'role': 'system', 'content': self.system})
                    self._record('message', 0, msgs[0])
                return msgs
        msgs = [{'role': 'system', 'content': self.system}]
        if task.instruction:
            msgs.append({'role': 'user', 'content': task.instruction})
        if self.recorder:
            for m in msgs:
                self._record('message', 0, m)
        return msgs
    def _apply_before_call(self, msgs: list[dict], step: int) -> list[dict]:
        if self._before_trigger and len(msgs) <= self._before_trigger:
            return msgs
        snapshot = copy.deepcopy(msgs)
        try:
            new_msgs = self.before_call(msgs)
        except Exception as e:
            err = f'{type(e).__name__}: {e}'
            self._emit('compacted', step, ok=False, error=err)
            self._record('compacted', step, {'ok': False, 'error': err})
            return snapshot
        if not isinstance(new_msgs, list) or not new_msgs:
            err = 'before_call 必须返回非空 list'
            self._emit('compacted', step, ok=False, error=err)
            self._record('compacted', step, {'ok': False, 'error': err})
            return snapshot
        if not all((isinstance(m, dict) for m in new_msgs)):
            err = 'before_call 返回的历史含非 dict 元素'
            self._emit('compacted', step, ok=False, error=err)
            self._record('compacted', step, {'ok': False, 'error': err})
            return snapshot
        ok, how = check_rewrite(snapshot, new_msgs, self.keep_last_units)
        if not ok:
            self._emit('compacted', step, ok=False, error=how)
            self._record('compacted', step, {'ok': False, 'error': how})
            return snapshot
        problem = verify_pairing(new_msgs)
        if problem:
            self._emit('compacted', step, ok=False, error=problem)
            self._record('compacted', step, {'ok': False, 'error': problem})
            return snapshot
        if how == 'noop':
            self._emit('compacted', step, ok=True, how='noop', before=len(snapshot), after=len(snapshot))
            return snapshot
        epoch = None
        if self.recorder:
            epoch = self.recorder.checkpoint(new_msgs, step, run_tail=self._run_tail if self._judge_history else None)
        self._emit('compacted', step, ok=True, how=how, before=len(snapshot), after=len(new_msgs), epoch=epoch)
        self._record('compacted', step, {'ok': True, 'how': how, 'before': len(snapshot), 'after': len(new_msgs), 'epoch': epoch})
        return new_msgs
    def _chat_with_retry(self, msgs: list[dict], step: int, deadline: float | None=None) -> dict:
        streaming = self.stream and callable(getattr(self.llm, 'chat_stream', None))
        last: LLMError | None = None
        attempts = max(1, self.max_retries)
        for attempt in range(attempts):
            if deadline is not None and time.monotonic() > deadline:
                raise last or LLMError('budget.seconds 已耗尽，放弃重试')
            try:
                if streaming:
                    return self._collect_stream(msgs, step)
                return self.llm.chat(msgs, self.tools)
            except LLMError as e:
                last = e
                if not getattr(e, 'retryable', True) or attempt == attempts - 1:
                    raise
                delay = self.retry_base * 2 ** attempt
                if deadline is not None and time.monotonic() + delay > deadline:
                    self._emit('retry', step, attempt=attempt + 1, delay=0, error='budget.seconds 不足，放弃重试')
                    raise
                self._emit('retry', step, attempt=attempt + 1, delay=delay, error=str(e)[:200])
                self._record('retry', step, {'attempt': attempt + 1, 'error': str(e)[:200]})
                if delay:
                    time.sleep(delay)
        raise last or LLMError('no llm attempt configured')
    def _track_repeat(self, c: dict, result: str) -> int:
        if not self.stagnation_window:
            return 0
        key = f"{c['name']}:{hash(json.dumps(c.get('arguments'), sort_keys=True, ensure_ascii=False))}:{hash(result)}"
        self._recent.append(key)
        n = sum((1 for k in self._recent if k == key))
        return n if n >= 2 else 0
    def _estimate_step_cost(self, budget: Budget, cost_so_far: float, step: int, msgs: list[dict] | None=None) -> float: return estimate_step_cost(budget, cost_so_far, step, self._last_step_cost, msgs)
    def _collect_stream(self, msgs: list[dict], step: int) -> dict:
        text: list[str] = []
        reasoning: list[str] = []
        calls: dict[int, dict] = {}
        usage: dict = {}
        finish = None
        for chunk in self.llm.chat_stream(msgs, self.tools):
            if not isinstance(chunk, dict):
                continue
            u = chunk.get('usage')
            if isinstance(u, dict) and u:
                usage = u
            fr = chunk.get('finish_reason')
            if fr:
                finish = fr
            delta = chunk.get('delta')
            if isinstance(delta, str) and delta:
                text.append(delta)
                self._emit('assistant_delta', step, delta=delta)
            rc = chunk.get('reasoning_content') or chunk.get('reasoning')
            if isinstance(rc, str) and rc:
                reasoning.append(rc)
            for tc in chunk.get('tool_calls') or []:
                if not isinstance(tc, dict):
                    continue
                idx = tc.get('index', 0)
                if not isinstance(idx, int):
                    idx = 0
                cur = calls.setdefault(idx, {'id': '', 'type': 'function', 'function': {'name': '', 'arguments': ''}})
                cid = tc.get('id')
                if isinstance(cid, str) and cid:
                    cur['id'] = cid
                fn = tc.get('function')
                if isinstance(fn, dict):
                    name = fn.get('name')
                    if isinstance(name, str) and name:
                        cur['function']['name'] += name
                    args = fn.get('arguments')
                    if isinstance(args, str) and args:
                        cur['function']['arguments'] += args
        msg: dict = {'role': 'assistant', 'content': ''.join(text) or None}
        if reasoning:
            msg['reasoning_content'] = ''.join(reasoning)
        if calls:
            msg['tool_calls'] = [calls[i] for i in sorted(calls)]
        msg['_usage'] = usage
        msg['_finish_reason'] = finish
        return msg
    def _check_success(self, task: Task, run_tail: list[dict], step: int) -> bool:
        if not task.success:
            return False
        try:
            return bool(task.success(run_tail))
        except Exception as e:
            err = f'{type(e).__name__}: {e}'
            self._emit('success_error', step, error=err)
            self._record('success_error', step, {'error': err})
            return False
    def _finish(self, reason: str, answer: str | None, msgs: list[dict], step: int, usage: dict, cost: float, error: str | None=None) -> Result:
        self._stop = False
        added = heal_orphan_tool_calls(msgs)
        for m in added:
            self._record('message', step, m)
        if added:
            self._emit('healed', step, count=len(added))
            self._record('healed', step, {'count': len(added)})
        self._record('done', step, {'reason': reason, 'answer': answer, 'error': error})
        self._emit('done', step, reason=reason, answer=answer, cost=round(cost, 6))
        return Result(reason=reason, answer=answer, messages=msgs, steps=step, usage=dict(usage), cost=round(cost, 6), error=error)
