"""dav: the owner's tasks and calendar on Radicale (CalDAV), for agents.

Config ~/.config/dav.json:
  {"url": "http://127.0.0.1:5232/", "user": "omp", "home": "dima",
   "password_command": "cat /run/secrets/radicale/omp_password"}
`home` is where new lists are made (the owner's, so his apps see them).
Output: one JSON object per line.
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

import caldav
from caldav.lib import error
from dateutil.rrule import rrulestr

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "dav.json"


def die(msg):
    sys.exit(f"dav: {msg}")


def out(d):
    print(json.dumps(d, ensure_ascii=False))


def connect():
    try:
        cfg = json.loads(CONFIG.read_text())
    except FileNotFoundError:
        die(f"{CONFIG} is missing: CalDAV isn't set up for this user; tell the owner")
    r = subprocess.run(cfg["password_command"], shell=True, capture_output=True, text=True)
    if r.returncode:
        die(f"password_command failed: {r.stderr.strip()}")
    pw = r.stdout.rstrip("\n")
    # Basic up front: probing anonymously first costs Radicale's 1 s failed-login delay.
    return caldav.DAVClient(url=cfg["url"], username=cfg["user"], password=pw, auth_type="basic"), cfg


def list_id(cal):
    return unquote(urlparse(str(cal.url)).path).strip("/")


def calendars(client, cfg):
    """Every list in every home, not just the login's own."""
    root = caldav.DAVObject(client, url=cfg["url"])
    cals = []
    for url, _, _ in root.children():
        cals += caldav.CalendarSet(client, url=url).get_calendars()
    return cals


def resolve(cals, name):
    hits = [c for c in cals if list_id(c) == name.strip("/")]
    hits = hits or [c for c in cals if (c.get_display_name() or "").casefold() == name.casefold()]
    if len(hits) != 1:
        die(f"list {name!r}: {'ambiguous' if hits else 'not found'}; see `dav lists`")
    return hits[0]


def find(cals, uid):
    for cal in cals:
        try:
            return cal.get_object_by_uid(uid)
        except error.NotFoundError:
            pass
    die(f"no item with uid {uid}")


def when(s):
    """YYYY-MM-DD is a whole day; a time without offset is local time.
    Times are stored in UTC: icalendar writes a bare offset as floating time."""
    if len(s) == 10:
        return dt.date.fromisoformat(s)
    return dt.datetime.fromisoformat(s).astimezone(dt.timezone.utc)


def show(v):
    return (v.astimezone() if isinstance(v, dt.datetime) and v.tzinfo else v).isoformat()


def item(obj, cal_id):
    c = obj.icalendar_component
    d = {"uid": str(c["UID"]), "list": cal_id, "summary": str(c.get("SUMMARY", ""))}
    for key in ("DTSTART", "DTEND", "DUE", "COMPLETED", "RECURRENCE-ID"):
        if key in c:
            d[key.lower()] = show(c[key].dt)
    for key in ("STATUS", "LOCATION", "DESCRIPTION", "RELATED-TO"):
        if key in c:
            d[key.lower()] = str(c[key])
    if int(c.get("PRIORITY", 0)):
        d["priority"] = int(c["PRIORITY"])
    if "RRULE" in c:
        d["rrule"] = c["RRULE"].to_ical().decode()
    if "CATEGORIES" in c:
        cats = c["CATEGORIES"] if isinstance(c["CATEGORIES"], list) else [c["CATEGORIES"]]
        d["tags"] = [str(t) for cat in cats for t in cat.cats]
    return d


def advance(c):
    """Done on a repeating task: move it to its next date, the way task apps do.
    False when the rule has no next date (UNTIL passed)."""
    keys = [k for k in ("DTSTART", "DUE") if k in c]
    if not keys:
        return False
    first = c[keys[0]].dt
    start = first if isinstance(first, dt.datetime) else dt.datetime.combine(first, dt.time())
    # ponytail: COUNT restarts from each new date; fine for open-ended repeats.
    nxt = rrulestr(c["RRULE"].to_ical().decode(), dtstart=start).after(start)
    if nxt is None:
        return False
    for k in keys:
        moved = c.pop(k).dt + (nxt - start)
        c.add(k, moved)
    return True


FIELDS = {"summary": "SUMMARY", "note": "DESCRIPTION", "location": "LOCATION",
          "due": "DUE", "start": "DTSTART", "end": "DTEND", "priority": "PRIORITY",
          "tags": "CATEGORIES"}


def setfield(c, key, value):
    prop = FIELDS.get(key) or die(f"unknown field {key}; one of {', '.join(FIELDS)}")
    c.pop(prop, None)
    if value == "":
        return
    if key in ("due", "start", "end"):
        c.add(prop, when(value))
    elif key == "priority":
        c.add(prop, int(value))
    elif key == "tags":
        c.add(prop, value.split(","))
    else:
        c.add(prop, value)


