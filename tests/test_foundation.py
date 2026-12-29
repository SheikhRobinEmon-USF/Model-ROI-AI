import pytest
from fastapi.testclient import TestClient

from modelroi.api.main import app
from modelroi.evaluation import paired_exact, percentile, wilson


def test_wilson_reference():
    assert wilson(18, 20) == pytest.approx([0.69896, 0.97213], abs=0.0001)


def test_exact_reference():
    assert paired_exact(6, 1) == 0.125
    assert paired_exact(0, 0) == 1


def test_percentile():
    assert percentile(list(range(1, 51)), 0.95) == 48


def test_health():
    assert TestClient(app).get("/health").json() == {"status": "ok"}
