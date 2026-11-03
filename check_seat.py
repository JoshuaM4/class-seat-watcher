#!/usr/bin/env python3
"""Watch one CUNY Global Search class and raise an alert when a seat opens.

Built to run on a GitHub Actions schedule. Standard library only; it uses the
`gh` CLI (preinstalled on GitHub's runners) to open and close alert issues.

How it reads the page: Global Search only shows a class's details to a browser
session that has already chosen a college and a term. So every run (1) opens the
search page to get a session, (2) submits the college + term form, and
(3) opens the class link. It then reads "Status" and "Available Seats".

Alerts (only when a seat is open):
  * a GitHub issue that @-mentions the repo owner  -> GitHub email / mobile push
  * an optional push through ntfy.sh if the NTFY_TOPIC secret is set
Failed checks never alert; they show up as a warning in the run log.
"""

import base64
import html as htmllib
import http.cookiejar
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

# --- What to watch (edit these to watch a different class) -------------------
COLLEGE_NAME = "City College"
COLLEGE_CODE = "CTY01"        # value of the college's checkbox on the search page
TERM_CODE = "1272"            # 1272 = Spring 2027
SESSION_CODE = "1"            # Regular Academic Session
CLASS_NUMBER = "27908"
EXPECT_COURSE = "ECO 43400"   # sanity check that the page is the right class
LABEL = "ECO 43400-001 (class 27908)"
# -----------------------------------------------------------------------------

BASE = "https://globalsearch.cuny.edu/CFGlobalSearchTool/"
CONTROLLER = BASE + "CFSearchToolController"
USER_AGENT = "Mozilla/5.0 (compatible; class-seat-watcher/1.0; personal use, one class)"
ALERT_LABEL = "seat-open"
TEST_LABEL = "seat-watcher-test"
REMIND_EVERY_MIN = 30  # while a seat stays open, remind about this often
REQUEST_TIMEOUT = 20   # seconds per web request
CHECK_DEADLINE = 180   # seconds; stop retrying after this so the run never times out


class CheckError(Exception):
    """The class page could not be fetched or understood."""


# ----------------------------------------------------------------------------
# Reading the page
# ----------------------------------------------------------------------------
def class_url():
    parts = [
        ("class_number_searched", CLASS_NUMBER),
        ("session_searched", SESSION_CODE),
        ("term_searched", TERM_CODE),
        ("inst_searched", COLLEGE_NAME),
    ]
    query = "&".join(f"{k}={base64.b64encode(v.encode()).decode()}" for k, v in parts)
    return f"{CONTROLLER}?{query}"


def fetch_once():
    """One full pass: session -> choose college and term -> class page (HTML)."""
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    search_page = BASE + "search.jsp"

    def call(url, form=None, referer=None):
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            headers["Origin"] = "https://globalsearch.cuny.edu"
        if referer:
            headers["Referer"] = referer
        request = urllib.request.Request(url, data=data, headers=headers)
        with opener.open(request, timeout=REQUEST_TIMEOUT) as response:
            return response.read().decode("utf-8", errors="replace")

    call(search_page)
    call(
        CONTROLLER,
        {
            "selectedInstName": "",
            "inst_selection": COLLEGE_CODE,
            "selectedTermName": "",
            "term_value": TERM_CODE,
            "next_btn": "Next",
        },
        referer=search_page,
    )
    return call(class_url(), referer=CONTROLLER)


def _text(raw_html):
    """Visible text of an HTML fragment, whitespace collapsed."""
    no_tags = re.sub(r"<[^>]+>", " ", raw_html)
    return re.sub(r"\s+", " ", htmllib.unescape(no_tags).replace("\xa0", " ")).strip()


