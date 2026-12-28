import contextlib, datetime, hashlib, html, json, msvcrt, os, re, time

HERE = os.path.dirname(os.path.abspath(__file__))
QUIET = os.environ.get("FLIGHTDECK_QUIET") == "1"
DATA = os.path.abspath(os.environ.get("FLIGHTDECK_DATA") or os.path.join(HERE, "sample-data" if QUIET else "data"))
PORT = int(os.environ.get("FLIGHTDECK_PORT") or (8942 if QUIET else 8941))
NAME = "Mission Control"
DESK = "desk"
RESERVED = {DESK, "api", "icon", "archive", "server"}
KEEP_DONE = 24 * 3600
AREAS = {"computer": "Computer and network", "games": "Games", "videos": "Videos",
         "health": "Health", "home": "Home", "money": "Money"}
STATES = {
    "input": (0, "Needs your input", "I cannot go on, or soon cannot, without a decision or a fact from you."),
    "review": (1, "Ready for your review", "Something is finished for you to look at or try. Nothing is held up meanwhile."),
    "stuck": (2, "Stuck, I am on it", "Something failed that is mine to fix. Nothing for you to do."),
    "flight": (3, "In flight", "Teams are working. Nothing is needed from you."),
    "parked": (4, "Parked", "Set aside on purpose until you or an outside event brings it back."),
    "done": (5, "Complete", "Finished. It leaves the list after a day and stays under Finished earlier."),
}
KINDS = ("pick", "several", "yesno", "text", "date", "number", "review", "note")
REVIEW = {"good": "Good as it is", "change": "Change something"}
NOT_PLAIN = (
    (r"\b[A-Za-z]:[\\/]+\w", "a file path"),
    (r"(?<![\w:/.])(?:~|\.{1,2})?/(?:[\w.-]+/)+[\w.-]*", "a file path"),
    (r"\b[\w-]+\.(?:py|pyw|ps1|md|jsonl?|html?|js|ts|css|bat|cmd|dll|[ch]pp|cs|rs|toml|ya?ml|log|sh|ini|cfg|sqlite|db)\b", "a file name"),
    (r"`", "code marks"),
    (r"(?<![\w-])--[a-z][\w-]+", "a command option"),
    (r"\bterm_[0-9a-f]{6}", "a terminal id"),
    (r"\b(?=[0-9a-f]*[0-9])(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b", "a commit id"),
)
REPORT = re.compile(r"^\W*STATUS\W+(WORKING|DONE|BLOCKED|PAUSED)\b", re.I | re.M)
HELD = re.compile(r"^\W*(PAUSED|HALTED)\b", re.I | re.M)
CARRIED = {"working": "flight", "waiting": "input"}


class Problem(Exception):
    pass


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def age(iso):
    return (datetime.datetime.now().astimezone() - datetime.datetime.fromisoformat(iso)).total_seconds()


def plain(s):
    s = re.sub(r"</?(?:b|strong)\s*>", "**", str(s), flags=re.I)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</?(?:i|em|u|p|ul|ol|li|span|code|div)(?:\s[^>]*)?>", "", s, flags=re.I)
    return html.unescape(s).replace("\r\n", "\n").strip()


def check_plain(s, what):
    bare = re.sub(r"https?://[^\s)]+", "", s)
    for rx, name in NOT_PLAIN:
        m = re.search(rx, bare)
        if m:
            raise Problem(f"{what}: contains {name} ({m.group(0)!r}). Write in plain words for the owner. "
                          f"Use --anyway only when the owner needs the exact text.")


@contextlib.contextmanager
def lock(name, wait=20):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", name or ""):
        raise Problem("Invalid project id.")
    os.makedirs(DATA, exist_ok=True)
    f = open(os.path.join(DATA, f".{name}.lock"), "a+b")
    end = time.monotonic() + wait
    try:
        while True:
            try:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() > end:
                    raise Problem(f"{name}: another session has held this project for {wait} s. Try again.")
                time.sleep(0.02)
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        f.close()


