import argparse, datetime, json, os, re, subprocess, sys, time, urllib.error, urllib.request
import orca, store
from store import Problem

BASE = f"http://127.0.0.1:{store.PORT}"
WORDS = {"tab": 28, "name": 80, "headline": 420, "question": 260, "option": 140}
HELP = f"""{store.NAME}: your project tabs. Use plain words. Leave out code, paths and commands.
**bold** and [words](https://...) work in any text. A text given as @file is read from that file (long or quoted texts).

projects   add ID --tab "Short name" --name "Full name" --headline "Where it stands" [--area AREA]
           set ID [--tab T] [--name N] [--headline H] [--area AREA] [--state flight|stuck|parked] [--mine]
             --area chooses the index icon from {', '.join(store.AREAS)}. Use --area none to clear it.
           finish ID --headline "What came of it"      complete; leaves the list after a day
           archive ID | restore ID | list | show ID
topics     topic ID KEY --tab "Short name" --headline "Where it stands"
             Opens a tab inside the project. Use the same key with either or both texts to change it.
             For example, topic garden labels --tab "Labels" --headline "The first labels are ready."
             Add --topic KEY to ask, review, finding or next. Questions also show up under For you.
             Answer and collect as usual with the project reference, for example garden/r3.
           move REF ID --topic KEY [--findings]    moves an open question to another project and prints its new reference
             --findings also copies the findings from the original project or topic, leaving them there too.
           settle ID KEY "What we decided"         moves the topic's decisions to Done after answers are collected
content    team ID "Team name" [--model Opus] [--doing "..."] [--report FILE] [--state working|done|blocked] [--remove]
           finding ID "..." ["..."]     adds; --replace swaps the whole list; --drop N removes line N
           finished ID "..." ["..."]    the same for the Finished list
           next ID "..." "..."          replaces What happens next
questions  ask ID pick|several "Question" --why "What the owner needs to decide" --option "Choice | what follows" ... --best N
           ask ID yesno "Question" --why "..." [--yes "what follows"] [--no "what follows"] [--best yes|no]
           ask ID text|date|number "Question" --why "..." [--unit GB] [--min N] [--max N]
           review ID "What is ready" --why "What to look at or try" [--link https://...]
             each prints its reference, for example garden/r3
             --holds "what stands still until the owner answers"   --by 2026-12-27   --for HANDLE (who gets the answer)
           withdraw REF [--because "..."]        no longer needed
           heard REF "the answer"               the owner answered in chat
answers    collect [REF ...] [--project ID] [--all] [--peek]   prints new answers and marks them taken up
           outcome REF "What came of it"         shown under Decided
panel      tabs                                  one tab per project in the right panel, repaired now
           server start|stop|restart|status

A project's sign follows from its content: an open question makes it "needs your input", an open review "ready for your
review", a blocked team "stuck". You set only flight, stuck or parked, and finish."""


def words(s, what, args, limit=None):
    if s.startswith("@"):
        with open(s[1:], encoding="utf-8-sig") as f:
            s = f.read()
    s = store.plain(s)
    if not s:
        raise Problem(f"{what}: empty.")
    if limit and len(s) > limit:
        raise Problem(f"{what}: {len(s)} characters, at most {limit}. The rest belongs in --why or in a finding.")
    if not args.anyway:
        store.check_plain(s, what)
    return s


def ref(s):
    pid, _, aid = s.partition("/")
    if not aid:
        raise Problem(f"{s!r} is not a reference like garden/r3.")
    return pid, aid