def parse_details(raw_html):
    """Read the numbers off a class details page.

    The status icon's alt text says "Open" even for closed classes, so only the
    visible status text and the seat count are used.
    """
    if "Class Details" not in raw_html or "Available Seats" not in raw_html:
        raise CheckError(
            "the class page did not come back (got the search form or an error page instead)"
        )
    text = _text(raw_html[raw_html.index("Class Details"):])
    found = re.search(r"Status (.+?) Class Number (\d+)", text)
    if not found:
        raise CheckError("could not find Status and Class Number on the page")
    status, number = found.group(1).strip(), found.group(2)
    if number != CLASS_NUMBER:
        raise CheckError(f"the page is for class {number}, expected {CLASS_NUMBER}")
    if EXPECT_COURSE not in _text(raw_html):
        raise CheckError(f"the page does not mention {EXPECT_COURSE}")
    seats = re.search(r"Available Seats (-?\d+)", text)
    if not seats:
        raise CheckError("could not find Available Seats on the page")
    capacity = re.search(r"Wait List Capacity (\d+) (\d+)", text)
    totals = re.search(r"Wait List Total (\d+) (\d+)", text)
    return {
        "status": status,
        "available": int(seats.group(1)),
        "capacity": int(capacity.group(1)) if capacity else None,
        "enrolled": int(totals.group(1)) if totals else None,
        "waitlist_capacity": int(capacity.group(2)) if capacity else None,
        "waitlist_total": int(totals.group(2)) if totals else None,
    }


def classify(info):
    """'open' if a seat looks available, otherwise 'closed'."""
    if info["status"].strip().lower() == "open" or info["available"] > 0:
        return "open"
    return "closed"


def check(attempts=3, pause=10):
    """Fetch and parse, retrying a couple of times. Raises CheckError."""
    last = CheckError("no attempt was made")
    deadline = time.monotonic() + CHECK_DEADLINE
    for attempt in range(attempts):
        if attempt and time.monotonic() > deadline:
            break
        try:
            return parse_details(fetch_once())
        except urllib.error.HTTPError as exc:
            hint = " (CUNY may be blocking this server)" if exc.code in (401, 403, 429) else ""
            last = CheckError(f"CUNY answered HTTP {exc.code}{hint}")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = CheckError(f"network error: {exc}")
        except CheckError as exc:
            last = exc
        if attempt < attempts - 1:
            time.sleep(pause)
    raise last


# ----------------------------------------------------------------------------
# Deciding what to do
# ----------------------------------------------------------------------------
def plan_actions(state, open_issue, now_minute, test=False):
    """Pure decision logic.

    state:       'open' | 'closed' | 'error'
    open_issue:  number of the currently open alert issue, or None
    now_minute:  minute of the hour (UTC), used to space out reminders
    """
    if test:
        return ["test_alert"]
    if state == "open":
        if open_issue is None:
            return ["create_alert", "push_new"]
        if now_minute % REMIND_EVERY_MIN < 10:
            return ["comment_alert", "push_reminder"]
        return []
    if state == "closed" and open_issue is not None:
        return ["close_alert"]
    return []


# ----------------------------------------------------------------------------
# Alerts
# ----------------------------------------------------------------------------
def gh(*args):
    result = subprocess.run(["gh", *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:2])} failed: {result.stderr.strip()}")
    return result.stdout


def find_open_issue():
    out = gh("issue", "list", "--label", ALERT_LABEL, "--state", "open",
             "--json", "number", "--limit", "1")
    items = json.loads(out or "[]")
    return items[0]["number"] if items else None


def ensure_label(name, color, description):
    gh("label", "create", name, "--color", color, "--description", description, "--force")


def describe(info):
    cap = info["capacity"] if info["capacity"] is not None else "?"
    return f"Status {info['status']}, {info['available']} of {cap} seats available"


def mention():
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER", "")
    return f"@{owner} " if owner else ""


def push(title, message, priority="urgent", tags="rotating_light"):
    """Optional phone push through ntfy.sh. Does nothing without NTFY_TOPIC."""
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        return False
    request = urllib.request.Request(
        "https://ntfy.sh/" + urllib.parse.quote(topic),
        data=message.encode(),
        headers={"Title": title, "Priority": priority, "Tags": tags},
        method="POST",
    )
    try:
        urllib.request.urlopen(request, timeout=20).read()
        return True
    except Exception as exc:  # a failed push must never stop the GitHub alert
        print(f"::warning::ntfy push failed: {exc}")
        return False


