import base64, ctypes, hashlib, json, os, re, socket, sys, threading, time, traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import orca, store, voice

ROOM = os.path.join(store.DATA, "server")
HOSTS = (f"127.0.0.1:{store.PORT}", f"localhost:{store.PORT}")
TOOL = os.path.join(store.HERE, "board.py").replace("\\", "/")
SIGNS = {"input": ("#c62828", "?"), "review": ("#2f5fd0", "\u25c9"), "stuck": ("#f5bdd3", "!"), "flight": ("#1f7a4d", "\u27a4"),
         "parked": ("#7a7f87", "\u2016"), "done": ("#55606e", "\u2713")}
RETRY = (60, 120, 300, 900, 1800)
REMIND = (1800, 10800)
GLANCE = 4
AWAY = 45
STALE_NEWS = 300
CHECK_TABS = 300


def log(text):
    os.makedirs(ROOM, exist_ok=True)
    path = os.path.join(ROOM, "server.log")
    if os.path.exists(path) and os.path.getsize(path) > 500_000:
        os.replace(path, path + ".1")
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"{store.now()} {text}\n")


def one_line(s, n):
    s = " ".join(s.split())
    return s if len(s) <= n else s[:n - 1].rstrip() + "\u2026"


def processor_times():
    idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        raise ctypes.WinError()
    return idle.value, kernel.value + user.value, {}


def processor_load(before, after):
    idle, total, projects = after
    span = total - before[1]
    if span <= 0:
        return None
    busy = max(0, min(100, round(100 * (1 - (idle - before[0]) / span))))
    remaining, shares = busy, {}
    changes = {pid: ticks - before[2][pid] for pid, ticks in projects.items() if pid in before[2]}
    for pid in sorted(changes, key=changes.get, reverse=True):
        share = min(remaining, round(100 * changes[pid] / span))
        if share > 0:
            shares[pid] = share
            remaining -= share
    return {"total": busy, "projects": shares, "unassigned": remaining}


class Processor:
    def __init__(self, sample=processor_times):
        self.sample = sample
        self.lock = threading.Lock()
        self.at, self.previous, self.load = None, None, None

    def read(self):
        with self.lock:
            clock = time.monotonic()
            if self.at is not None and clock - self.at < 3:
                return self.load
            try:
                current = self.sample()
                recent = self.previous is not None and clock - self.at < 7
                self.load = processor_load(self.previous, current) if recent else None
                self.previous = current
            except OSError:
                self.previous, self.load = None, {"error": "Processor use is unavailable."}
            self.at = clock
            return self.load


class Looks:
    def __init__(self):
        self.path = os.path.join(ROOM, "seen.json")
        self.lock = threading.RLock()
        self.visits = {}
        self.version = 0
        try:
            self.seen = store.read(self.path)
        except (OSError, ValueError):
            self.seen = {}

    def save(self):
        self.version += 1
        store.write(self.path, self.seen)

    def unread(self, pid, cur):
        return cur - set((self.seen.get(pid) or {}).get("read") or [])

    def marks(self, pid, cur):
        with self.lock:
            v = self.visits.get(pid)
            new = self.unread(pid, cur)
            first = v["first"] if v else pid not in self.seen
            since = v["since"] if v else (self.seen.get(pid) or {}).get("at")
            return new | (v["fresh"] & cur if v else set()), bool(new), first, since

    def tick(self, pid, cur, clock):
        with self.lock:
            v = self.visits.get(pid)
            if not v:
                rec = self.seen.get(pid)
                v = self.visits[pid] = {"start": clock, "fresh": set(), "since": (rec or {}).get("at"), "first": rec is None, "news": clock, "told": ""}
                self.version += 1
            v["last"], v["end"] = clock, store.now()
            new = self.unread(pid, cur)
            if new - v["fresh"] and pid in self.seen:
                if v["first"] or v["fresh"] and clock - v["news"] > STALE_NEWS:
                    v.update(first=False, fresh=set(), since=v["told"] or self.seen[pid]["at"])
                v["news"], v["told"] = clock, v["end"]
                self.version += 1
            v["fresh"] |= new
            if clock - v["start"] >= GLANCE and (new or pid not in self.seen):
                self.seen[pid] = {"read": sorted(cur), "at": v["end"]}
                self.save()

    def leave(self, clock):
        with self.lock:
            for pid in [p for p, v in self.visits.items() if clock - v["last"] > AWAY]:
                v = self.visits.pop(pid)
                self.version += 1
                if pid in self.seen:
                    self.seen[pid]["at"] = v["end"]
                    self.save()


