"""Read-only check on Tommy's watcher and the owner's Hermes. Prints facts since the last check; changes nothing
except its own checkup-state.json. Run: python3 -I checkup.py [--since-minutes N] [--no-save]"""
import sys, os, json, re, subprocess, time, hashlib
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from identity import BOT, OWNER, SERVICE  # noqa: E402
STATE = os.path.join(HERE, "checkup-state.json")
LOG = os.path.join(HERE, "logs", "tommy.log")
SECRET = re.compile(r"(?i)(pass(word|code)?|pwd|secret|token|api[ _-]?key|otp|2fa)\s*(is|:|=)?\s*\S+")
LEAK = re.compile(r"\[(Likely|Certain|Unverified|Confirmed)\]|tool_call|tool_use|/Users/|~/\.hermes|SOUL\.md|stream-json|Traceback|"
                  r"\[\[APPROVE|system prompt|untrusted_tool_result|manage_connections|as an AI language model|\bNO_REPLY\b")
APOLOGY = re.compile(r"I hit a problem with that one|ran past my time limit")


def sh(cmd, t=20):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t).stdout.strip()
    except Exception as e:
        return f"(failed: {e})"


def main():
    now = datetime.now()
    st = json.load(open(STATE)) if os.path.exists(STATE) else {}
    since = datetime.strptime(st["last"], "%Y-%m-%d %H:%M:%S") if st.get("last") else now - timedelta(hours=1)
    if "--since-minutes" in sys.argv:
        since = now - timedelta(minutes=int(sys.argv[sys.argv.index("--since-minutes") + 1]))
    out, flags = [], []
    out.append(f"CHECK {now:%Y-%m-%d %H:%M:%S}. Window since {since:%Y-%m-%d %H:%M:%S}.")

    # 1. the service
    svc = sh(f"launchctl print gui/{os.getuid()}/{SERVICE} | grep -E '^\\s*(state|pid|runs|last exit code) ='")
    pid = (re.search(r"pid = (\d+)", svc) or [None, ""])[1]
    runs = (re.search(r"runs = (\d+)", svc) or [None, ""])[1]
    out.append(f"SERVICE pid={pid or 'NONE'} runs={runs} (was {st.get('runs', '?')})")
    if not pid:
        flags.append(f"{BOT}'s watcher is NOT running.")
    if st.get("runs") and runs and runs != st["runs"]:
        flags.append(f"{BOT}'s watcher restarted {int(runs) - int(st['runs'])} time(s) since the last check.")
    n = len(sh("pgrep -f 'tommy.py run'").split())
    if n > 1:
        flags.append(f"{n} watcher processes are running; there should be one.")

    # 2. jobs running now
    kids = sh(f"pgrep -P {pid}").split() if pid else []
    for k in kids:
        row = sh(f"ps -o etime=,command= -p {k}")
        et = row.split()[0] if row else ""
        parts = [int(x) for x in re.split(r"[-:]", et)] if et else []
        mins = (parts[-2] if len(parts) > 1 else 0) + 60 * (parts[-3] if len(parts) > 2 else 0) + 1440 * (parts[-4] if len(parts) > 3 else 0)
        out.append(f"RUNNING job for {mins} min")
        if mins >= 45:
            flags.append(f"A Hermes job has been running for {mins} minutes.")

    # 3. the watcher's log
    rows = []
    for line in open(LOG, errors="replace"):
        m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (.*)", line.rstrip("\n"))
        if m:
            t = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
            if t >= since:
                rows.append((t, m.group(2)))
    bad = [(t, x) for t, x in rows if re.search(r" ERROR |ERROR handling|Traceback|check-in failed|took longer than|parser failed", x)]
    handled = [(t, x) for t, x in rows if re.search(r": (full|guest|trusted|command|ask)\b", x)]
    sent = [(t, x) for t, x in rows if "  sent " in x]
    asked = [x for _, x in rows if re.search(fr"asked {OWNER}|approval #|waiting on {OWNER}", x)]
    out.append(f"LOG lines={len(rows)} handled={len(handled)} sent={len(sent)} problem_lines={len(bad)} approvals_mentioned={len(asked)} "
               f"last_line={rows[-1][0]:%H:%M:%S}" if rows else "LOG no lines in the window")
    for t, x in bad[-12:]:
        out.append(f"  PROBLEM {t:%H:%M:%S} {x[:170]}")
    if bad:
        flags.append(f"{len(bad)} error or time-limit line(s) in {BOT}'s log.")
    # a message Tommy started on, with nothing sent in that chat afterwards and no job running
    tag = lambda x: (re.match(r"\[(\w+)\]", x) or [None, ""])[1]
    for t, x in handled:
        if (now - t).total_seconds() > 900 and not kids and not any(t2 >= t and tag(x2) == tag(x) for t2, x2 in sent):
            who = re.sub(r"^\[\w+\]\s*", "", x)[:90]
            out.append(f"  UNANSWERED? {t:%H:%M:%S} {who}")
            flags.append(f"A message {BOT} started on at {t:%H:%M} has no reply logged: {who}")
    owner_handled = [t for t, x in handled if "(owner" in x]
    out.append(f"OWNER requests handled in window: {len(owner_handled)}")

    # 4. the owner's Hermes app in Teams
    health = sh("curl -s -m 5 http://127.0.0.1:3978/health")
    out.append(f"HERMES APP gateway health: {health or 'NO ANSWER'}")
    if health != "ok":
        flags.append("The Hermes app's gateway did not answer its health check.")
    gl = os.path.expanduser("~/.hermes/logs/gateway.log")
    gbad, slow = [], []
    if os.path.exists(gl):
        for line in open(gl, errors="replace"):
            m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", line)
            if not m or datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S") < since:
                continue
            if re.search(r" ERROR | CRITICAL |Traceback", line):
                gbad.append(re.sub(r"(session=|chat=|user=|to )[A-Za-z0-9:_@.\-]{12,}", r"\1…", line.strip())[:190])
            s = re.search(r"response ready: platform=(\w+).* time=([\d.]+)s .*response=(\d+) chars", line)
            if s and (float(s.group(2)) >= 600 or (s.group(3) == "0" and s.group(1) == "teams")):
                slow.append(f"{m.group(1)[11:]} platform={s.group(1)} time={s.group(2)}s response={s.group(3)} chars")
    out.append(f"HERMES APP log: errors={len(gbad)} slow_or_empty_replies={len(slow)}")
    out += [f"  GATEWAY {x}" for x in gbad[-8:]] + [f"  SLOW/EMPTY {x}" for x in slow[-8:]]
    if gbad:
        flags.append(f"{len(gbad)} error line(s) in the Hermes app's log.")
    if slow:
        flags.append(f"{len(slow)} Hermes reply(ies) took 10+ minutes or came back empty.")

    # 5. what Tommy actually posted (his own messages only)
    try:
        import tommy
        cfg = tommy.load("config.json", tommy.DEFAULT_CONFIG)
        me = tommy.graph("GET", "/me?$select=id", cfg)["id"]
        cut = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")       # log time is local, Graph is UTC
        chats = tommy.graph("GET", "/me/chats?$top=50&$expand=lastMessagePreview", cfg).get("value", [])
        total, per, leaks, sorry = 0, {}, [], []
        for c in chats:
            if ((c.get("lastMessagePreview") or {}).get("createdDateTime") or "")[:19] < cut:
                continue
            label = c.get("topic") or ("private chat" if c.get("chatType") == "oneOnOne" else "group chat")
            for m in tommy.graph("GET", f"/chats/{c['id']}/messages?$top=40", cfg).get("value", []):
                if m.get("messageType") != "message" or (m.get("createdDateTime") or "")[:19] < cut:
                    continue
                if ((m.get("from") or {}).get("user") or {}).get("id") != me:
                    continue
                text = " ".join(tommy.plain_text(m.get("body")).split())
                total += 1
                per[label] = per.get(label, 0) + 1
                hhmm = (datetime.strptime(m["createdDateTime"][:19], "%Y-%m-%dT%H:%M:%S") + timedelta(hours=11)).strftime("%H:%M")
                hit = LEAK.search(text)
                if hit:
                    i = max(0, hit.start() - 70)
                    leaks.append(f"{hhmm} in '{label}': …{SECRET.sub('<hidden>', text[i:i + 190])}…")
                if APOLOGY.search(text):
                    sorry.append(f"{hhmm} in '{label}'")
        out.append(f"TOMMY POSTED {total} message(s): {per}")
        out += [f"  LEAK? {x}" for x in leaks[:10]] + [f"  APOLOGY {x}" for x in sorry[:10]]
        if leaks:
            flags.append(f"{len(leaks)} of {BOT}'s messages may contain internal working text.")
        if sorry:
            flags.append(f"{BOT} sent {len(sorry)} 'I hit a problem' or time-limit apology message(s).")
        busy = {k: v for k, v in per.items() if v >= 25}
        if busy:
            flags.append(f"{BOT} posted a lot in one chat this window: {busy}")
    except Exception as e:
        out.append(f"TOMMY POSTED: could not read Teams ({str(e)[:140]})")
        flags.append(f"The check could not read {BOT}'s Teams messages (his sign-in may have lapsed).")

    # 6. access rules and waiting approvals
    try:
        acc = open(os.path.join(HERE, "access.json")).read()
        h = hashlib.sha256(acc.encode()).hexdigest()[:12]
        if st.get("access") and st["access"] != h:
            a = json.loads(acc)
            out.append(f"ACCESS RULES CHANGED. admins={a.get('admins')} people={a.get('people')} chats={len(a.get('chats') or {})}")
            flags.append(f"{BOT}'s access rules changed since the last check (levels, grants or standing rules).")
        pend = json.load(open(os.path.join(HERE, "state.json"))).get("pending", {})
        old = [k for k, p in pend.items() if time.time() - float(p.get("created") or time.time()) > 6 * 3600]
        out.append(f"WAITING ON OWNER: {len(pend)} request(s); older than 6h: {sorted(old, key=int)}")
    except Exception as e:
        h = st.get("access")
        out.append(f"ACCESS: could not read ({str(e)[:100]})")

    out.append("FLAGS: " + (" | ".join(flags) if flags else "none"))
    print("\n".join(out))
    if "--no-save" not in sys.argv:
        json.dump({"last": now.strftime("%Y-%m-%d %H:%M:%S"), "runs": runs or st.get("runs"), "access": h}, open(STATE, "w"))


main()
