import ctypes, json, os, sqlite3, subprocess, time
from ctypes import wintypes
from urllib.parse import quote, urlsplit
from store import HERE, PORT, QUIET

EXE = os.environ.get("FLIGHTDECK_ORCA") or os.path.expandvars(r"%LOCALAPPDATA%\Programs\orca\resources\bin\orca.exe")
PROFILE = os.environ.get("FLIGHTDECK_PROFILE") or os.path.expandvars(r"%APPDATA%\orca\profiles\local-default")
HOME = (os.environ.get("FLIGHTDECK_WORKSPACE") or os.environ.get("ORCA_WORKTREE_ID")
        or os.environ.get("ORCA_WORKSPACE_ID") or "")
SENDER = os.environ.get("FLIGHTDECK_FROM")
BASE = f"http://127.0.0.1:{PORT}/"
SPEAKS = ("terminal", "chat")
AWAY = 180


def run(*a, handle=None, text=None, timeout=30):
    if QUIET:
        return {"ok": False, "error": {"code": "disabled"}}
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("ORCA")}
    if handle:
        env["ORCA_TERMINAL_HANDLE"] = handle
    try:
        r = subprocess.run([EXE, *a, "--json"], capture_output=True, input=(text or "").encode(), env=env, cwd=HERE,
                           timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW)
        return json.loads(r.stdout.decode("utf-8", "replace"))
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return {"ok": False, "error": {"code": "unreachable", "message": str(e)[:300]}}


def same(a, b):
    return a.replace("\\", "/").rstrip("/").lower() == b.replace("\\", "/").rstrip("/").lower()


def me():
    if QUIET:
        return {"name": "Demo", "handle": "", "pane": "", "workspace": ""}
    ws = os.environ.get("ORCA_WORKTREE_ID") or os.environ.get("ORCA_WORKSPACE_ID") or ""
    place = ws.split("::")[1] if "::" in ws else os.getcwd()
    return {"handle": os.environ.get("ORCA_TERMINAL_HANDLE", ""), "pane": os.environ.get("ORCA_PANE_KEY", ""),
            "workspace": ws, "name": called(place, "::workspace:" in ws)}


def called(place, inner=False):
    low = place.replace("\\", "/").rstrip("/").lower()
    lane = "/orca/workspaces/" in low
    last = low.rsplit("/", 1)[-1].replace("-", " ").replace("_", " ")
    return f"The {last} team" if lane or inner else last.capitalize() or "Claude"


def terminals():
    d = run("terminal", "list")
    return d["result"]["terminals"] if d.get("ok") else None


def awake(who, terms):
    alive = [t for t in terms or [] if t.get("connected") and t.get("agentIdentity")]
    for t in alive:
        if who.get("handle") and t["handle"] == who["handle"]:
            return t["handle"]
    for t in alive:
        if who.get("pane") and f"{t.get('tabId')}:{t.get('leafId')}" == who["pane"]:
            return t["handle"]
    here = [t for t in alive if who.get("workspace") and same(t.get("worktreeId") or "", who["workspace"])]
    return max(here, key=lambda t: t.get("lastOutputAt") or 0)["handle"] if here else None


def matches(ws, target):
    return bool(ws and target) and (same(ws, target) or ws.count("::") == 1 and same(ws.split("::")[1], target))


def workspace(terms):
    if "::" in HOME:
        return HOME
    return next((t["worktreeId"] for t in terms or [] if matches(t.get("worktreeId"), HOME)), None)


def mail(handle, subject, body):
    d = run("orchestration", "send", "--from", SENDER or handle, "--to", handle, "--subject", subject, "--body-file", "-", text=body)
    if d.get("ok"):
        return True, "typed" if any("typed text" in w for w in d["result"].get("warnings") or []) else ""
    return False, (d.get("error") or {}).get("code") or "failed"


def session(ws):
    keys = {json.dumps([k, ws], separators=(",", ":"), ensure_ascii=False): k for k in ("tabGroups", "tabGroupLayouts", "unifiedTabs")}
    keys['["activeWorktreeId"]'] = "shown"
    try:
        c = sqlite3.connect(f"file:{quote(PROFILE.replace(os.sep, '/'), safe='/:')}/profile-state.db?mode=ro", uri=True, timeout=2)
        try:
            rows = c.execute("select part_key, payload from profile_state_document_parts where domain = 'workspaceSession' "
                             f"and part_key in ({','.join('?' * len(keys))})", list(keys)).fetchall()
        finally:
            c.close()
        return {keys[k]: json.loads(v) for k, v in rows}
    except (sqlite3.Error, ValueError):
        return {}


def leaves(n):
    return [n["groupId"]] if n.get("type") == "leaf" else leaves(n["first"]) + leaves(n["second"])


def panels(ws):
    s = session(ws)
    if not s.get("tabGroups") or "unifiedTabs" not in s:
        return None
    speaking = {t["groupId"] for t in s["unifiedTabs"] if t.get("contentType") in SPEAKS}
    order = leaves(s["tabGroupLayouts"]) if s.get("tabGroupLayouts") else [g["id"] for g in s["tabGroups"]]
    side = [g for g in order if g not in speaking]
    return {"of": {t["id"]: t["groupId"] for t in s["unifiedTabs"]}, "speaking": speaking, "side": side[-1] if side else None,
            "front": {g["id"]: g.get("activeTabId") for g in s["tabGroups"]}, "shown": s.get("shown")}