def told(a):
    if store.QUIET:
        return "local"
    m = a.get("mail") or {}
    if m.get("nr") != a["answer"]["nr"]:
        return "sending"
    return (m.get("held") or "told") if m["ok"] else "waiting"


def view_ask(a, new):
    out = {k: a[k] for k in ("id", "kind", "topic", "title", "why", "options", "holds", "by", "unit", "min", "max", "link", "asked", "outcome") if k in a}
    out.update(phase=store.phase(a), who=a["asker"].get("name") or "Claude", new=new)
    if a.get("answer"):
        out["answer"] = a["answer"]
        out["told"] = told(a)
    if a.get("taken"):
        out["taken"] = a["taken"]
    if a.get("withdrawn"):
        out["because"] = a["withdrawn"].get("because", "")
    return out


def view(p, looks):
    def lines(item, marks, key):
        return [{"t": x, "new": tag in fresh} for x, tag in zip(item[key], marks[key])]

    now = [store.team_now(t) for t in p["teams"]]
    states = [s for s, _, _ in now]
    tags = store.tagged(p, states)
    fresh, unread, first, since = looks.marks(p["id"], store.flat(tags))
    if first:
        fresh = set()
    out = {k: p.get(k) for k in ("id", "tab", "name", "area", "headline", "updated", "created", "done", "archived")}
    out.update(sign=store.derive(p, states), wrapping=store.wrapping_up(p, states), unread=unread, first=first, since=since,
               owner=(p.get("owner") or {}).get("name") or "Claude", waiting=len(store.opens(p)),
               headlineNew=tags["headline"] in fresh, signNew=tags["sign"] in fresh)
    out["teams"] = [{"name": t["name"], "model": t.get("model", ""), "doing": t.get("doing", ""), "state": s,
                     "seen": seen, "working": working, "new": tag in fresh}
                    for t, (s, seen, working), tag in zip(p["teams"], now, tags["teams"])]
    out["working"] = out["sign"] != "parked" and any(t["working"] for t in out["teams"])
    for key in ("findings", "next", "finished"):
        out[key] = lines(p, tags, key)
    out["topics"] = []
    for t, marks in zip(p.get("topics", []), tags["topics"]):
        out["topics"].append({"id": t["id"], "tab": t["tab"], "headline": t["headline"], "closing": t.get("closing"),
                              "headlineNew": marks["headline"] in fresh, "findings": lines(t, marks, "findings"),
                              "next": lines(t, marks, "next")})
    out["asks"] = [view_ask(a, tag in fresh) for a, tag in zip(p["asks"], tags["asks"])]
    return out, store.flat(tags)


