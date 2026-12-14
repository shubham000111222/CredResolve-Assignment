"""Every page of the operations console must render against a real database.

Streamlit is not covered by the API tests at all, and a page that raises is invisible to
`make test` — a reviewer clicking through the console would be the first to find it. This
runs the app's actual script through Streamlit's own test harness, page by page.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[2] / "dashboard" / "main.py")


@pytest.fixture(scope="module")
def app() -> AppTest:
    return AppTest.from_file(APP, default_timeout=120).run()


def test_the_console_starts_without_error(app: AppTest) -> None:
    assert list(app.exception) == []


def test_the_navigation_offers_all_ten_pages(app: AppTest) -> None:
    assert len(app.sidebar.radio[0].options) == 10


def test_every_page_renders(app: AppTest) -> None:
    failures = []
    for page in app.sidebar.radio[0].options:
        app.sidebar.radio[0].set_value(page).run()
        if list(app.exception):
            failures.append((page, [e.value for e in app.exception]))
        elif not app.markdown:
            failures.append((page, "rendered nothing"))

    assert failures == [], "pages that raised:" f" {failures}"