def main():
    p = argparse.ArgumentParser(prog="dav", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("lists", help="all lists and calendars")
    s = sub.add_parser("todos", help="open tasks, by due date")
    s.add_argument("list", nargs="*", help="list ids or names (default: all)")
    s.add_argument("--all", action="store_true", help="include completed")
    s = sub.add_parser("events", help="events in a range, repeats expanded")
    s.add_argument("list", nargs="*")
    s.add_argument("--from", dest="start", help="YYYY-MM-DD[THH:MM] (default: today)")
    s.add_argument("--to", dest="end", help="default: 7 days after --from")
    for name in ("add-todo", "add-event"):
        s = sub.add_parser(name)
        s.add_argument("list")
        s.add_argument("summary")
        if name == "add-event":
            s.add_argument("start", help="YYYY-MM-DD (all day) or YYYY-MM-DDTHH:MM[+offset]")
            s.add_argument("end", nargs="?", help="default: start + 1 hour, or + 1 day")
            s.add_argument("--location")
        else:
            s.add_argument("--due")
            s.add_argument("--priority", type=int, help="1 high, 5 medium, 9 low")
            s.add_argument("--parent", help="uid of the parent task (subtask)")
        s.add_argument("--note")
        s.add_argument("--tag", action="append", default=[])
    s = sub.add_parser("set", help="change fields: KEY=VALUE, empty VALUE removes")
    s.add_argument("uid")
    s.add_argument("changes", nargs="+", metavar="KEY=VALUE", help=", ".join(FIELDS))
    for name in ("done", "undone", "show", "delete"):
        sub.add_parser(name).add_argument("uid")
    s = sub.add_parser("put", help="create or replace an item from iCalendar on stdin")
    s.add_argument("list")
    s = sub.add_parser("new-list")
    s.add_argument("name")
    s.add_argument("--events", action="store_true", help="a calendar, not a task list")
    a = p.parse_args()

    client, cfg = connect()
    try:
        run(a, client, cfg)
    except error.AuthorizationError:
        die("login refused; check the password in the config")
    except error.DAVError as e:
        die(str(e))
    except OSError as e:
        die(f"can't reach {cfg['url']} ({type(e).__name__}); on the Mac, is Tailscale on?")


def run(a, client, cfg):
    cals = calendars(client, cfg)
    if a.cmd == "lists":
        for cal in cals:
            out({"list": list_id(cal), "name": cal.get_display_name(),
                 "kinds": cal.get_supported_components()})
    elif a.cmd in ("todos", "events"):
        chosen = [resolve(cals, n) for n in a.list] or cals
        found = []
        for cal in chosen:
            if a.cmd == "todos":
                objs = cal.search(todo=True, include_completed=a.all)
            else:
                start = when(a.start) if a.start else dt.date.today()
                start = start if isinstance(start, dt.datetime) else dt.datetime.combine(start, dt.time()).astimezone(dt.timezone.utc)
                end = when(a.end) if a.end else start + dt.timedelta(days=7)
                end = end if isinstance(end, dt.datetime) else dt.datetime.combine(end, dt.time()).astimezone(dt.timezone.utc)
                objs = cal.search(event=True, start=start, end=end, expand=True)
            found += [item(o, list_id(cal)) for o in objs]
        key = "due" if a.cmd == "todos" else "dtstart"
        for d in sorted(found, key=lambda d: (key not in d, d.get(key, "")[:19], d.get("priority", 10))):
            out(d)
    elif a.cmd in ("add-todo", "add-event"):
        cal = resolve(cals, a.list)
        props = {"summary": a.summary}
        if a.note:
            props["description"] = a.note
        if a.tag:
            props["categories"] = a.tag
        if a.cmd == "add-todo":
            if a.due:
                props["due"] = when(a.due)
            if a.priority:
                props["priority"] = a.priority
            if a.parent:
                props["related_to"] = a.parent
            obj = cal.add_todo(**props)
        else:
            start = when(a.start)
            props["dtstart"] = start
            props["dtend"] = when(a.end) if a.end else start + (
                dt.timedelta(hours=1) if isinstance(start, dt.datetime) else dt.timedelta(days=1))
            if a.location:
                props["location"] = a.location
            obj = cal.add_event(**props)
        out(item(obj, list_id(cal)))
    elif a.cmd == "set":
        obj = find(cals, a.uid)
        for change in a.changes:
            key, eq, value = change.partition("=")
            if not eq:
                die(f"{change!r} is not KEY=VALUE")
            setfield(obj.icalendar_component, key, value)
        obj.save()
        out(item(obj, list_id(obj.parent)))
    elif a.cmd in ("done", "undone"):
        obj = find(cals, a.uid)
        c = obj.icalendar_component
        if a.cmd == "undone":
            obj.uncomplete()
        elif "RRULE" in c and advance(c):
            obj.save()
        else:
            obj.complete()
        out(item(obj, list_id(obj.parent)))
    elif a.cmd == "show":
        print(find(cals, a.uid).data)
    elif a.cmd == "delete":
        obj = find(cals, a.uid)
        d = item(obj, list_id(obj.parent))
        obj.delete()
        out(d | {"deleted": True})
    elif a.cmd == "put":
        cal = resolve(cals, a.list)
        ical = sys.stdin.read()
        kind = caldav.Todo if "BEGIN:VTODO" in ical else caldav.Event
        out(item(cal.add_object(kind, ical=ical), list_id(cal)))
    elif a.cmd == "new-list":
        home = caldav.CalendarSet(client, url=cfg["url"].rstrip("/") + f"/{cfg['home']}/")
        cal = home.make_calendar(name=a.name, supported_calendar_component_set=[
            "VEVENT" if a.events else "VTODO"])
        out({"list": list_id(cal), "name": a.name})


if __name__ == "__main__":
    main()