class Deck:
    def __init__(self):
        self.lock = threading.RLock()
        self.looks = Looks()
        self.processor = Processor()
        self.tabs = {}
        self.sig = None
        self.version, self.body, self.live, self.parts = "", b"", [], {}
        self.reports = []
        self.working_until = float("inf")
        self.mailbag, self.syncing = threading.Event(), threading.Lock()
        with open(os.path.join(store.HERE, "deck.html"), encoding="utf-8") as f:
            self.page = f.read().replace("__NAME__", store.NAME)
        code = self.page + "".join(open(os.path.join(store.HERE, n), encoding="utf-8").read() for n in ("server.py", "store.py", "orca.py", "voice.py"))
        self.build = hashlib.sha1(code.encode()).hexdigest()[:10]
        self.csp = "; ".join(("default-src 'none'", "connect-src 'self'", "img-src 'self' data:", "base-uri 'none'", "form-action 'none'",
                              "frame-ancestors 'none'", "script-src " + self.allow("script"), "style-src " + self.allow("style")))

    def allow(self, tag):
        found = re.findall(rf"<{tag}>(.*?)</{tag}>", self.page, re.S)
        return " ".join(f"'sha256-{base64.b64encode(hashlib.sha256(x.encode()).digest()).decode()}'" for x in found)

    def signature(self):
        out = [self.looks.version]
        for d in (store.DATA, os.path.join(store.DATA, "archive")):
            try:
                out += sorted((e.path, e.stat().st_mtime_ns, e.stat().st_size) for e in os.scandir(d) if e.name.endswith(".json"))
            except OSError:
                continue
        for r in self.reports:
            try:
                s = os.stat(r)
                out.append((r, s.st_mtime_ns, s.st_size))
            except OSError:
                out.append((r, 0, 0))
        return out

    def projects(self, where=""):
        out = []
        for pid in store.ids(where):
            try:
                out.append(store.read(os.path.join(store.DATA, where, pid + ".json")))
            except FileNotFoundError:
                continue
            except ValueError as e:
                log(f"{pid}: file not readable: {e}")
        return out

    def state(self):
        with self.lock:
            sig = self.signature()
            if sig == self.sig and time.time() < self.working_until:
                return self.version, self.body
            live = self.projects()
            self.reports = [t["report"] for p in live for t in p["teams"] if t.get("report")]
            clock = time.time()
            self.working_until = min((t["working_until"] for p in live for t in p["teams"] if t.get("working_until", 0) > clock),
                                     default=float("inf"))
            sig = self.signature()
            shown, self.parts = [], {}
            for p in live:
                v, self.parts[p["id"]] = view(p, self.looks)
                first = min((store.urgency(a) for a in store.opens(p)), default=(9, "", ""))
                shown.append(((store.STATES[v["sign"]][0], first, p["created"], p["id"]), v))
            shown = [v for _, v in sorted(shown, key=lambda x: x[0])]
            filed = sorted(self.projects("archive"), key=lambda p: p.get("archived") or "", reverse=True)
            data = {"build": self.build, "quiet": store.QUIET, "projects": shown, "desk": view(store.desk(), self.looks)[0],
                    "archive": [{k: p.get(k) for k in ("id", "tab", "name", "area", "headline", "done", "archived")} for p in filed],
                    "areas": store.AREAS,
                    "states": {k: {"label": v[1], "means": v[2]} for k, v in store.STATES.items()}}
            body = json.dumps(data, ensure_ascii=False)
            self.live = [p["id"] for p in sorted(live, key=lambda p: (p["created"], p["id"]))]
            self.version = hashlib.sha1(body.encode()).hexdigest()[:16]
            self.body = (body[:-1] + f', "version": "{self.version}"}}').encode()
            self.sig = sig
            return self.version, self.body

    def looked(self, pid):
        self.state()
        if pid in self.parts:
            self.looks.tick(pid, self.parts[pid], time.monotonic())

    def sync(self):
        with self.syncing:
            self.state()
            r = orca.sync([""] + self.live)
            if r["ok"]:
                self.tabs = r["tabs"]
                if r["failed"]:
                    log(f"tabs: {r['failed']}")
            return r

    def check_tabs(self):
        ws = orca.workspace(orca.terminals())
        have = orca.tabs(ws) if ws else None
        if have is None:
            return False
        keys = [t["key"] for t in have]
        if not have or len(set(keys)) < len(keys) or set(keys) - {"", *self.live} or any(t["broken"] or t["asleep"] for t in have):
            return self.sync()["ok"]
        self.tabs = {t["key"]: t["page"] for t in have}
        return True

    def show(self, key):
        page = self.tabs.get(key)
        if not page or not orca.show(page):
            self.sync()
            page = self.tabs.get(key)
            if not page or not orca.show(page):
                log(f"click on {key or 'overview'}: Orca did not take it")
                return False
        threading.Thread(target=self.arrived, args=(key, page), daemon=True).start()
        return True

    def arrived(self, key, page):
        ws, end = orca.workspace(orca.terminals()), time.monotonic() + 6
        while time.monotonic() < end:
            p = orca.panels(ws)
            if p and p["front"].get(p["side"]) == page:
                return log(f"click on {key or 'overview'}: in front on the right")
            time.sleep(0.5)
        log(f"click on {key or 'overview'}: NOT in front on the right")


