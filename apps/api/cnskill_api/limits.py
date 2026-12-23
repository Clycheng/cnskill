"""按键值的滑动窗口限流，存在内存里。多副本部署时请换成网关限流。"""
from __future__ import annotations

import threading
import time
from collections import deque

from fastapi import HTTPException


class RateLimiter:
    def __init__(self, limit: int, window: float = 60, message: str = "请求太频繁，请一分钟后再试"):
        self.limit, self.window, self.message = limit, window, message
        self.hits: dict[str, deque[float]] = {}
        self.lock = threading.Lock()

    def check(self, key: str) -> None:
        if self.limit <= 0:
            return
        now = time.monotonic()
        with self.lock:
            if len(self.hits) > 10000:  # 防止内存无限增长：清掉窗口内没有请求的
                self.hits = {k: v for k, v in self.hits.items() if v and now - v[-1] <= self.window}
            q = self.hits.setdefault(key, deque())
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                raise HTTPException(429, self.message)
            q.append(now)
