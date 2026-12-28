import base64, json, os, shutil, socket, struct, subprocess, tempfile, time, urllib.request
from urllib.parse import urlsplit

CHROME = os.environ.get("FLIGHTDECK_CHROME") or os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe")


class Browser:
    def __enter__(self):
        self.home = tempfile.mkdtemp(prefix="flightdeck-page-")
        self.run = subprocess.Popen([CHROME, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.home}", "--no-first-run",
                                     "--disable-background-networking", "--mute-audio", "--hide-scrollbars", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        note, end = os.path.join(self.home, "DevToolsActivePort"), time.time() + 20
        while time.time() < end and not (os.path.exists(note) and os.path.getsize(note)):
            time.sleep(0.1)
        with open(note, encoding="utf-8") as f:
            self.port = f.readline().strip()
        return self

    def __exit__(self, *a):
        try:
            self.open("about:blank").call("Browser.close")
            self.run.wait(5)
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            self.run.terminate()
        end = time.time() + 5
        while os.path.exists(self.home) and time.time() < end:
            shutil.rmtree(self.home, ignore_errors=True)
            time.sleep(0.1)

    def open(self, url, width=960, height=1000, dark=False):
        q = urllib.request.Request(f"http://127.0.0.1:{self.port}/json/new", method="PUT")
        with urllib.request.urlopen(q, timeout=10) as r:
            page = Page(json.loads(r.read())["webSocketDebuggerUrl"])
        page.call("Page.enable")
        page.call("Emulation.setFocusEmulationEnabled", enabled=True)
        page.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)
        page.theme(dark)
        page.call("Page.navigate", url=url)
        page.wait("document.readyState === 'complete'")
        return page


class Page:
    def __init__(self, address):
        u, self.nr = urlsplit(address), 0
        self.line = socket.create_connection((u.hostname, u.port), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.line.sendall(f"GET {u.path} HTTP/1.1\r\nHost: {u.netloc}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode())
        self.rest = b""
        while b"\r\n\r\n" not in self.rest:
            self.rest += self.line.recv(4096)
        self.rest = self.rest.split(b"\r\n\r\n", 1)[1]

    def take(self, n):
        while len(self.rest) < n:
            more = self.line.recv(1 << 16)
            if not more:
                raise ConnectionError("the browser went away")
            self.rest += more
        out, self.rest = self.rest[:n], self.rest[n:]
        return out

    def hear(self):
        whole = b""
        while True:
            head = self.take(2)
            n = head[1] & 127
            n = struct.unpack(">H", self.take(2))[0] if n == 126 else struct.unpack(">Q", self.take(8))[0] if n == 127 else n
            whole += self.take(n)
            if head[0] & 128:
                return json.loads(whole) if head[0] & 15 in (0, 1) else {}

    def call(self, name, **params):
        self.nr += 1
        data, mask = json.dumps({"id": self.nr, "method": name, "params": params}).encode(), os.urandom(4)
        size = bytes([128 | len(data)]) if len(data) < 126 else b"\xfe" + struct.pack(">H", len(data)) if len(data) < 65536 else b"\xff" + struct.pack(">Q", len(data))
        self.line.sendall(b"\x81" + size + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))
        while True:
            m = self.hear()
            if m.get("id") == self.nr:
                if "error" in m:
                    raise RuntimeError(f"{name}: {m['error']['message']}")
                return m["result"]

    def js(self, text):
        r = self.call("Runtime.evaluate", expression=text, returnByValue=True, awaitPromise=True, userGesture=False)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description") or r["exceptionDetails"]["text"])
        return r["result"].get("value")

    def wait(self, text, seconds=10):
        end = time.time() + seconds
        while time.time() < end:
            if self.js(f"!!({text})"):
                return True
            time.sleep(0.05)
        raise TimeoutError(text)

    def theme(self, dark):
        self.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "dark" if dark else "light"}])

    def press(self, x, y, times=1):
        for n in range(1, times + 1):
            for kind in ("mousePressed", "mouseReleased"):
                self.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=n)

    def click(self, css, dx=0.5, dy=0.5, times=1):
        x, y = self.js(f"(() => {{ const n = document.querySelector({json.dumps(css)}); n.scrollIntoView({{block: 'nearest'}}); const r = n.getBoundingClientRect();"
                       f" return [r.left + r.width * {dx}, r.top + r.height * {dy}]; }})()")
        self.press(x, y, times)

    def write(self, text):
        self.call("Input.insertText", text=text)

    def key(self, name):
        code = {"Enter": 13, "Escape": 27, "Tab": 9}[name]
        for kind in ("keyDown", "keyUp"):
            self.call("Input.dispatchKeyEvent", type=kind, key=name, code=name, windowsVirtualKeyCode=code, text="\r" if name == "Enter" and kind == "keyDown" else "")

    def shot(self, path):
        with open(path, "wb") as f:
            f.write(base64.b64decode(self.call("Page.captureScreenshot", format="png")["data"]))
        return path
