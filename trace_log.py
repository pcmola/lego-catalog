"""LEGO Catalog 상세 실행 로그.

콘솔에는 읽기 쉬운 단계 로그를, logs/traces/ 아래에는 재현 가능한 JSONL 한 줄을 남긴다.
API 키와 인증 값은 이 모듈에 전달하지 않는다.
"""
from __future__ import annotations

import contextvars
import json
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TRACE_DIR = ROOT / 'logs' / 'traces'
CURRENT = contextvars.ContextVar('catalog_trace', default=None)
WRITE_LOCK = threading.Lock()

def short(value, limit=100):
    text = str(value).replace('\n', ' ').replace('\r', ' ')
    return text if len(text) <= limit else text[:limit - 3] + '...'

def attrs(values):
    return ' '.join(f'{key}={short(value)}' for key, value in values.items() if value not in (None, '', [], ()))

class Span:
    def __init__(self, owner, name, values):
        self.owner, self.name, self.values = owner, name, dict(values)
        self.number = len(owner.spans) + 1
        self.depth = len(owner.stack)
        self.started = time.perf_counter()
        self.elapsed = 0.0
        self.status = 'ok'
        self.error = None

    def set(self, **values):
        self.values.update(values)
        return self

    def fail(self, error):
        self.status = 'error'
        self.error = short(error)
        return self

    def record(self):
        return {'no': self.number, 'name': self.name, 'depth': self.depth,
                'offset_ms': round((self.started - self.owner.started_clock) * 1000, 1),
                'ms': round(self.elapsed * 1000, 1), 'status': self.status,
                'error': self.error, 'attrs': self.values}

class Trace:
    def __init__(self, service, name, values):
        self.service, self.name, self.values = service, name, dict(values)
        self.trace_id = uuid.uuid4().hex[:8]
        self.started = datetime.now()
        self.started_clock = time.perf_counter()
        self.spans = []
        self.stack = []
        self.reasoning = []
        self.plan_items = []
        self.status = 'ok'
        self.error = None

    def set(self, **values):
        self.values.update(values)
        return self

    def log(self, message):
        print(f'{datetime.now():%H:%M:%S} [{self.trace_id}] {message}', flush=True)

@contextmanager
def trace(service, name, **values):
    current = Trace(service, name, values)
    token = CURRENT.set(current)
    current.log(f'▶ {name}  {attrs(values)}')
    try:
        yield current
    except BaseException as error:
        current.status = 'error'
        current.error = f'{type(error).__name__}: {short(error)}'
        raise
    finally:
        CURRENT.reset(token)
        elapsed = (time.perf_counter() - current.started_clock) * 1000
        current.log(f'■ {name} {current.status} {elapsed:,.0f}ms' + (f'  error={current.error}' if current.error else ''))
        _write(current, elapsed)

@contextmanager
def span(name, **values):
    owner = CURRENT.get()
    if owner is None:
        yield _NullSpan()
        return
    item = Span(owner, name, values)
    owner.spans.append(item)
    owner.stack.append(item)
    owner.log(f'  · {item.number:02d} {name}  시작' + (f'  {attrs(values)}' if values else ''))
    try:
        yield item
    except BaseException as error:
        item.fail(f'{type(error).__name__}: {error}')
        raise
    finally:
        owner.stack.pop()
        item.elapsed = time.perf_counter() - item.started
        owner.log(f'  {"✗" if item.status == "error" else "✓"} {item.number:02d} {name}  {item.elapsed * 1000:,.0f}ms' + (f'  {attrs(item.values)}' if item.values else ''))

class _NullSpan:
    def set(self, **_): return self
    def fail(self, _): return self

def think(kind, message, **values):
    owner = CURRENT.get()
    text = f'  [{kind}] {message}' + (f'  {attrs(values)}' if values else '')
    if owner:
        owner.reasoning.append({'offset_ms': round((time.perf_counter() - owner.started_clock) * 1000, 1), 'kind': kind, 'message': message, 'attrs': values})
        owner.log(text)
    else:
        print(text, flush=True)

def plan(goal, steps):
    owner = CURRENT.get()
    if owner:
        owner.plan_items = [{'name': name, 'description': description, 'status': 'planned'} for name, description in steps]
    think('Planning', f'{goal} · {len(steps)}단계')

def step(name, note=''):
    think('Step', f'{name}' + (f' · {note}' if note else ''))

def _write(owner, elapsed):
    record = {'trace_id': owner.trace_id, 'service': owner.service, 'name': owner.name,
              'start': owner.started.isoformat(timespec='milliseconds'), 'ms': round(elapsed, 1),
              'status': owner.status, 'error': owner.error, 'attrs': owner.values,
              'plan': owner.plan_items or None, 'reasoning': owner.reasoning or None,
              'spans': [item.record() for item in owner.spans]}
    try:
        TRACE_DIR.mkdir(parents=True, exist_ok=True)
        path = TRACE_DIR / f'{owner.service}-{owner.started:%Y%m%d}.jsonl'
        with WRITE_LOCK, path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + '\n')
        cutoff = owner.started - timedelta(days=14)
        for old in TRACE_DIR.glob(f'{owner.service}-*.jsonl'):
            if datetime.fromtimestamp(old.stat().st_mtime) < cutoff:
                old.unlink(missing_ok=True)
    except OSError as error:
        print(f'[trace-write-error] {error}', flush=True)
