"""Optional Selenium browser smoke test for a Selenium-capable CI agent.

Run with: pytest -q tests/test_ui_selenium.py
Set DEALIT_RUN_SELENIUM=1 to enable the live browser test.
"""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("DEALIT_RUN_SELENIUM") != "1", reason="Set DEALIT_RUN_SELENIUM=1 to enable browser E2E smoke test")
selenium = pytest.importorskip("selenium")


def test_home_and_sample_data_flow():
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait

    root = Path(__file__).resolve().parents[1]
    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    driver = webdriver.Chrome(options=options)
    try:
        driver.get("http://127.0.0.1:8787")
        WebDriverWait(driver, 12).until(lambda d: "Deal-It" in d.title)
        assert driver.find_element(By.ID, "query-input")
        driver.find_element(By.ID, "demo-button").click()
        WebDriverWait(driver, 8).until(lambda d: "Sample comparison" in d.page_source)
        assert "illustrative" in driver.page_source.lower()
    finally:
        driver.quit()
