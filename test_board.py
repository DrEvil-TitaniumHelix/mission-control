import json, os, shutil, socket, subprocess, sys, tempfile, threading, time, traceback, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.pop("FLIGHTDECK_QUIET", None)
os.environ["FLIGHTDECK_ORCA"] = os.path.join(HERE, "no-orca-during-tests.exe")
os.environ["FLIGHTDECK_DATA"] = tempfile.mkdtemp(prefix="flightdeck-test-")
HEALTH = os.environ["FLIGHTDECK_HEALTH"] = os.path.join(os.environ["FLIGHTDECK_DATA"], "server", "health.json")
with socket.socket() as free:
    free.bind(("127.0.0.1", 0))
    os.environ["FLIGHTDECK_PORT"] = str(free.getsockname()[1])
import orca, server, store, voice

BASE = f"http://127.0.0.1:{store.PORT}"
OURS = {"X-Flight-Deck": "1", "Content-Type": "application/json"}
sent, awake_now = [], []
AFTER = {"strangers_are_refused": "many_writers", "changed_until_taken": "every_kind", "plain_words": "finish_and_archive"}


def terminal(handle, pane="t:l", place="test::studio", agent="claude"):
    tab, leaf = pane.split(":")
    return {"handle": handle, "tabId": tab, "leafId": leaf, "worktreeId": place, "connected": True, "agentIdentity": agent, "lastOutputAt": 1}


def fake_mail(to, subject, body):
    if to not in {t["handle"] for t in awake_now}:
        return False, "terminal_not_found"
    sent.append((to, subject, body))
    return True, ""


orca.terminals, orca.mail = lambda: list(awake_now), fake_mail
orca.sync = lambda wanted: {"ok": True, "tabs": {}, "failed": {}}
orca.HOME = "test::main"


def post(path, data, headers=OURS):
    q = urllib.request.Request(BASE + path, json.dumps(data).encode(), headers)
    try:
        with urllib.request.urlopen(q, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def get(path, headers=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, headers=headers or {}), timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def tool(*a):
    r = subprocess.run([sys.executable, "-B", os.path.join(HERE, "board.py"), *a], capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "ORCA_TERMINAL_HANDLE": "asker", "ORCA_PANE_KEY": "t:l", "ORCA_WORKTREE_ID": "test::studio"})
    return r.returncode, (r.stdout + r.stderr).strip()


def ask(pid, *a):
    code, out = tool("ask", pid, *a)
    assert code == 0, out
    return out.split("/")[1]


def phase_of(pid, aid):
    return store.phase(store.get_ask(store.load(pid), aid))


def test_many_writers():
    tool("add", "busy", "--tab", "Busy", "--name", "Busy project", "--headline", "Many sessions write here.")
    aid = ask("busy", "text", "What is the name?", "--why", "Needed.")

    def write(n):
        if n % 5 == 0:
            return post("/api/answer", {"project": "busy", "ask": aid, "value": f"answer {n}"})[0] == 200
        return tool("finding", "busy", f"Line number {n}.")[0] == 0
    with ThreadPoolExecutor(12) as pool:
        assert all(pool.map(write, range(60)))
    p = store.load("busy")
    assert sorted(p["findings"]) == sorted(f"Line number {n}." for n in range(60) if n % 5), len(p["findings"])
    assert p["asks"][0]["answer"]["nr"] == 12
    assert not [n for n in os.listdir(store.DATA) if n.endswith(".tmp")]


def test_strangers_are_refused():
    ok = {"project": "busy", "text": "x"}
    assert post("/api/note", ok, {"Content-Type": "application/json"})[0] == 403
    assert post("/api/note", ok, {**OURS, "Origin": "https://evil.example"})[0] == 403
    assert post("/api/note", ok, {**OURS, "Host": f"evil.example:{store.PORT}"})[0] == 403
    assert post("/api/note", ok, {**OURS, "Origin": BASE})[0] == 200
    assert get("/api/state", {"Host": "evil.example"})[0] == 403
    assert get("/../store.py")[0] == 404 and get("/data/busy.json")[0] == 404
    assert "default-src 'none'" in urllib.request.urlopen(BASE + "/").headers["Content-Security-Policy"]