def call(path, data=None, timeout=60):
    body = None if data is None else json.dumps(data).encode()
    q = urllib.request.Request(BASE + path, body, {"X-Flight-Deck": "1", "Content-Type": "application/json"})
    with urllib.request.urlopen(q, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def ping():
    try:
        info = call("/api/ping", timeout=3)
        if not isinstance(info, dict) or not info.get("data") or not orca.same(info["data"], store.DATA) or info.get("quiet") != store.QUIET:
            raise Problem(f"Another service is using {BASE}. Choose a different FLIGHTDECK_PORT or check FLIGHTDECK_DATA and FLIGHTDECK_QUIET.")
        return info
    except (OSError, ValueError):
        return None


def start_server():
    if ping():
        return True
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("ORCA", "CLAUDE"))}
    if orca.HOME:
        env["FLIGHTDECK_WORKSPACE"] = orca.HOME
    env["FLIGHTDECK_DATA"] = store.DATA
    cmd = [os.path.join(sys.base_prefix, "pythonw.exe"), "-B", os.path.join(store.HERE, "server.py")]
    free = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    for flags in (free | subprocess.CREATE_BREAKAWAY_FROM_JOB, free):
        try:
            subprocess.Popen(cmd, cwd=store.HERE, env=env, creationflags=flags, close_fds=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            break
        except PermissionError:
            continue
    for _ in range(50):
        if ping():
            return True
        time.sleep(0.2)
    return False


def stop_server():
    if ping():
        call("/api/quit", {})
        for _ in range(50):
            if not ping():
                return True
            time.sleep(0.2)
    return not ping()


def sign_line(p):
    states = [store.team_now(t)[0] for t in p["teams"]]
    n = len(store.opens(p))
    out = f"{p['id']}: {store.STATES[store.derive(p, states)][1]}" + (f", {n} open for you" if n else "")
    waiting = [a["id"] for a in p["asks"] if store.phase(a) == "answered"]
    if waiting:
        out += f", answers to collect: {' '.join(waiting)}"
    out += f", area: {p.get('area') or 'none'}"
    if store.wrapping_up(p, states):
        out += ". All teams done, nothing open: finish it or give it its next step"
    return out


def add(a):
    p = store.blank(a.id, words(a.tab, "tab", a, WORDS["tab"]), words(a.name, "name", a, WORDS["name"]),
                    words(a.headline, "headline", a, WORDS["headline"]), orca.me())
    store.set_area(p, a.area)
    store.start(p)
    return sign_line(p)


def set_(a):
    with store.edit(a.id) as p:
        store.set_area(p, a.area)
        for k in ("tab", "name", "headline"):
            if getattr(a, k):
                p[k] = words(getattr(a, k), k, a, WORDS[k])
        if a.state:
            p["state"] = a.state
            p.pop("done", None)
        if a.mine:
            p["owner"] = orca.me()
    return sign_line(p)


def finish(a):
    with store.edit(a.id) as p:
        left = [f"{p['id']}/{x['id']}" for x in p["asks"] if store.phase(x) in ("open", "answered")]
        if left:
            raise Problem(f"not finished: {' '.join(left)} still open or not collected. Collect or withdraw first.")
        p["headline"] = words(a.headline, "headline", a, WORDS["headline"])
        p["done"], p["state"] = store.now(), "flight"
    return sign_line(p) + ". It leaves the list in a day; archive does it now"


def archive(a):
    p = store.load(a.id)
    left = [f"{a.id}/{x['id']}" for x in p["asks"] if store.phase(x) in ("open", "answered")]
    if left:
        raise Problem(f"not archived: {' '.join(left)} still open or not collected. Collect or withdraw first.")
    store.move(a.id, True)
    return f"{a.id}: in the archive under Finished earlier"


def restore(a):
    return sign_line(store.move(a.id, False))


def topic(a):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,30}", a.key):
        raise Problem("Use small letters, digits and dashes for the topic key, up to 31 characters.")
    with store.edit(a.id) as p:
        if p.get("archived") or a.id == store.DESK:
            raise Problem("Open topics in a project on the list.")
        topics = p.setdefault("topics", [])
        if not any(t["id"] == a.key for t in topics):
            if not a.tab or not a.headline:
                raise Problem("A new topic needs both --tab and --headline.")
            topics.append({"id": a.key, "findings": [], "next": []})
        elif a.tab is None and a.headline is None:
            raise Problem("Give --tab or --headline to change this topic.")
        t = store.active_topic(p, a.key)
        for k in ("tab", "headline"):
            if getattr(a, k) is not None:
                t[k] = words(getattr(a, k), k, a, WORDS[k])
        p.pop("done", None)
    return f"{a.id}, topic {a.key}: {t['tab']} - {t['headline']}"