def patiently(work):
    for n in range(150):
        try:
            return work()
        except PermissionError:
            if n == 149:
                raise
            time.sleep(0.02)


def live_path(pid):
    return os.path.join(DATA, pid + ".json")


def archive_path(pid):
    return os.path.join(DATA, "archive", pid + ".json")


def find(pid):
    return next((p for p in (live_path(pid), archive_path(pid)) if os.path.exists(p)), None)


def read(path):
    def work():
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return patiently(work)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{time.monotonic_ns()}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    patiently(lambda: os.replace(tmp, path))


def load(pid):
    path = find(pid) if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", pid or "") else None
    if not path:
        raise Problem(f"no project {pid!r}. Projects: {', '.join(ids()) or 'none'}.")
    return read(path)


@contextlib.contextmanager
def edit(pid, touch=True):
    with lock(pid):
        p = load(pid)
        path = find(pid)
        yield p
        if touch:
            p["updated"] = now()
        write(path, p)


def ids(where=""):
    try:
        return sorted(n[:-5] for n in os.listdir(os.path.join(DATA, where)) if n.endswith(".json") and n[:-5] != DESK)
    except FileNotFoundError:
        return []


def blank(pid, tab, name, headline, owner):
    t = now()
    return {"id": pid, "tab": tab, "name": name, "headline": headline, "state": "flight", "owner": owner, "created": t,
            "updated": t, "count": 0, "teams": [], "findings": [], "next": [], "finished": [], "asks": []}


def set_area(p, area):
    if area is None:
        return
    if area == "none":
        p.pop("area", None)
    elif area in AREAS:
        p["area"] = area
    else:
        raise Problem(f"Unknown area {area!r}. Choose from {', '.join(AREAS)} or use none to clear it.")


def start(p):
    pid = p["id"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,30}", pid) or pid in RESERVED:
        raise Problem(f"{pid!r} cannot be a project id: small letters, digits and dashes, and not one of {sorted(RESERVED)}.")
    with lock(pid):
        if find(pid):
            raise Problem(f"{pid!r} exists already" + (": use set." if os.path.exists(live_path(pid)) else " in the archive: use restore."))
        write(live_path(pid), p)


def desk():
    if not find(DESK):
        with lock(DESK):
            if not find(DESK):
                write(live_path(DESK), blank(DESK, NAME, NAME, "", {}))
    return load(DESK)


def move(pid, to_archive):
    with lock(pid):
        a, b = (live_path(pid), archive_path(pid)) if to_archive else (archive_path(pid), live_path(pid))
        if not os.path.exists(a):
            raise Problem(f"{pid!r} is not " + ("on the list." if to_archive else "in the archive."))
        p = read(a)
        if to_archive:
            p["archived"] = now()
        else:
            p.pop("archived", None)
            p.pop("done", None)
            p["updated"] = now()
        write(b, p)
        patiently(lambda: os.remove(a))
        return p


def team_now(t):
    state, seen = t.get("state") or "working", None
    if t.get("report"):
        try:
            with open(t["report"], encoding="utf-8-sig", errors="replace") as f:
                text = f.read(4000)
                m = REPORT.search(text)
            seen = datetime.datetime.fromtimestamp(os.path.getmtime(t["report"])).astimezone().isoformat(timespec="seconds")
            if m:
                state = m.group(1).lower()
                if state == "working" and HELD.search(text[m.end():m.end() + 400]):
                    state = "paused"
                return state, seen, state == "working"
        except OSError:
            pass
    return state, seen, state == "working" and time.time() < t.get("working_until", 0)


def phase(a):
    return "withdrawn" if a.get("withdrawn") else "taken" if a.get("taken") else "answered" if a.get("answer") else "open"


def opens(p):
    return [a for a in p["asks"] if phase(a) == "open"]


def topic(p, key):
    t = next((t for t in p.get("topics", []) if t["id"] == key), None)
    if not t:
        raise Problem(f"{p['id']} has no topic {key!r}. Use topic to open one first.")
    return t


