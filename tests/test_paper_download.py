"""How an arXiv PDF is got: arXiv's DOI in any case, and again after a transient failure."""

from unittest.mock import MagicMock

import httpx
import pytest

from astra._internal.papers import download

PDF = b"%PDF-1.4\n"


def _answer(code: int) -> httpx.Response:
    request = httpx.Request("GET", "https://arxiv.org/pdf/1105.3470.pdf")
    return httpx.Response(
        code, content=PDF, headers={"content-type": "application/pdf"}, request=request
    )


@pytest.fixture
def get(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    monkeypatch.setattr(download, "httpx", httpx)
    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setattr(download, "fetch_doi_metadata", lambda _: download.DOIMetadata())
    mock = MagicMock()
    monkeypatch.setattr(httpx, "get", mock)
    return mock


@pytest.mark.parametrize("doi", ["10.48550/arXiv.1105.3470", "10.48550/arxiv.1105.3470"])
def test_an_arxiv_doi_is_downloaded_whatever_its_case(get: MagicMock, doi: str) -> None:
    get.return_value = _answer(200)
    assert download.download_paper(doi).success
    assert get.call_args.args[0] == "https://arxiv.org/pdf/1105.3470.pdf"


@pytest.mark.parametrize(
    "first", [_answer(406), _answer(429), _answer(503), httpx.ConnectError("reset")]
)
def test_a_transient_failure_is_tried_again(get: MagicMock, first: object) -> None:
    get.side_effect = [first, _answer(200)]
    assert download.download_paper("10.48550/arXiv.1105.3470").success
    assert get.call_count == 2


def test_a_failure_that_lasts_is_reported_after_three_tries(get: MagicMock) -> None:
    get.side_effect = [_answer(503)] * 3
    got = download.download_paper("10.48550/arXiv.1105.3470")
    assert not got.success and "503" in (got.error or "")
    assert get.call_count == 3


def test_a_missing_paper_is_not_tried_again(get: MagicMock) -> None:
    get.return_value = _answer(404)
    assert not download.download_paper("10.48550/arXiv.1105.3470").success
    assert get.call_count == 1