def test_name():
    page = get("/")[1].decode()
    assert f"<title>{store.NAME}</title>" in page and "__NAME__" not in page and "Flight Deck<" not in page
    assert tool()[1].startswith(store.NAME + ":")


def test_area():
    def refused(*args):
        code, refusal = tool(*args, "--area", "unknown")
        assert code == 1 and all(word in refusal for word in store.AREAS), refusal

    def studio(state):
        return next(p for p in state["projects"] if p["id"] == "studio")

    help_text = tool()[1]
    assert "--area" in help_text and all(word in help_text for word in store.AREAS)
    add = ("add", "studio", "--tab", "Studio", "--name", "Studio", "--headline", "Editing the first cut.")
    refused(*add)
    assert not store.find("studio")
    assert tool(*add, "--area", "videos")[0] == 0
    refused("set", "studio")
    assert store.load("studio")["area"] == "videos"
    assert "area: videos" in tool("list")[1]
    assert tool("set", "studio", "--area", "home")[0] == 0
    assert tool("set", "studio", "--name", "Home studio")[0] == 0
    assert "area: home" in tool("show", "studio")[1]
    state = json.loads(get("/api/state")[1])
    assert studio(state)["area"] == "home" and state["areas"] == store.AREAS
    assert tool("set", "studio", "--area", "none")[0] == 0
    assert "area" not in store.load("studio")
    assert studio(json.loads(get("/api/state")[1]))["area"] is None


def test_topics(deck):
    def run_tool(*args):
        code, text = tool(*args)
        assert code == 0, text
        return text

    def project():
        return next(p for p in json.loads(get("/api/state")[1])["projects"] if p["id"] == "ledger")

    for pid in ("ledger", "statements"):
        run_tool("add", pid, "--tab", pid, "--name", pid, "--headline", "Getting ready.")
    assert "topics" not in store.load("ledger") and project()["topics"] == []
    deck.looks.tick("ledger", deck.parts["ledger"], 100)
    deck.looks.tick("ledger", deck.parts["ledger"], 105)
    deck.looks.leave(200)
    run_tool("topic", "ledger", "bank", "--tab", "Bank", "--headline", "Checking last month.")
    run_tool("topic", "ledger", "bank", "--tab", "Statements")
    scope = ("--topic", "bank")
    run_tool("finding", "ledger", "Last month is ready.", *scope)
    run_tool("next", "ledger", "Save the statement.", *scope)
    ref = run_tool("review", "ledger", "Check the dates.", "--why", "Are they right?", *scope)
    assert ref == "ledger/r1" and project()["sign"] == "review"
    aid = ask("ledger", "yesno", "Save it?", "--why", "Keep a copy.", *scope)
    p = project()
    assert aid == "r2" and p["sign"] == "input" and p["waiting"] == 2
    assert all(a["topic"] == "bank" and a["new"] for a in p["asks"])
    t = p["topics"][0]
    assert t["tab"] == "Statements" and t["headlineNew"] and t["findings"][0]["new"] and t["next"][0]["new"]
    assert not p["findings"] and not p["next"]
    settle = ("settle", "ledger", "bank", "We kept a copy.")
    assert tool(*settle)[0] == 1
    run_tool("withdraw", ref)
    assert post("/api/answer", {"project": "ledger", "ask": aid, "value": True})[0] == 200
    assert project()["waiting"] == 0 and project()["sign"] == "flight" and tool(*settle)[0] == 1
    awake_now[:] = [terminal("asker")]
    server.deliver(deck)
    assert "Statements" in sent[-1][2] and "ledger/r2" in sent[-1][2]
    assert "ANSWER: Yes" in run_tool("collect", "ledger/r2")
    run_tool("outcome", "ledger/r2", "Saved.")
    run_tool("finding", "statements", "April is missing.")
    source = ask("statements", "text", "Which month?", "--why", "One is missing.")
    moved = run_tool("move", "statements/" + source, "ledger", *scope, "--findings")
    assert moved == "ledger/r3" and phase_of("statements", source) == "withdrawn"
    assert project()["waiting"] == 1 and project()["topics"][0]["findings"][-1]["t"] == "April is missing."
    run_tool("heard", moved, "April")
    run_tool(*settle)
    p = project()
    assert p["topics"][0]["closing"] == settle[-1] and p["asks"][1]["outcome"]["text"] == "Saved."
    assert p["asks"][2]["phase"] == "taken" and p["waiting"] == 0
    assert tool("review", "ledger", "Try it", "--why", "Ready", *scope)[0] == 1
    assert tool("next", "ledger", "Try again.", "--topic", "unknown")[0] == 1


