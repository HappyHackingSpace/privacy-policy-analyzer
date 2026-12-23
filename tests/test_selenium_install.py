"""Two documents can fall back to Selenium at once; the driver install must not race."""

import threading
import time

from clause import fetching


def test_driver_install_runs_one_at_a_time(monkeypatch):
    active, peak = [0], [0]

    def install():
        active[0] += 1
        peak[0] = max(peak[0], active[0])
        time.sleep(0.2)
        active[0] -= 1

    def no_browser(*a, **k):
        raise RuntimeError("browser launch blocked")

    monkeypatch.setattr("chromedriver_autoinstaller.install", install)
    monkeypatch.setattr("selenium.webdriver.Chrome", no_browser)
    fetching.set_public_only(False)

    def fetch():
        try:
            fetching.fetch_content_with_selenium("https://example.com")
        except RuntimeError:
            pass

    threads = [threading.Thread(target=fetch) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] == 1