def target(p, a, terms):
    for who in (a["asker"], p.get("owner") or {}):
        h = orca.awake(who, terms)
        if h:
            return h
    if p["id"] == store.DESK or store.age(a["answer"]["at"]) > 600:
        return orca.awake({"workspace": orca.workspace(terms)}, terms)
    return None


def letter_for(p, a):
    ref, x = f"{p['id']}/{a['id']}", a["answer"]
    changed = " (changed)" if x["nr"] > 1 else ""
    if a["kind"] == "note":
        subject = f"BOARD ANSWER {ref}: owner note: {one_line(x['text'], 110).rstrip('.')}{changed}. TIER: none"
        lines = [f"The owner wrote this on {store.NAME}, project {p['name']}:", "", x["text"]]
    else:
        subject = f"BOARD ANSWER {ref}: {one_line(store.in_words(a), 110).rstrip('.')}{changed}. TIER: none"
        where = p["name"] + (f", topic {store.topic(p, a['topic'])['tab']}" if a.get("topic") else "")
        lines = [f"The owner answered on {store.NAME}, project {where}.", f"Question: {a['title']}", f"Answer{changed}: {store.in_words(a)}"]
        if x.get("note"):
            lines.append(f"Owner note: {x['note']}")
    lines += ["", f"Answered {x['at']}. Mission Control sent this automatically. No reply is needed.",
              f'The owner can change the answer until you collect it. Run python "{TOOL}" collect {ref}']
    return subject, "\n".join(lines)


def due(a, alive):
    m = a.get("mail")
    if not m or m["nr"] != a["answer"]["nr"]:
        return True
    if m["ok"]:
        return m["to"] not in alive or m["sent"] <= len(REMIND) and store.age(m["at"]) > REMIND[m["sent"] - 1]
    return store.age(m["at"]) > RETRY[min(m["tries"], len(RETRY)) - 1]


def deliver(deck):
    waiting = [(p, a) for p in deck.projects() + deck.projects("archive") + [store.desk()] for a in p["asks"] if store.phase(a) == "answered"]
    if not waiting:
        return
    terms = orca.terminals()
    alive = {t["handle"] for t in terms or [] if t.get("connected") and t.get("agentIdentity")}
    for p, a in waiting:
        if not due(a, alive):
            continue
        to = target(p, a, terms)
        ok, how = orca.mail(to, *letter_for(p, a)) if to else (False, "nobody awake")
        with store.edit(p["id"], touch=False) as q:
            b = store.get_ask(q, a["id"])
            if store.phase(b) != "answered" or b["answer"]["nr"] != a["answer"]["nr"]:
                continue
            last = b.get("mail") or {}
            last = last if last.get("nr") == b["answer"]["nr"] else {}
            b["mail"] = {"nr": b["answer"]["nr"], "ok": ok, "to": to, "at": store.now(), "held": how if ok else "",
                         "tries": 0 if ok else last.get("tries", 0) + 1, "sent": last.get("sent", 0) + ok}
        if not ok:
            log(f"mail {p['id']}/{a['id']} not delivered: {how}")


def courier(deck):
    while True:
        deck.mailbag.wait(60)
        deck.mailbag.clear()
        try:
            deliver(deck)
        except Exception:
            log(traceback.format_exc())