def test_working():
    def projects():
        return {p["id"]: p for p in json.loads(get("/api/state")[1])["projects"]}

    report = os.path.join(store.DATA, "team.txt")
    with open(report, "w") as f:
        f.write("STATUS: WORKING")
    for pid in ("manual", "reported", "idle"):
        store.start(store.blank(pid, pid, pid, "In progress.", {}))
    assert tool("team", "manual", "One", "--doing", "Making a list.", "--state", "working")[0] == 0
    assert tool("team", "reported", "Two", "--doing", "Checking it.", "--state", "done", "--report", report)[0] == 0
    ps = projects()
    assert ps["manual"]["working"] and ps["reported"]["teams"][0]["working"] and not ps["idle"]["working"]
    with store.edit("manual") as p:
        p["teams"][0]["working_until"] = time.time() + .5
    with open(report, "w") as f:
        f.write("STATUS: DONE")
    ps = projects()
    assert not ps["reported"]["working"] and ps["manual"]["working"]
    time.sleep(.6)
    assert not projects()["manual"]["working"]


def test_processor(deck):
    samples = iter([(100, 500, {"studio": 100, "album": 120}), (340, 1500, {"album": 330, "studio": 490}),
                    (600, 2500, {}), (900, 3500, {})])
    deck.processor = server.Processor(lambda: next(samples))

    def read():
        code, data = get("/api/load")
        assert code == 200
        return json.loads(data)

    assert read() is None
    deck.processor.at -= 3.1
    data = read()
    assert data == {"total": 76, "projects": {"studio": 39, "album": 21}, "unassigned": 16}
    assert list(data["projects"]) == ["studio", "album"] and read() == data
    deck.processor.at -= 8
    assert read() is None
    deck.processor.at -= 3.1
    assert read() == {"total": 70, "projects": {}, "unassigned": 70}


def health_report(colour):
    now = datetime.now().astimezone()
    earlier = (now - timedelta(days=2)).isoformat()
    reason = {"green": "", "amber": "The latest changes are still waiting to be copied.", "red": "The work drive is missing."}
    return {"version": 1, "written": now.isoformat(), "overall": colour, "reason": reason[colour],
            "restore_test": {"last": earlier, "passed": True, "note": "The files matched."},
            "destinations": [{"name": "Remote", "ok": True, "note": "All clear."},
                             {"name": "Work drive", "ok": colour != "red", "note": "Drive disconnected." if colour == "red" else ""}],
            "projects": [{"id": "album", "name": "Travel album", "state": colour,
                          "last_change": (now - timedelta(hours=4)).isoformat() if colour == "amber" else now.isoformat(),
                          "last_copy": earlier if colour == "amber" else now.isoformat(), "copies": ["Remote", "Cloud"],
                          "note": "New pictures are waiting." if colour == "amber" else ""},
                         {"id": "atlas", "name": "Star atlas", "state": "green", "last_change": earlier,
                          "last_copy": earlier, "copies": ["Remote", "Work drive"], "note": ""}]}


def test_health():
    def read():
        status, body = get("/api/health")
        assert status == 200
        return json.loads(body)
    assert read()["stale"]
    report = health_report("green")
    store.write(HEALTH, report)
    assert read() == report
    report["written"] = (datetime.now().astimezone() - timedelta(hours=3, minutes=1)).isoformat()
    store.write(HEALTH, report)
    assert read() == dict(report, stale=True)
    assert store.read(HEALTH) == report
    with open(HEALTH, "w", encoding="utf-8") as f:
        f.write('{"written":')
    assert read()["stale"]