def active_topic(p, key):
    t = topic(p, key)
    if t.get("closing"):
        raise Problem(f"{t['tab']} is settled.")
    return t


def move_ask(source, aid, dest, key, findings):
    if source == dest or DESK in (source, dest):
        raise Problem("Choose two different projects.")
    first, second = sorted((source, dest))
    with lock(first), lock(second):
        p, q = load(source), load(dest)
        if p.get("archived") or q.get("archived"):
            raise Problem("Restore the archived project first.")
        a = get_ask(p, aid)
        if phase(a) != "open" or a["kind"] == "note":
            raise Problem(f"{source}/{aid} is not an open question.")
        t = active_topic(q, key)
        if findings:
            origin = topic(p, a["topic"]) if a.get("topic") else p
            for line in origin["findings"]:
                if line not in t["findings"]:
                    t["findings"].append(line)
        q["count"] += 1
        moved = dict(a, id=f"r{q['count']}", topic=key, moved_from=f"{source}/{aid}")
        q["asks"].append(moved)
        q.pop("done", None)
        ref = f"{dest}/{moved['id']}"
        p["updated"] = q["updated"] = now()
        a["withdrawn"] = {"at": p["updated"], "because": f"Moved to {q['name']} under {t['tab']}."}
        a["moved_to"] = ref
        write(live_path(dest), q)
        try:
            write(live_path(source), p)
        except OSError:
            raise Problem(f"Copied to {ref}, but could not close {source}/{aid}. Withdraw the original before trying anything else.")
        return ref


def urgency(a):
    return 0 if a.get("holds") else 1, a.get("by") or "9999", a["asked"]


def derive(p, team_states):
    if p.get("done") or p.get("archived"):
        return "done"
    o = opens(p)
    if any(a["kind"] != "review" for a in o):
        return "input"
    if o:
        return "review"
    if p.get("state") == "parked":
        return "parked"
    if p.get("state") == "stuck" or "blocked" in team_states:
        return "stuck"
    return "flight"


def wrapping_up(p, team_states):
    return (bool(team_states) and all(s == "done" for s in team_states) and not p.get("done") and p.get("state") != "parked"
            and not any(phase(a) in ("open", "answered") for a in p["asks"]))