def file_away(deck):
    for p in deck.projects():
        if p.get("done") and store.age(p["done"]) > store.KEEP_DONE and not any(store.phase(a) in ("open", "answered") for a in p["asks"]):
            store.move(p["id"], True)


def keeper(deck):
    known, tried, again, pause, checked = None, None, 0, 30, 0
    while True:
        try:
            file_away(deck)
            deck.state()
            if store.QUIET:
                time.sleep(15)
                continue
            want, clock = set(deck.live), time.monotonic()
            if want != known and (want != tried or clock >= again):
                r, tried = deck.sync(), want
                known = want if r["ok"] and not r.get("failed") else None
                pause = 30 if known is not None or not r["ok"] else min(pause * 2, 600)
                again, checked = time.monotonic() + pause, time.monotonic()
            elif want == known and clock - checked > CHECK_TABS:
                known, checked = want if deck.check_tabs() else None, time.monotonic()
        except Exception:
            log(traceback.format_exc())
        time.sleep(15)


def watcher(deck):
    ws, asked = None, 0
    while True:
        time.sleep(2)
        try:
            if not store.QUIET and orca.orca_in_front():
                if not ws and time.monotonic() - asked > 60:
                    ws, asked = orca.workspace(orca.terminals()), time.monotonic()
                page = orca.visible_tab(ws)
                pid = next((k for k, v in deck.tabs.items() if v == page), None) if page else None
                if pid:
                    deck.looked(pid)
            deck.looks.leave(time.monotonic())
        except Exception:
            log(traceback.format_exc())


def health():
    path = os.environ.get("FLIGHTDECK_HEALTH")
    if not path:
        return {"disabled": True}
    try:
        data = store.read(path)
        written = datetime.fromisoformat(data["written"]).timestamp()
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return {"stale": True}
    if time.time() - written > 3 * 3600:
        data["stale"] = True
    return data