def landed(ws, page, wait=8):
    end = time.monotonic() + wait
    while time.monotonic() < end:
        p = panels(ws)
        group = p and p["of"].get(page)
        if group:
            return "left" if group in p["speaking"] else "right"
        time.sleep(0.4)
    return "unknown"


def key_of(url):
    try:
        u = urlsplit(url or "")
        ours = u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost") and u.port == PORT
    except ValueError:
        return None
    return u.path.strip("/") if ours else None


def tabs(ws):
    d = run("browser", "tab", "list", "--worktree", "id:" + ws)
    if not d.get("ok"):
        return None
    out = []
    for t in d["result"].get("tabs") or []:
        k = key_of(t.get("url"))
        if k is not None:
            out.append({"key": k, "page": t["browserPageId"], "tab": t.get("unifiedTabId") or t["browserPageId"],
                        "broken": bool(t.get("loadError")), "asleep": t.get("loaded") is False})
    return out


def busy(page):
    d = run("browser", "eval", "--page", page, "--expression", "String(!!(window.deck && window.deck.busy()))")
    return d.get("ok") and str((d.get("result") or {}).get("result")).strip('"') == "true"


def close(page):
    return run("browser", "tab", "close", "--page", page).get("ok")


def open_tab(ws, key, terms):
    mine = [t for t in terms or [] if same(t.get("worktreeId") or "", ws) and t.get("connected")]
    beside = next((t["handle"] for t in sorted(mine, key=lambda t: not t.get("agentIdentity"))), None)
    if not beside:
        return None, "no terminal to open beside"
    d = run("browser", "tab", "create", "--url", BASE + key, "--worktree", "id:" + ws, "--split", "right", handle=beside)
    page = (d.get("result") or {}).get("browserPageId")
    if not page:
        return None, (d.get("error") or {}).get("code") or "not opened"
    where = landed(ws, page)
    if where == "left":
        close(page)
        return None, "it opened beside the terminal and was closed again"
    return page, where


def sync(wanted):
    terms = terminals()
    ws = workspace(terms)
    have = tabs(ws) if ws else None
    if have is None:
        return {"ok": False, "why": "Orca is not running or the workspace is not open", "tabs": {}}
    p = panels(ws)
    did = {"ok": True, "opened": [], "closed": [], "kept": [], "reloaded": [], "failed": {}, "tabs": {}}
    for t in have:
        t["left"] = bool(p and p["of"].get(t["tab"]) in p["speaking"])
        t["front"] = bool(p and t["tab"] == p["front"].get(p["side"]))
    for key in dict.fromkeys(t["key"] for t in have):
        group = sorted((t for t in have if t["key"] == key), key=lambda t: (t["left"], t["broken"], not t["front"]))
        spare = group if key not in wanted else group[1:] + [t for t in group[:1] if t["left"]]
        for t in spare:
            if not t["asleep"] and not t["broken"] and busy(t["page"]):
                did["kept"].append(key)
                did["tabs"].setdefault(key, t["page"])
            elif close(t["page"]):
                did["closed"].append(key)
        if key in wanted and group[0] not in spare:
            t = group[0]
            did["tabs"][key] = t["page"]
            if t["broken"] or t["asleep"]:
                run("browser", "goto", "--page", t["page"], "--url", BASE + key)
                did["reloaded"].append(key)
    for key in wanted:
        if key not in did["tabs"]:
            page, how = open_tab(ws, key, terms)
            if page:
                did["tabs"][key] = page
                did["opened"].append(key)
            if how != "right":
                did["failed"][key] = how
    return did


def show(page):
    return run("browser", "tab", "switch", "--page", page, "--focus").get("ok")


class Idle(ctypes.Structure):
    _fields_ = [("size", wintypes.UINT), ("tick", wintypes.DWORD)]


def idle():
    i = Idle(ctypes.sizeof(Idle), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(i))
    return ((ctypes.windll.kernel32.GetTickCount() - i.tick) & 0xFFFFFFFF) / 1000


def at_the_pc():
    return idle() < AWAY


def program(pid):
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    name, n = ctypes.create_unicode_buffer(600), wintypes.DWORD(600)
    k.QueryFullProcessImageNameW(h, 0, name, ctypes.byref(n))
    k.CloseHandle(h)
    return name.value.lower().rsplit("\\", 1)[-1]


def in_front():
    u, pid = ctypes.windll.user32, wintypes.DWORD()
    u.GetWindowThreadProcessId(u.GetForegroundWindow(), ctypes.byref(pid))
    return program(pid.value)


def orca_in_front():
    return in_front() == "orca.exe"


def workspace_view():
    try:
        with open(os.path.join(PROFILE, "active-view.json"), encoding="utf-8") as f:
            return json.load(f).get("activeView") == "terminal"
    except (OSError, ValueError):
        return True


def visible_tab(ws):
    if not ws or not orca_in_front() or not at_the_pc() or not workspace_view():
        return None
    p = panels(ws)
    return p["front"].get(p["side"]) if p and p["shown"] and same(p["shown"], ws) else None
