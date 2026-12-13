"""The World Bank Indicators API fallback: an unanswered request is asked again, and a series
that never answers fails the whole download instead of being left out."""

import zipfile

import httpx
import pytest

from worldmodel_data.connectors import base
from worldmodel_data.connectors import world_bank_wdi as wdi


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(base.time, "sleep", lambda s: None)
    monkeypatch.setattr(wdi.time, "sleep", lambda s: None)


def _handler(silent_times: dict[str, int]):
    seen: dict[str, int] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        seen[path] = seen.get(path, 0) + 1
        if seen[path] <= silent_times.get(path, 0):
            raise httpx.ReadTimeout("The read operation timed out", request=request)
        if path.endswith("/country"):
            return httpx.Response(200, json=[{"pages": 1}, [{"id": "NZL", "name": "New Zealand", "iso2Code": "NZ",
                                                             "region": {"value": "East Asia & Pacific"},
                                                             "incomeLevel": {"value": "High income"}}]])
        code = path.rsplit("/", 1)[-1]
        rows = [{"countryiso3code": "NZL", "date": str(y), "value": 1.0, "indicator": {"value": code}}
                for y in range(1960, 2026)]
        return httpx.Response(200, json=[{"pages": 1}, rows])
    return handle, seen


def test_a_silent_request_is_asked_again(tmp_path):
    handle, seen = _handler({"/v2/country/all/indicator/SP.POP.TOTL": 3})  # silent through the shared retry and one wait
    c = wdi.WorldBankWDI(client=httpx.Client(transport=httpx.MockTransport(handle)))
    c.from_api(tmp_path / "api.zip", ["SP.POP.TOTL"])
    assert seen["/v2/country/all/indicator/SP.POP.TOTL"] == 4
    assert "WDICSV.csv" in zipfile.ZipFile(tmp_path / "api.zip").namelist()


def test_a_series_that_never_answers_fails_the_download(tmp_path):
    handle, _ = _handler({"/v2/country/all/indicator/SP.POP.TOTL": 99})
    c = wdi.WorldBankWDI(client=httpx.Client(transport=httpx.MockTransport(handle)))
    with pytest.raises(wdi.WDINoAnswer, match="kept"):
        c.from_api(tmp_path / "api.zip", ["NY.GDP.MKTP.CD", "SP.POP.TOTL"])
    assert not (tmp_path / "api.zip").exists()
