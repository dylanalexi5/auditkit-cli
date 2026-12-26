"""Configuración compartida de pytest.

Los tests marcados `slow` cargan el modelo de embeddings real y necesitan el
extra `rag` (sentence-transformers, que arrastra torch). Sin ese extra se
saltan con un motivo claro en vez de fallar, así `pip install -e ".[dev]"`
seguido de `pytest` queda en verde en un clon limpio.
"""

import importlib.util

import pytest


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if importlib.util.find_spec("sentence_transformers") is not None:
        return
    motivo = pytest.mark.skip(reason='necesita el extra rag: pip install -e ".[rag]"')
    for item in items:
        if "slow" in item.keywords:
            item.add_marker(motivo)
