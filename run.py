"""Start the app from any folder:  python D:/PROJECTS/bava/run.py [--open]"""
import os
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from urogpt.app import app

PORT = int(os.environ.get("PORT", 8000))
URL = f"http://127.0.0.1:{PORT}"


def open_when_ready():
    for _ in range(120):
        try:
            urllib.request.urlopen(URL, timeout=2)
            print("Ready:", URL)
            webbrowser.open(URL)
            return
        except OSError:
            time.sleep(0.5)


if __name__ == "__main__":
    if "--open" in sys.argv:
        threading.Thread(target=open_when_ready, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=PORT)
