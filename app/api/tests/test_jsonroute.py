"""Answers are made into JSON on the call's own worker thread (jsonroute.py), the same JSON FastAPI made."""

import json
import math
import threading
from datetime import date, datetime
from decimal import Decimal

from fastapi import FastAPI, Response
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient

from worldmodel_api import jsonroute
from worldmodel_api.core import api


def test_encode_matches_fastapi():
    value = {"d": date(2026, 12, 10), "t": datetime(2026, 12, 10, 1, 2, 3), "n": Decimal("2.5"), "s": (1, 2),
             "nested": [{"x": 1.5, "ü": "café"}], 3: "int key", "none": None}
    assert json.loads(jsonroute.encode(value)) == json.loads(json.dumps(jsonable_encoder(value)))
    assert "café".encode() in jsonroute.encode(value)  # UTF-8, as FastAPI sends it


def test_not_a_number_becomes_null():
    assert json.loads(jsonroute.encode({"v": [1.0, math.nan, math.inf]})) == {"v": [1.0, None, None]}


def test_keys_json_cannot_take_fall_back_to_fastapi():
    assert json.loads(jsonroute.encode({date(2026, 1, 1): 1})) == {"2026-01-01": 1}


def test_plain_calls_are_encoded_on_their_worker_thread():
    app = FastAPI()
    from fastapi import APIRouter

    r = APIRouter(route_class=jsonroute.JSONRoute)
    seen = {}

    @r.get("/big")
    def big() -> dict:
        seen["thread"] = threading.current_thread().name
        return {"rows": [{"i": i, "when": date(2020, 1, 1)} for i in range(3)]}

    @r.get("/raw")
    def raw():
        return Response("hi", media_type="text/plain")

    @r.post("/made", status_code=201)
    def made():
        return {"ok": True}

    @r.get("/headers")
    def headers(response: Response):
        response.headers["x-kept"] = "1"
        return {"ok": True}

    app.include_router(r)
    c = TestClient(app)
    got = c.get("/big")
    assert got.json() == {"rows": [{"i": i, "when": "2020-01-01"} for i in range(3)]}
    assert got.headers["content-type"] == "application/json"
    assert seen["thread"] != threading.main_thread().name
    assert c.get("/raw").text == "hi"
    assert c.post("/made").status_code == 201
    assert c.get("/headers").headers.get("x-kept") == "1"  # calls that set headers are left to FastAPI


def test_the_app_routes_use_it():
    assert all(type(route) is jsonroute.JSONRoute for route in api.routes)