def execute(actions, info, issue_number):
    """Carry out the planned actions. A failed `gh` call raises RuntimeError."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    body = (
        f"{mention()}A seat looks open in {LABEL}.\n\n"
        f"- {describe(info)}\n- Seen at: {now}\n\n"
        "Enroll in CUNYfirst right away; freed seats go fast.\n\n"
        "_Automated by the seat-watcher workflow. This issue closes itself when "
        "the class is full again._"
    ) if info else ""
    for action in actions:
        if action == "create_alert":
            ensure_label(ALERT_LABEL, "D93F0B", "A seat is open")
            url = gh("issue", "create", "--title", f"SEAT OPEN: {LABEL}",
                     "--body", body, "--label", ALERT_LABEL).strip()
            print(f"Created alert issue: {url}")
        elif action == "comment_alert":
            gh("issue", "comment", str(issue_number), "--body",
               f"{mention()}Still open as of {now}: {describe(info)}.")
        elif action == "close_alert":
            gh("issue", "close", str(issue_number), "--comment",
               f"The class shows {describe(info)} now, so closing this alert.")
        elif action == "push_new":
            push("SEAT OPEN",
                 f"{LABEL} now shows {describe(info)}. Enroll in CUNYfirst right away.")
        elif action == "push_reminder":
            push("SEAT STILL OPEN",
                 f"{LABEL}: {describe(info)}. Enroll in CUNYfirst right away.")
        elif action == "test_alert":
            ensure_label(TEST_LABEL, "0E8A16", "Alert test; closes immediately")
            url = gh("issue", "create", "--title", f"TEST (no seat is open): alert check for {LABEL}",
                     "--body", f"{mention()}This is only a test of the seat watcher's alerts. "
                               "No seat is open and nothing needs doing.",
                     "--label", TEST_LABEL).strip()
            number = url.rstrip("/").split("/")[-1]
            gh("issue", "close", number, "--comment", "Test finished.")
            push("TEST: seat watcher", "Alert check only. No seat is open.",
                 priority="default", tags="white_check_mark")
            print(f"Created and closed test issue: {url}")


# ----------------------------------------------------------------------------
# Entry point
# ----------------------------------------------------------------------------
def write_summary(lines):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")


def main():
    test = os.environ.get("TEST_ALERT", "").strip().lower() == "true"
    now = datetime.now(timezone.utc)
    info = None
    try:
        info = check()
        state = classify(info)
        if info["status"].strip().lower() not in ("open", "closed", "wait list"):
            print(f"::warning::Unrecognised status text: {info['status']!r}")
        print(f"{LABEL}: {state.upper()} - {describe(info)}")
        write_summary([f"### Seat check: {LABEL}",
                       f"- {now:%Y-%m-%d %H:%M} UTC: **{state.upper()}** - {describe(info)}"])
    except CheckError as exc:
        state = "error"
        print(f"::warning::Could not check {LABEL}: {exc}")
        write_summary([f"### Seat check: {LABEL}",
                       f"- {now:%Y-%m-%d %H:%M} UTC: could not check - {exc}"])

    try:
        issue_number = find_open_issue() if not test else None
    except Exception as exc:
        print(f"::warning::Could not look up the alert issue: {exc}")
        issue_number = None
    actions = plan_actions(state, issue_number, now.minute, test)
    if not actions:
        return 0
    try:
        execute(actions, info, issue_number)
    except Exception as exc:
        # If a seat is open (or this is a test) and the alert could not be
        # created, fail the run so GitHub's "workflow failed" email acts as a
        # last-resort alert. Any other failure is only logged.
        print(f"::error::Alert failed: {exc}")
        return 1 if state == "open" or test else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
