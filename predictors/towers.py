"""Send run events to Agent Towers synchronously, in order, reporting what was accepted."""
import json
import os
import time
import urllib.error
import urllib.request


class TowersSender:
    def __init__(self, urls=None, key=None, pace=0.0, timeout=60):
        raw = os.environ.get("TOWERS_URL", "") if urls is None else ",".join(urls)
        self.urls = [u.strip() for u in raw.split(",") if u.strip()]
        self.key = (os.environ.get("TOWERS_KEY", "") if key is None else key).strip()
        self.pace, self.timeout = pace, timeout  # a sleeping free server can take ~1 min to wake
        self.sent = self.accepted = 0
        self.errors = []

    def __call__(self, event):
        self.sent += 1
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        for url in self.urls:
            req = urllib.request.Request(url, data=json.dumps(event).encode(), headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as res:
                    self.accepted += json.loads(res.read() or b"{}").get("accepted", 0)
            except urllib.error.HTTPError as e:
                self.errors.append(f"{url}: HTTP {e.code}{' (check TOWERS_KEY)' if e.code == 401 else ''}")
            except Exception as e:  # noqa: BLE001 - report and keep the run going
                self.errors.append(f"{url}: {e}")
        if self.pace:
            time.sleep(self.pace)