def test_backup_dot(deck):
    from lane.page import Browser
    deck.processor.sample = lambda: (100, 500, {})
    voice.listening = lambda: False
    album = store.blank("album", "Travel album", "Travel album", "Sorting the pictures by year.", {})
    album["findings"] = [f"The pictures from {year} are together." for year in range(2000, 2025)]
    store.start(album)
    store.start(store.blank("atlas", "Star atlas", "Star atlas", "Putting the maps together.", {}))
    shots = os.environ.get("FLIGHTDECK_DOT_SHOTS")
    dot = "document.getElementById('backup-dot')"
    panel = "document.getElementById('backup-list')"
    position = "[scrollY, document.querySelector('#tell').getBoundingClientRect().top, document.activeElement === document.querySelector('#tell textarea')]"
    colours = {"green": ("rgb(97, 140, 116)", "rgb(117, 169, 140)"), "amber": ("rgb(184, 117, 9)", "rgb(229, 173, 80)"),
               "red": ("rgb(198, 56, 50)", "rgb(250, 112, 103)")}
    with Browser() as browser:
        for dark in (False, True):
            for state in ("green", "amber", "red", "stale"):
                report = health_report("green" if state == "stale" else state)
                if state == "stale":
                    report["written"] = (datetime.now().astimezone() - timedelta(hours=4)).isoformat()
                if state == "amber":
                    report["projects"][1]["note"] = "Maps <b> & stars"
                store.write(HEALTH, report)
                overview = state in ("green", "stale")
                p = browser.open(BASE + ("/" if overview else "/album"), 960 if overview else 480, 720, dark)
                p.wait(f"{dot}?.offsetWidth > 0")
                colour = "red" if state == "stale" else state
                assert p.js(f"getComputedStyle({dot}, '::before').backgroundColor") == colours[colour][dark]
                assert p.js(f"{panel}.hidden && document.activeElement === document.body")
                if shots and state == "green" and not dark:
                    p.shot(os.path.join(shots, "dot.png"))
                start = 0 if overview else 90
                p.js(f"document.querySelector('#tell textarea').focus({{preventScroll:true}}); scrollTo(0,{start})")
                before = p.js(position)
                assert before[0] == start and before[2], before
                p.click("#backup-dot")
                p.wait(f"!{panel}.hidden")
                assert p.js(position) == before
                words = p.js(f"{panel}.innerText")
                assert all(s in words for s in ("Travel album", "Star atlas", "Remote, Cloud", "Restore test passed", "The files matched."))
                assert report["reason"] in words and "All clear." not in words
                assert ("Drive disconnected." in words) == (state == "red")
                assert ("The backup watcher has not reported since " in words) == (state == "stale")
                if state == "amber":
                    assert "Maps <b> & stars" in words and "New pictures are waiting." in words
                if shots and state == "red" and dark:
                    p.shot(os.path.join(shots, "list.png"))
                p.key("Escape") if dark else p.click("#backup-dot")
                p.wait(f"{panel}.hidden")
                p.js("new Promise(r => setTimeout(r, 150))")
                assert p.js(position) == before


def test_microphone():
    talk = {"on": False, "works": True, "keys": 0}

    def press():
        talk["keys"] += 1
        talk["on"] = talk["works"] and not talk["on"]
        return True
    voice.listening, voice.press, voice.recent_click, voice.STARTS = lambda: talk["on"], press, lambda: True, 0.3
    turn = lambda on: post("/api/voice", {"on": on})
    assert post("/api/voice", {"on": True}, {**OURS, "Origin": "https://evil.example"})[0] == 403 and not talk["keys"]
    assert turn(True) == (200, {"on": True}) and json.loads(get("/api/voice")[1]) == {"on": True}
    assert turn(True) == (200, {"on": True}) and talk["keys"] == 1, "a second start must not press again: that would stop it"
    assert turn(False) == (200, {"on": False}) and talk["keys"] == 2
    assert turn(False) == (200, {"on": False}) and talk["keys"] == 2, "a stop when nothing listens must not press: that would start it"
    talk["works"] = False
    assert turn(True) == (200, {"on": False})
    talk.update(works=True, keys=0)
    voice.recent_click = lambda: False
    assert turn(True) == (409, {"error": "no click"}) and not talk["keys"]


def test_second_server_is_refused():
    try:
        server.Server(server.Deck())
    except OSError:
        return
    raise AssertionError("two servers on one port")