def mark(*what):
    return hashlib.sha1(json.dumps(what, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]


def tagged(p, team_states):
    s = derive(p, team_states)
    out = {"headline": "headline:" + mark(p["headline"]), "sign": "sign:" + s if s in ("stuck", "parked", "done") else None,
           "teams": ["team:" + mark(t["name"], t.get("model"), t.get("doing"), st) for t, st in zip(p["teams"], team_states)]}
    for key in ("findings", "next", "finished"):
        out[key] = [key + ":" + mark(x) for x in p[key]]
    out["topics"] = []
    for t in p.get("topics", []):
        tags = {"headline": "topic:" + mark(t["id"], t["tab"], t.get("closing") or t["headline"], bool(t.get("closing")))}
        for key in ("findings", "next"):
            tags[key] = [key + ":" + mark(t["id"], x) for x in t[key]] if not t.get("closing") else []
        out["topics"].append(tags)
    out["asks"] = [None if a["kind"] == "note" and not a.get("outcome") else
                   "ask:" + mark(a["id"], a["title"], a.get("why"), a.get("options"), a.get("holds"), a.get("by"),
                                 bool(a.get("withdrawn")), (a.get("outcome") or {}).get("text")) for a in p["asks"]]
    return out


def flat(tags):
    out = set()
    for key, v in tags.items():
        if key == "topics":
            for t in v:
                out |= flat(t)
        else:
            out |= set(v) if isinstance(v, list) else {v}
    return out - {None}


def new_ask(p, kind, title, asker, **more):
    if more.get("topic") is not None:
        active_topic(p, more["topic"])
    p["count"] = p.get("count", 0) + 1
    a = {"id": ("n" if kind == "note" else "r") + str(p["count"]), "kind": kind, "title": title, "asked": now(), "asker": asker}
    a.update({k: v for k, v in more.items() if v not in (None, "", [])})
    p["asks"].append(a)
    return a


def get_ask(p, aid):
    a = next((a for a in p["asks"] if a["id"] == aid), None)
    if not a:
        raise Problem(f"{p['id']} has no question {aid!r}.")
    return a


def letter(i):
    return "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[i]


def say_date(iso):
    d = datetime.date.fromisoformat(iso)
    return f"{d:%A, %B} {d.day}, {d.year}"


def say_number(n):
    return f"{int(n):,}" if float(n).is_integer() else f"{n:,}"


def read_number(a, value):
    try:
        n = float(str(value).replace(",", ""))
        if n != n or n in (float("inf"), float("-inf")):
            raise ValueError
    except ValueError:
        raise Problem("That is not a number.")
    low, high = a.get("min"), a.get("max")
    if low is not None and n < low or high is not None and n > high:
        raise Problem("It has to be " + (f"from {say_number(low)} to {say_number(high)}." if None not in (low, high)
                                         else f"at least {say_number(low)}." if low is not None else f"at most {say_number(high)}."))
    n = int(n) if n.is_integer() else n
    return n, " ".join(filter(None, (say_number(n), a.get("unit"))))


def read_answer(a, value, note):
    note = str(note or "").strip()[:8000]
    k, opts = a["kind"], a.get("options") or []

    def index(v):
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v < len(opts):
            raise Problem("That choice is not on the list any more.")
        return v
    if value is None and k in ("pick", "yesno"):
        if not note:
            raise Problem("Pick one, or write what you want instead.")
        return None, "Something else", note
    if k == "pick":
        return index(value), f"{letter(value)}. {opts[value]['text']}", note
    if k == "several":
        picked = sorted({index(v) for v in (value or [])})
        return picked, "; ".join(f"{letter(i)}. {opts[i]['text']}" for i in picked) or "None of these", note
    if k == "yesno":
        if not isinstance(value, bool):
            raise Problem("Pick yes or no.")
        return value, "Yes" if value else "No", note
    if k == "review":
        if value not in REVIEW:
            raise Problem("Pick one of the two.")
        if value == "change" and not note:
            raise Problem("Say what should change.")
        return value, REVIEW[value], note
    if k == "date":
        try:
            return value, say_date(value), note
        except (TypeError, ValueError):
            raise Problem("That is not a full date.")
    if k == "number":
        return (*read_number(a, value), note)
    text = str(value or "").strip()[:8000]
    if not text:
        raise Problem("Write something first.")
    return text, text, note


def put_answer(a, value, note):
    if phase(a) in ("taken", "withdrawn"):
        raise Problem(phase(a))
    value, words, note = read_answer(a, value, note)
    if a.get("answer"):
        a.setdefault("before", []).append(a["answer"])
    a["answer"] = {"value": value, "text": words, "at": now(), "nr": len(a.get("before", [])) + 1}
    if note:
        a["answer"]["note"] = note
    a.pop("mail", None)


def in_words(a):
    x = a["answer"]
    return f"{x['text']} ({x['value']})" if a["kind"] == "date" else x["text"]


def carry_over(q, owner):
    s = CARRIED.get(q.get("state"), q.get("state") or "flight")
    p = blank(q["id"], plain(q["tab"]), plain(q["name"]), plain(q.get("headline", "")), owner)
    p["state"] = s if s in ("flight", "stuck", "parked") else "flight"
    for key, source in (("findings", "findings"), ("next", "next"), ("finished", "done_items")):
        p[key] = [plain(x) for x in q.get(source) or []]
    for x in q.get("teams") or []:
        team = {k: plain(x[k]) for k in ("name", "model", "doing") if x.get(k)}
        if x.get("report"):
            team["report"] = x["report"]
        st = {"waiting": "blocked"}.get(x.get("state"), x.get("state"))
        if st in ("working", "done", "blocked"):
            team["state"] = st
        p["teams"].append(team)
    for line in q.get("needs_you") or []:
        new_ask(p, "review" if s == "review" else "text", plain(line), owner)
    if s == "done":
        p["done"] = now()
    return p