def settle(a):
    with store.edit(a.id) as p:
        t = store.active_topic(p, a.key)
        left = [f"{a.id}/{x['id']}" for x in p["asks"] if x.get("topic") == a.key and store.phase(x) in ("open", "answered")]
        if left:
            raise Problem(f"Collect or withdraw first: {' '.join(left)}.")
        t["closing"] = words(a.closing, "closing sentence", a, WORDS["headline"])
    return f"{a.id}: {t['tab']} is under Done."


def move(a):
    source, aid = ref(a.ref)
    return store.move_ask(source, aid, a.id, a.topic, a.findings)


def team(a):
    with store.edit(a.id) as p:
        t = next((t for t in p["teams"] if t["name"].lower() == a.name.lower()), None)
        if a.remove:
            if not t:
                raise Problem(f"{a.id} has no team {a.name!r}: {', '.join(t['name'] for t in p['teams']) or 'none'}.")
            p["teams"].remove(t)
            return f"{a.id}: team {t['name']} removed"
        if not t:
            if not a.doing:
                raise Problem("a new team needs --doing.")
            t = {"name": words(a.name, "team name", a, 60), "working_until": time.time() + 86400}
            p["teams"].append(t)
        for k in ("model", "doing"):
            if getattr(a, k):
                t[k] = words(getattr(a, k), k, a)
        if a.report:
            t["report"] = os.path.abspath(a.report).replace("\\", "/")
        if a.state:
            t["state"] = a.state
            if a.state == "working":
                t["working_until"] = time.time() + 86400
            else:
                t.pop("working_until", None)
    state, seen, _ = store.team_now(t)
    return f"{a.id}: {t['name']} is {state}" + (" (report file not there yet)" if t.get("report") and not seen else "")


def change_list(a, key):
    with store.edit(a.id) as project:
        p = store.active_topic(project, a.topic) if getattr(a, "topic", None) is not None else project
        if a.drop:
            if not 1 <= a.drop <= len(p[key]):
                raise Problem(f"there are {len(p[key])} lines.")
            p[key].pop(a.drop - 1)
        items = [words(x, key, a) for x in a.items]
        p[key] = items if a.replace else p[key] + items
        return f"{a.id}: {len(p[key])} lines\n" + "\n".join(f"  {i}. {x}" for i, x in enumerate(p[key], 1))


def finding(a):
    return change_list(a, "findings")


def finished(a):
    return change_list(a, "finished")


def next_(a):
    a.drop, a.replace = None, True
    return change_list(a, "next")


def option(s, a):
    text, _, means = s.partition("|")
    out = {"text": words(text, "option", a, WORDS["option"])}
    if means.strip():
        out["means"] = words(means, "option", a)
    return out


def asker(a):
    who = orca.me()
    if a.for_:
        t = next((t for t in orca.terminals() or [] if t["handle"] == a.for_), None)
        if not t:
            raise Problem(f"no terminal {a.for_}.")
        ws = t.get("worktreeId") or ""
        who = {"handle": a.for_, "pane": f"{t.get('tabId')}:{t.get('leafId')}", "workspace": ws,
               "name": orca.called(ws.split("::")[1] if "::" in ws else "", "::workspace:" in ws)}
    return who