def test_every_kind():
    tool("add", "kinds", "--tab", "Kinds", "--name", "Kinds", "--headline", "One of each.")
    cases = (
        (("pick", "Which?", "--why", "w", "--option", "One | first", "--option", "Two", "--best", "1"), 1, "B. Two", (2, "x")),
        (("several", "Which ones?", "--why", "w", "--option", "One", "--option", "Two"), [1, 0], "A. One; B. Two", ([5],)),
        (("yesno", "Go?", "--why", "w", "--best", "yes"), False, "No", ("maybe",)),
        (("text", "Name?", "--why", "w"), "Films <b> & more", "Films <b> & more", ("  ",)),
        (("date", "When?", "--why", "w"), "2026-12-31", "Thursday, December 31, 2026", ("2026-02-30", "soon")),
        (("number", "How many?", "--why", "w", "--unit", "GB", "--min", "10"), "1,250", "1,250 GB", ("5", "many", "nan")),
    )
    for spec, value, words, wrong in cases:
        aid = ask("kinds", *spec)
        for bad in wrong:
            assert post("/api/answer", {"project": "kinds", "ask": aid, "value": bad})[0] == 409, (spec[0], bad)
        assert post("/api/answer", {"project": "kinds", "ask": aid, "value": value, "note": "n"})[0] == 200
        assert store.get_ask(store.load("kinds"), aid)["answer"]["text"] == words
    code, out = tool("review", "kinds", "Ready", "--why", "w")
    aid = out.split("/")[1]
    assert post("/api/answer", {"project": "kinds", "ask": aid, "value": "change"})[0] == 409
    assert post("/api/answer", {"project": "kinds", "ask": aid, "value": "good"})[0] == 200


def test_changed_until_taken():
    aid = ask("kinds", "yesno", "Changed?", "--why", "w")
    for value, words in ((True, "Yes"), (False, "No")):
        assert post("/api/answer", {"project": "kinds", "ask": aid, "value": value})[0] == 200
        assert store.get_ask(store.load("kinds"), aid)["answer"]["text"] == words
    other = ask("kinds", "yesno", "Left alone?", "--why", "w")
    post("/api/answer", {"project": "kinds", "ask": other, "value": True})
    code, out = tool("collect", f"kinds/{aid}")
    assert code == 0 and "ANSWER: No" in out and "Left alone" not in out
    assert phase_of("kinds", aid) == "taken" and phase_of("kinds", other) == "answered"
    assert post("/api/answer", {"project": "kinds", "ask": aid, "value": True}) == (409, {"error": "taken"})
    assert "No new answers" not in tool("collect")[1] and phase_of("kinds", other) == "taken"
    assert "No new answers" in tool("collect")[1]


def test_mail_finds_the_asker(deck):
    tool("add", "mail", "--tab", "Mail", "--name", "Mail", "--headline", "Who gets the answer.")
    aid = ask("mail", "yesno", "Reaches you?", "--why", "w")
    sent.clear()
    awake_now.clear()
    post("/api/answer", {"project": "mail", "ask": aid, "value": True})
    server.deliver(deck)
    m = store.get_ask(store.load("mail"), aid)["mail"]
    assert not sent and not m["ok"]
    assert server.told(store.get_ask(store.load("mail"), aid)) == "waiting"
    awake_now.append(terminal("replacement"))
    with store.edit("mail") as p:
        store.get_ask(p, aid)["mail"]["at"] = "2000-01-01T00:00:00+00:00"
    server.deliver(deck)
    assert [s[0] for s in sent] == ["replacement"] and f"mail/{aid}: Yes" in sent[0][1] and "collect mail/" + aid in sent[0][2]
    server.deliver(deck)
    assert len(sent) == 1
    post("/api/answer", {"project": "mail", "ask": aid, "value": False})
    server.deliver(deck)
    assert len(sent) == 2 and "(changed)" in sent[1][1]
    with store.edit("mail") as p:
        store.get_ask(p, aid)["mail"]["at"] = "2000-01-01T00:00:00+00:00"
    server.deliver(deck)
    assert len(sent) == 3
    tool("collect", f"mail/{aid}")
    server.deliver(deck)
    assert len(sent) == 3
    post("/api/note", {"project": "desk", "text": "For the front desk"})
    awake_now[:] = [terminal("main-session", "h:h", "test::main")]
    server.deliver(deck)
    assert sent[-1][0] == "main-session"


