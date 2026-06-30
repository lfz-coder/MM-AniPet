"""Shared pytest fixtures for AniPet agent tests."""

import pytest


@pytest.fixture(scope="session")
def anyio_backend():
    """Use asyncio as the async backend for all tests."""
    return "asyncio"