def put_question(a, kind, options):
    if a.by:
        try:
            datetime.date.fromisoformat(a.by)
        except ValueError:
            raise Problem("--by needs a date like 2026-12-27.")
    title, why = words(a.title, "question", a, WORDS["question"]), words(a.why, "why", a)
    link = getattr(a, "link", None)
    if link and not re.match(r"https?://", link):
        raise Problem("--link needs a web address.")
    more = {k: getattr(a, k, None) for k in ("min", "max", "by")}
    more.update({k: words(getattr(a, k), k, a) for k in ("unit", "holds") if getattr(a, k, None)})
    who = asker(a)
    with store.edit(a.id) as p:
        if p.get("archived"):
            raise Problem(f"{a.id} is in the archive: restore it first.")
        x = store.new_ask(p, kind, title, who, why=why, options=options, link=link, topic=a.topic, **more)
        p.pop("done", None)
    return f"{a.id}/{x['id']}"


def ask(a):
    if a.kind in ("pick", "several"):
        if not a.option:
            raise Problem(f"{a.kind} needs --option \"Choice | what follows\", once per choice.")
        options = [option(o, a) for o in a.option]
        if len(options) > 26:
            raise Problem("at most 26 choices.")
        if a.best not in (None, "0"):
            if not a.best.isdigit() or not 1 <= int(a.best) <= len(options):
                raise Problem(f"--best is the number of the recommended choice, 1 to {len(options)}.")
            options[int(a.best) - 1]["best"] = True
        elif a.best is None and a.kind == "pick" and len(options) > 1:
            raise Problem("mark the choice you recommend with --best N (or --best 0 if you truly have none).")
    elif a.kind == "yesno":
        if a.option:
            raise Problem("yesno takes --yes and --no instead of --option.")
        options = [{"for": k, "means": words(v, k, a) if v else "", "best": a.best == k} for k, v in (("yes", a.yes), ("no", a.no))]
    else:
        if a.option:
            raise Problem(f"{a.kind} takes no --option.")
        options = None
    return put_question(a, a.kind, options)


def review(a):
    return put_question(a, "review", None)


def withdraw(a):
    pid, aid = ref(a.ref)
    with store.edit(pid) as p:
        x = store.get_ask(p, aid)
        if store.phase(x) == "taken":
            raise Problem(f"{a.ref} is decided and stays as the record.")
        x["withdrawn"] = {"at": store.now(), "because": words(a.because, "because", a) if a.because else ""}
    return sign_line(p)


def heard(a):
    pid, aid = ref(a.ref)
    with store.edit(pid) as p:
        x = store.get_ask(p, aid)
        if store.phase(x) == "taken":
            raise Problem(f"{a.ref} was answered and taken up already.")
        if x.get("answer"):
            x.setdefault("before", []).append(x["answer"])
        x["answer"] = {"value": None, "text": words(a.answer, "answer", a), "at": store.now(), "nr": len(x.get("before", [])) + 1, "chat": True}
        x["taken"] = {"at": store.now(), "by": orca.me()["name"]}
    return sign_line(p)


def mine(p, x, who):
    for w in (x["asker"], p.get("owner") or {} if x["kind"] == "note" else {}):
        if who["handle"] and w.get("handle") == who["handle"] or orca.matches(who["workspace"], w.get("workspace")):
            return True
    return store.QUIET


def tell(p, x):
    a = x["answer"]
    where = p["name"] + (f", topic {store.topic(p, x['topic'])['tab']}" if x.get("topic") else "")
    out = [f"{p['id']}/{x['id']}  ({where})"]
    if x["kind"] == "note":
        out += ["  The owner wrote: " + a["text"].replace("\n", "\n    ")]
    else:
        out += ["  Question: " + x["title"], "  ANSWER: " + store.in_words(x).replace("\n", "\n    ")]
    if a.get("note"):
        out.append("  Owner note: " + a["note"].replace("\n", "\n    "))
    out.append(f"  Answered {a['at']}, asked by {x['asker'].get('name') or 'an unknown session'}"
               + (f", changed {a['nr'] - 1} time(s)" if a["nr"] > 1 else ""))
    return "\n".join(out)