def icon(sign):
    colour, glyph = SIGNS.get(sign, SIGNS["flight"])
    ink = "#7a2148" if sign == "stuck" else "#fff"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="8" fill="{colour}"/>'
            f'<text x="16" y="23" text-anchor="middle" font-family="Segoe UI,Segoe UI Symbol,sans-serif" font-size="20" font-weight="700" '
            f'fill="{ink}">{glyph}</text></svg>').encode()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "FlightDeck"
    timeout = 60

    def log_message(self, *a):
        return

    def reply(self, code, body=b"", kind="application/json; charset=utf-8", **more):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        if code != 204:
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in more.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        if code != 204:
            self.wfile.write(body)

    def do_GET(self):
        deck = self.server.deck
        if self.headers.get("Host") not in HOSTS:
            return self.reply(403, {"error": "not this address"})
        path, _, query = self.path.partition("?")
        ask = dict(x.partition("=")[::2] for x in query.split("&"))
        if path == "/api/state":
            if ask.get("here"):
                deck.looked(ask["here"])
            version, body = deck.state()
            return self.reply(204) if ask.get("v") == version else self.reply(200, body)
        if path.startswith("/api/project/"):
            try:
                return self.reply(200, view(store.load(path.rsplit("/", 1)[-1]), deck.looks)[0])
            except store.Problem as e:
                return self.reply(404, {"error": str(e)})
        if path == "/api/ping":
            return self.reply(200, {"ok": True, "build": deck.build, "pid": os.getpid(), "data": store.DATA, "quiet": store.QUIET, "tabs": deck.tabs})
        if path == "/api/health":
            return self.reply(200, health())
        if path == "/api/load":
            return self.reply(200, deck.processor.read())
        if path == "/api/voice":
            return self.reply(200, {"on": False if store.QUIET else voice.listening()})
        if path.startswith("/icon/"):
            return self.reply(200, icon(path[6:].split(".")[0]), "image/svg+xml")
        if re.fullmatch(r"/[a-z0-9-]*", path):
            first = deck.state()[1].decode().replace("<", "\\u003c")
            return self.reply(200, deck.page.replace("__FIRST__", first).encode(), "text/html; charset=utf-8", Content_Security_Policy=deck.csp)
        return self.reply(404, {"error": "nothing here"})

    def do_POST(self):
        deck, origin = self.server.deck, self.headers.get("Origin")
        size = int(self.headers.get("Content-Length") or 0)
        ours = (self.headers.get("Host") in HOSTS and self.headers.get("X-Flight-Deck") == "1"
                and (origin is None or origin in ["http://" + h for h in HOSTS]))
        if not ours or not 0 <= size <= 100_000:
            self.close_connection = True
            return self.reply(403, {"error": "refused"})
        try:
            data = json.loads(self.rfile.read(size) or b"{}")
            if store.QUIET and self.path in ("/api/tabs", "/api/voice", "/api/show"):
                return self.reply(200, {"ok": False, "on": False, "why": "Disabled in the demo."})
            work = {"/api/answer": self.answer, "/api/note": self.note, "/api/unsend": self.unsend, "/api/show": self.show,
                    "/api/tabs": self.tabs, "/api/quit": self.quit, "/api/voice": self.voice}.get(self.path)
            return work(deck, data) if work else self.reply(404, {"error": "nothing here"})
        except store.Problem as e:
            return self.reply(409, {"error": str(e)})
        except (ValueError, KeyError, TypeError) as e:
            return self.reply(400, {"error": f"not understood: {e}"})

    def recorded(self, deck):
        deck.mailbag.set()
        self.reply(200, deck.state()[1])

    def answer(self, deck, d):
        with store.edit(d["project"], touch=False) as p:
            store.put_answer(store.get_ask(p, d["ask"]), d.get("value"), d.get("note"))
        self.recorded(deck)

    def note(self, deck, d):
        if d["project"] == store.DESK:
            store.desk()
        with store.edit(d["project"], touch=False) as p:
            boss = p.get("owner") or {}
            if not boss.get("workspace") and not boss.get("handle"):
                boss = {"name": "Main session", "workspace": "" if store.QUIET else orca.HOME}
            a = store.new_ask(p, "note", "", boss)
            store.put_answer(a, d.get("text"), None)
        self.recorded(deck)

    def unsend(self, deck, d):
        with store.edit(d["project"], touch=False) as p:
            a = store.get_ask(p, d["ask"])
            if a["kind"] != "note" or store.phase(a) != "answered":
                raise store.Problem(store.phase(a))
            a["withdrawn"] = {"at": store.now(), "because": "You took it back"}
        self.reply(200, deck.state()[1])

    def show(self, deck, d):
        self.reply(200, {"ok": deck.show(d["key"])})

    def voice(self, deck, d):
        on = bool(d["on"])
        if on and not voice.recent_click():
            log(f"microphone: refused, no recent click: {orca.in_front()} in front, last touched {orca.idle():.0f} s ago")
            raise store.Problem("no click")
        now, how = voice.turn(on)
        log(f"microphone {'on' if on else 'off'}: {how}")
        self.reply(200, {"on": now})

    def tabs(self, deck, d):
        self.reply(200, deck.sync())

    def quit(self, deck, d):
        self.reply(200, {"ok": True})
        threading.Thread(target=self.server.shutdown, daemon=True).start()


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, deck):
        self.deck = deck
        super().__init__(("127.0.0.1", store.PORT), Handler)

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        self.socket.bind(self.server_address)
        self.server_name, self.server_port = self.server_address

    def handle_error(self, request, address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            log(traceback.format_exc())


def main():
    os.makedirs(store.DATA, exist_ok=True)
    try:
        s = Server(Deck())
    except OSError as e:
        log(f"not started, the port is taken: {e}")
        return 1
    for work in ((keeper, watcher) if store.QUIET else (courier, keeper, watcher)):
        threading.Thread(target=work, args=(s.deck,), daemon=True).start()
    log(f"started on {store.PORT}, build {s.deck.build}")
    s.serve_forever(poll_interval=0.3)
    s.server_close()
    log("stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