def test_marks(deck):
    looks, cur = server.Looks(), {"a", "b"}
    assert looks.marks("m", cur) == ({"a", "b"}, True, True, None)
    looks.tick("m", cur, 100)
    assert looks.marks("m", cur)[1]
    looks.tick("m", cur, 105)
    assert looks.marks("m", cur)[1:3] == (False, True)
    looks.leave(200)
    assert looks.marks("m", cur)[:3] == (set(), False, False)
    cur = cur | {"c"}
    assert looks.marks("m", cur)[:3] == ({"c"}, True, False)
    looks.tick("m", cur, 300)
    looks.tick("m", cur, 306)
    assert looks.marks("m", cur)[:2] == ({"c"}, False)
    cur = cur | {"d"}
    looks.tick("m", cur, 900)
    assert looks.marks("m", cur)[:2] == ({"d"}, False)
    looks.leave(2000)
    assert server.Looks().marks("m", cur)[:2] == (set(), False)


def test_signs():
    p = store.blank("s", "S", "S", "h", {})
    assert store.derive(p, []) == "flight" and store.derive(p, ["blocked"]) == "stuck" and store.wrapping_up(p, ["done"])
    p["state"] = "parked"
    assert store.derive(p, ["blocked"]) == "parked"
    store.new_ask(p, "review", "t", {})
    assert store.derive(p, []) == "review"
    a = store.new_ask(p, "pick", "t", {}, options=[{"text": "x"}])
    assert store.derive(p, []) == "input" and not store.wrapping_up(p, ["done"])
    store.put_answer(a, 0, "")
    assert store.derive(p, []) == "review"


def test_finish_and_archive(deck):
    tool("add", "gone", "--tab", "Gone", "--name", "Gone", "--headline", "Soon over.")
    aid = ask("gone", "text", "Last one?", "--why", "w")
    assert tool("finish", "gone", "--headline", "Over.")[0] == 1
    tool("withdraw", f"gone/{aid}")
    assert tool("finish", "gone", "--headline", "Over.")[0] == 0
    server.file_away(deck)
    assert "gone" in store.ids()
    with store.edit("gone") as p:
        p["done"] = "2000-01-01T00:00:00+00:00"
    server.file_away(deck)
    assert "gone" not in store.ids() and "gone" in store.ids("archive")
    assert b'"gone"' in get("/api/project/gone")[1]
    assert tool("restore", "gone")[0] == 0 and "gone" in store.ids()


def test_plain_words():
    for bad in ("see D:/sample/x", "open server.py", "run it with --force", "commit b1eb9a1 is in", "it is in /home/me/x.txt"):
        assert tool("finding", "gone", bad)[0] == 1, bad
    for good in ("Costs $5/month, 50/50 chance", "Read https://example.com/a/b.html", "Drive E: has room", "Version 1.2.3 is out", "Ask on 12/24/2026"):
        assert tool("finding", "gone", good)[0] == 0, good


def run(names):
    s = server.Server(server.Deck())
    threading.Thread(target=s.serve_forever, daemon=True).start()
    bad = 0
    for name in names:
        work, t = globals()["test_" + name], time.monotonic()
        try:
            work(s.deck) if work.__code__.co_argcount else work()
            print(f"ok    {name}  {time.monotonic() - t:.1f} s")
        except Exception as e:
            bad += 1
            print(f"FAIL  {name}: {type(e).__name__} {e}\n{traceback.format_exc()}")
    s.shutdown()
    return bad


def side_by_side():
    names = [k[5:] for k in globals() if k.startswith("test_")]
    rows = [[n] + [k for k, v in AFTER.items() if v == n] for n in names if n not in AFTER]
    start = time.monotonic()
    with ThreadPoolExecutor(6) as pool:
        done = list(pool.map(lambda row: subprocess.run([sys.executable, "-B", __file__, *row], capture_output=True, text=True, encoding="utf-8"), rows))
    for r in done:
        print((r.stdout + r.stderr).strip())
    count = sum(r.stdout.count("ok    ") for r in done)
    print(f"{count} of {len(names)} fine in {time.monotonic() - start:.0f} s")
    return count != len(names)


if __name__ == "__main__":
    os.makedirs(store.DATA, exist_ok=True)
    try:
        sys.exit(bool(run(sys.argv[1:]) if sys.argv[1:] else side_by_side()))
    finally:
        shutil.rmtree(store.DATA, ignore_errors=True)