def collect(a):
    who, got, others, wanted = orca.me(), [], [], {ref(r) for r in a.refs}
    missing, taken = set(wanted), False
    for pid in store.ids() + store.ids("archive") + [store.desk()["id"]]:
        if wanted and pid not in {project for project, _ in wanted} or a.project and pid != a.project:
            continue
        with store.lock(pid):
            path = store.find(pid)
            if not path:
                continue
            p, new = store.read(path), False
            for x in p["asks"]:
                state, key = store.phase(x), (pid, x["id"])
                if wanted and key not in wanted:
                    continue
                missing.discard(key)
                if state != "answered":
                    if wanted:
                        how = {"taken": f"taken up by {(x.get('taken') or {}).get('by')}", "open": "not answered yet", "withdrawn": "withdrawn"}[state]
                        if x.get("moved_to"):
                            how = "moved to " + x["moved_to"]
                        got.append((x["answer"]["at"] if x.get("answer") else "", f"{pid}/{x['id']}: {how}" + ("\n" + tell(p, x) if x.get("answer") else "")))
                    continue
                if not (wanted or a.all or a.project or mine(p, x, who)):
                    others.append(f"{pid}/{x['id']} for {x['asker'].get('name') or 'unknown'}")
                    continue
                got.append((x["answer"]["at"], tell(p, x)))
                if not a.peek:
                    x["taken"], new = {"at": store.now(), "by": who["name"]}, True
            if new:
                store.write(path, p)
                taken = True
    out = [text for _, text in sorted(got)]
    out += [f"{p}/{i}: no such question" for p, i in sorted(missing)]
    if taken:
        out.append("Act on these, then: outcome REF \"what came of it\".")
    if not out:
        out = ["No new answers for this session."]
    if others:
        out.append("Waiting for other sessions: " + ", ".join(others))
    return "\n\n".join(out)


def outcome(a):
    pid, aid = ref(a.ref)
    with store.edit(pid) as p:
        x = store.get_ask(p, aid)
        if store.phase(x) != "taken":
            raise Problem(f"{a.ref} has not been collected yet.")
        x["outcome"] = {"text": words(a.text, "outcome", a), "at": store.now()}
    return f"{a.ref}: recorded"


def list_(a):
    rows = [sign_line(store.load(i)) for i in store.ids()]
    filed = [f"{i} (area: {store.load(i).get('area') or 'none'})" for i in store.ids("archive")]
    return "\n".join(rows or ["No projects."]) + (f"\nArchive: {', '.join(filed)}" if filed else "")


def show(a):
    p = store.load(a.id)
    out = [sign_line(p), f"{p['name']} (tab: {p['tab']}), changed {p['updated']}", p["headline"], ""]
    for t in p["teams"]:
        out.append(f"team {t['name']} ({t.get('model', '')}): {store.team_now(t)[0]}. {t.get('doing', '')}")
    for key in ("findings", "next", "finished"):
        out += [f"{key} {i}. {x}" for i, x in enumerate(p[key], 1)]
    for t in p.get("topics", []):
        out.append(f"topic {t['id']} ({t['tab']}): " + ("settled. " + t["closing"] if t.get("closing") else t["headline"]))
        if not t.get("closing"):
            for key in ("findings", "next"):
                out += [f"  {key} {i}. {x}" for i, x in enumerate(t[key], 1)]
    for x in p["asks"]:
        text = x["title"] or (x.get("answer") or {}).get("text", "")
        where = f" in {x['topic']}" if x.get("topic") else ""
        out.append(f"{p['id']}/{x['id']} {x['kind']}{where}, {store.phase(x)}: {text}"
                   + (" -> " + x["moved_to"] if x.get("moved_to") else "")
                   + (f" -> {store.in_words(x)}" if x.get("answer") and x["kind"] != "note" else ""))
    return "\n".join(out)


def tabs(a):
    r = call("/api/tabs", {}, timeout=300)
    if not r["ok"]:
        raise Problem(r["why"])
    bits = [f"{len(r['tabs'])} board tabs, right panel"]
    bits += [f"{k}: {', '.join(x or 'overview' for x in r[k])}" for k in ("opened", "closed", "reloaded", "kept") if r[k]]
    bits += [f"NOT right: {k or 'overview'}: {v}" for k, v in r["failed"].items()]
    return "\n".join(bits)


