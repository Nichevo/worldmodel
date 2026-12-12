"""Answers turned into JSON on the worker thread that worked them out, not on the server's one main thread.

FastAPI runs a plain (def) call on a worker thread, but then turns what it returns into JSON
(jsonable_encoder, a pure-Python walk of every value, and json.dumps) on the main thread, the one
that also takes every new request. A big answer (the indicator list, the refresh log, a map layer)
held it for a second or more, and with several at once even /health waited: the API looked frozen.

JSONRoute wraps each plain call so the JSON is made on its own worker thread, with json.dumps in C
(jsonable_encoder only for the odd value json does not know, such as a date), and hands back the
finished bytes. Calls that return a Response, async calls and calls with their own response class
or status are left as they were.
"""

from __future__ import annotations

import functools
import inspect
import json
import math
from typing import Any

from fastapi import Response
from fastapi.datastructures import DefaultPlaceholder
from fastapi.encoders import jsonable_encoder
from fastapi.routing import APIRoute

from worldmodel_api import speed


def _default(o: Any) -> Any:
    # Whatever json does not know (dates, Decimals, sets, models...) as FastAPI would give it.
    return jsonable_encoder(o)


def _finite(data: Any) -> Any:
    if isinstance(data, float):
        return data if math.isfinite(data) else None
    if isinstance(data, dict):
        return {k: _finite(v) for k, v in data.items()}
    if isinstance(data, (list, tuple)):
        return [_finite(v) for v in data]
    return data


def encode(content: Any) -> bytes:
    """JSON bytes as FastAPI's own response would hold them (compact, UTF-8). A value that is not a
    number (NaN, infinity) becomes null rather than failing the whole answer."""
    try:
        text = json.dumps(content, ensure_ascii=False, allow_nan=False, separators=(",", ":"), default=_default)
    except ValueError:  # NaN or infinity somewhere
        text = json.dumps(_finite(jsonable_encoder(content)), ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except TypeError:  # keys json cannot take (a date, a tuple): FastAPI's way for the whole answer
        text = json.dumps(_finite(jsonable_encoder(content)), ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return text.encode("utf-8")


def _takes_response(endpoint) -> bool:
    try:
        params = inspect.signature(endpoint).parameters.values()
    except (TypeError, ValueError):
        return True
    for p in params:
        ann = p.annotation
        if isinstance(ann, type) and issubclass(ann, Response):  # sets headers or status on it: leave to FastAPI
            return True
    return False


def wrap(endpoint, status_code: int | None):
    @functools.wraps(endpoint)
    def run(*args, **kwargs):
        got = speed.run_endpoint(endpoint, args, kwargs)  # under a profiler when the Speed page looks inside
        if isinstance(got, Response):
            return got
        return Response(content=speed.timed_encode(encode, got), media_type="application/json", status_code=status_code or 200)

    return run


class JSONRoute(APIRoute):
    def __init__(self, path: str, endpoint, **kwargs) -> None:
        plain = (callable(endpoint) and not inspect.iscoroutinefunction(endpoint)
                 and not inspect.isgeneratorfunction(endpoint) and not inspect.isasyncgenfunction(endpoint))
        own_class = "response_class" in kwargs and not isinstance(kwargs["response_class"], DefaultPlaceholder)
        own_model = kwargs.get("response_model") is not None and not isinstance(kwargs.get("response_model"), DefaultPlaceholder)
        status = kwargs.get("status_code")
        if plain and not own_class and not own_model and (status is None or 200 <= status < 300 and status != 204) \
                and not _takes_response(endpoint):
            endpoint = wrap(endpoint, status)
        super().__init__(path, endpoint, **kwargs)