def server(a):
    if a.what in ("stop", "restart") and not stop_server():
        raise Problem("it did not stop.")
    if a.what in ("start", "restart") and not start_server():
        raise Problem("it did not start. See the server log in your data folder.")
    p = ping()
    return f"running at {BASE}, process {p['pid']}, build {p['build']}, {len(p['tabs'])} tabs" if p else "not running"


def parser():
    top = argparse.ArgumentParser(prog="board.py", description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter, usage="board.py COMMAND ...")
    subs = top.add_subparsers(dest="cmd", metavar="")

    def cmd(name, work, *spec):
        s = subs.add_parser(name)
        s.set_defaults(work=work)
        s.add_argument("--anyway", action="store_true")
        for names, more in spec:
            s.add_argument(*names.split(), **more)
        return s
    one, some, yes = {}, {"nargs": "*"}, {"action": "store_true"}
    texts = [("--tab", one), ("--name", one), ("--headline", one)]
    scope = ("--topic", one)
    asking = [("title", one), ("--why", {"required": True}), ("--holds", one), ("--by", one), ("--for", {"dest": "for_"}), scope]
    area = ("--area", {"help": ", ".join(store.AREAS) + " or none to clear"})
    cmd("add", add, ("id", one), *[(n, {"required": True}) for n, _ in texts], area)
    cmd("set", set_, ("id", one), *texts, area, ("--state", {"choices": ("flight", "stuck", "parked")}), ("--mine", yes))
    cmd("finish", finish, ("id", one), ("--headline", {"required": True}))
    cmd("archive", archive, ("id", one))
    cmd("restore", restore, ("id", one))
    cmd("list", list_)
    cmd("show", show, ("id", one))
    cmd("topic", topic, ("id", one), ("key", one), ("--tab", one), ("--headline", one))
    cmd("settle", settle, ("id", one), ("key", one), ("closing", one))
    cmd("move", move, ("ref", one), ("id", one), ("--topic", {"required": True}), ("--findings", yes))
    cmd("team", team, ("id", one), ("name", one), ("--model", one), ("--doing", one), ("--report", one),
        ("--state", {"choices": ("working", "done", "blocked")}), ("--remove", yes))
    lines = [("id", one), ("items", some), ("--replace", yes), ("--drop", {"type": int})]
    cmd("finding", finding, *lines, scope)
    cmd("finished", finished, *lines)
    cmd("next", next_, ("id", one), ("items", some), scope)
    cmd("ask", ask, ("id", one), ("kind", {"choices": store.KINDS[:6]}), *asking, ("--option", {"action": "append"}), ("--best", one),
        ("--yes", one), ("--no", one), ("--unit", one), ("--min", {"type": float}), ("--max", {"type": float}))
    cmd("review", review, ("id", one), *asking, ("--link", one))
    cmd("withdraw", withdraw, ("ref", one), ("--because", one))
    cmd("heard", heard, ("ref", one), ("answer", one))
    cmd("collect", collect, ("refs", some), ("--project", one), ("--all", yes), ("--peek", yes))
    cmd("outcome", outcome, ("ref", one), ("text", one))
    cmd("tabs", tabs)
    cmd("server", server, ("what", {"choices": ("start", "stop", "restart", "status")}))
    return top


def main():
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    top = parser()
    a = top.parse_args()
    if not a.cmd:
        print(HELP)
        return 0
    try:
        if a.cmd != "server" and not start_server():
            print("The pages are not being served: the server did not start. The change below is recorded anyway.", file=sys.stderr)
        print(a.work(a))
        return 0
    except Problem as e:
        print(f"board: {e}", file=sys.stderr)
        return 1
    except urllib.error.URLError as e:
        print(f"board: the server did not answer: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
