"""Tests for check_seat.py, using markup copied from the real Global Search page.

Run from the project folder:  python3 -m unittest discover -s tests -v
"""
import http.server
import os
import sys
import threading
import unittest
import urllib.parse
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import check_seat  # noqa: E402


def details_html(status="Closed", img="status_closed.gif", alt="Open", number="27908",
                 capacity=20, enrolled=20, available=0, course="ECO 43400 - 001 Special Topics in Entrepreneurship"):
    """A class details page laid out like the real one (alt text is always "Open")."""
    return f"""<html><head><title>Global Class Search - Details</title></head><body>
<b>{course}</b><br>City College | 2027 Spring Term | Lecture
<b>Class Details</b>

<table border="0" style="border-style:none">
<tbody>
	<tr>
	<td valign="top" align="left">
	<div><table cellpadding="1" cellspacing="1" >
	<tbody><tr><td>
	<table border="0" cellpadding="1" cellspacing="1" style="border-style:none">
	<tbody>
	<tr>
	<td rowspan="2" valign="top" align="left">Status
	</td>
	</tr>
	<tr>
	<td rowspan="1" valign="top" align="left">
			<!-- Begin HTML Area Name Undisclosed -->
			<img src="images/{img}" alt="{alt}" title = "{status}" align="left">&nbsp;&nbsp;{status}
			<!-- End HTML Area -->
	</td>
	</tr>
	<tr>
	<td rowspan="2" valign="top" align="left">Class Number
	</td>
	</tr>
	<tr>
	<td rowspan="1" valign="top" align="left">
	{number}
	</td>
	</tr>
	<tr>
	<td rowspan="2" valign="top" align="left">Session
	</td>
	</tr>
	<tr><td>Regular Academic Session</td></tr>
	</tbody></table></td></tr></tbody></table></div></td></tr></tbody></table>

<b>Class Availability</b>
<table>
	<tr>
	<td height="1pt"></td>
	<td rowspan="2" valign="top" align="left">
	<label for="none">Class Capacity</label>
	</td>
	<td colspan="5"></td>
	<td colspan="2" rowspan="2" valign="top" align="left">
	<label for="none">Wait List Capacity</label>
	</td>
	<td colspan="2"></td>
	</tr>
	<tr>
	<td height="15pt"></td>
	<td colspan="4" valign="top" align="right">
	<span>{capacity}</span>
	</td>
	<td rowspan="5"></td>
	<td rowspan="2" valign="top" align="right">
	<span>0</span>
	</td>
	<td rowspan="5"></td>
	</tr>
	<tr>
	<td height="1pt"></td>
	<td colspan="3" rowspan="2" valign="top" align="left">
	<label for="none">Enrollment Total</label>
	</td>
	<td colspan="2"></td>
	<td rowspan="4" valign="top" align="left">
	<label for="none">Wait List Total</label>
	</td>
	<td></td>
	</tr>
	<tr>
	<td height="15pt"></td>
	<td colspan="2" rowspan="2" valign="top" align="right">
	<span>{enrolled}</span>
	</td>
	<td colspan="2" rowspan="3" valign="top" align="right">
	<span>0</span>
	</td>
	</tr>
	<tr>
	<td height="1pt"></td>
	<td colspan="2" rowspan="2" valign="top" align="left">
	<label for="none">Available Seats</label>
	</td>
	<td></td>
	</tr>
	<tr>
	<td height="16pt"></td>
	<td colspan="2" valign="top" align="right">
	<div><span>{available}</span>
	</div></td>
	<td></td>
	</tr>
	</tbody>
</table>

<br><b>Description</b>
<table border="0"><tr><td align="left">This course provides real world, hands-on learning.</td></tr></table>
</body></html>"""


GENERIC_FORM = "<html><head><title>Global Class Search</title></head><body><h2>Search for Classes</h2>Institution Term</body></html>"
CRITERIA = "<html><head><title>Global Search Class - Criteria</title></head><body>Select at least 2 search criteria.</body></html>"


class ParseTests(unittest.TestCase):
    def test_class_url_matches_the_known_working_link(self):
        self.assertEqual(
            check_seat.class_url(),
            "https://globalsearch.cuny.edu/CFGlobalSearchTool/CFSearchToolController"
            "?class_number_searched=Mjc5MDg=&session_searched=MQ==&term_searched=MTI3Mg=="
            "&inst_searched=Q2l0eSBDb2xsZWdl",
        )

    def test_closed_page_even_though_icon_alt_says_open(self):
        info = check_seat.parse_details(details_html())
        self.assertEqual(info["status"], "Closed")
        self.assertEqual((info["available"], info["capacity"], info["enrolled"]), (0, 20, 20))
        self.assertEqual((info["waitlist_capacity"], info["waitlist_total"]), (0, 0))
        self.assertEqual(check_seat.classify(info), "closed")

    def test_open_page(self):
        info = check_seat.parse_details(
            details_html(status="Open", img="status_open.gif", enrolled=18, available=2))
        self.assertEqual(info["status"], "Open")
        self.assertEqual(info["available"], 2)
        self.assertEqual(check_seat.classify(info), "open")

    def test_closed_label_but_seats_available_counts_as_open(self):
        info = check_seat.parse_details(details_html(available=1, enrolled=19))
        self.assertEqual(check_seat.classify(info), "open")

    def test_open_label_with_zero_seats_counts_as_open(self):
        info = check_seat.parse_details(details_html(status="Open", img="status_open.gif"))
        self.assertEqual(check_seat.classify(info), "open")

    def test_wait_list_with_zero_seats_is_not_a_seat(self):
        info = check_seat.parse_details(details_html(status="Wait List", img="status_waitlist.gif"))
        self.assertEqual(info["status"], "Wait List")
        self.assertEqual(check_seat.classify(info), "closed")

    def test_generic_search_form_is_an_error_not_a_result(self):
        with self.assertRaises(check_seat.CheckError):
            check_seat.parse_details(GENERIC_FORM)

    def test_wrong_class_number_is_an_error(self):
        with self.assertRaises(check_seat.CheckError):
            check_seat.parse_details(details_html(number="11111"))

    def test_wrong_course_is_an_error(self):
        with self.assertRaises(check_seat.CheckError):
            check_seat.parse_details(details_html(course="BIO 10100 - Biology"))

    def test_missing_seat_count_is_an_error(self):
        broken = details_html().replace("Available Seats", "Seats Left")
        with self.assertRaises(check_seat.CheckError):
            check_seat.parse_details(broken)


class PlanTests(unittest.TestCase):
    def test_new_open_seat_creates_alert_and_push(self):
        self.assertEqual(check_seat.plan_actions("open", None, 3), ["create_alert", "push_new"])
        self.assertEqual(check_seat.plan_actions("open", None, 47), ["create_alert", "push_new"])

    def test_reminders_only_every_half_hour(self):
        for minute in (3, 33):
            self.assertEqual(check_seat.plan_actions("open", 7, minute), ["comment_alert", "push_reminder"])
        for minute in (13, 23, 43, 53):
            self.assertEqual(check_seat.plan_actions("open", 7, minute), [])

    def test_closing_again_closes_the_issue(self):
        self.assertEqual(check_seat.plan_actions("closed", 7, 13), ["close_alert"])

    def test_closed_and_no_issue_does_nothing(self):
        self.assertEqual(check_seat.plan_actions("closed", None, 13), [])

    def test_errors_never_alert_or_touch_the_issue(self):
        self.assertEqual(check_seat.plan_actions("error", None, 3), [])
        self.assertEqual(check_seat.plan_actions("error", 7, 3), [])

    def test_test_mode_only_sends_the_test(self):
        self.assertEqual(check_seat.plan_actions("closed", None, 3, test=True), ["test_alert"])
        self.assertEqual(check_seat.plan_actions("error", None, 3, test=True), ["test_alert"])


class FakeCuny(http.server.BaseHTTPRequestHandler):
    """Behaves like Global Search: details only after a session picked college + term."""
    sessions = {}
    seen = []

    def log_message(self, *args):
        pass

    def _sid(self):
        for part in self.headers.get("Cookie", "").split(";"):
            if part.strip().startswith("JSESSIONID="):
                return part.strip().split("=", 1)[1]
        return None

    def _send(self, body, new_sid=None):
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html;charset=UTF-8")
        if new_sid:
            self.send_header("Set-Cookie", f"JSESSIONID={new_sid}; Path=/; HttpOnly")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        sid = self._sid()
        FakeCuny.seen.append(("GET", self.path, self.headers.get("Referer")))
        if self.path.endswith("search.jsp"):
            sid = sid or f"s{len(FakeCuny.sessions) + 1}"
            FakeCuny.sessions.setdefault(sid, {})
            return self._send(GENERIC_FORM, new_sid=sid)
        wanted = "class_number_searched=Mjc5MDg="
        if wanted in self.path and FakeCuny.sessions.get(sid, {}).get("picked") == ("CTY01", "1272"):
            return self._send(details_html())
        return self._send(GENERIC_FORM)

    def do_POST(self):
        sid = self._sid()
        length = int(self.headers.get("Content-Length", 0))
        form = urllib.parse.parse_qs(self.rfile.read(length).decode())
        FakeCuny.seen.append(("POST", self.path, self.headers.get("Referer")))
        new_sid = None
        if not sid:
            sid = new_sid = f"s{len(FakeCuny.sessions) + 1}"
        FakeCuny.sessions.setdefault(sid, {})["picked"] = (
            form.get("inst_selection", [""])[0], form.get("term_value", [""])[0])
        self._send(CRITERIA, new_sid=new_sid)


class EndToEndWithFakeServer(unittest.TestCase):
    def setUp(self):
        FakeCuny.sessions = {}
        FakeCuny.seen = []
        self.server = http.server.HTTPServer(("127.0.0.1", 0), FakeCuny)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{self.server.server_port}/CFGlobalSearchTool/"
        self.patches = [
            mock.patch.object(check_seat, "BASE", base),
            mock.patch.object(check_seat, "CONTROLLER", base + "CFSearchToolController"),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.server.shutdown()

    def test_cold_session_flow_reads_the_class(self):
        info = check_seat.check(attempts=1)
        self.assertEqual((info["status"], info["available"], info["capacity"]), ("Closed", 0, 20))
        methods = [m for m, _, _ in FakeCuny.seen]
        self.assertEqual(methods, ["GET", "POST", "GET"])
        self.assertTrue(FakeCuny.seen[1][2].endswith("search.jsp"))

    def test_direct_link_alone_fails_like_the_original_bug(self):
        # Skip the college/term step: the server answers with the search form.
        import urllib.request
        page = urllib.request.urlopen(check_seat.class_url()).read().decode()
        with self.assertRaises(check_seat.CheckError):
            check_seat.parse_details(page)


class AlertTests(unittest.TestCase):
    def setUp(self):
        self.calls = []

        def fake_gh(*args):
            self.calls.append(args)
            if args[:2] == ("issue", "create"):
                return "https://github.com/owner/repo/issues/12\n"
            return ""

        patcher = mock.patch.object(check_seat, "gh", fake_gh)
        patcher.start()
        self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, {"GITHUB_REPOSITORY_OWNER": "someone"}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("NTFY_TOPIC", None)
        self.info = {"status": "Open", "available": 2, "capacity": 20, "enrolled": 18}

    def test_create_alert_makes_label_then_issue_that_mentions_owner(self):
        check_seat.execute(["create_alert"], self.info, None)
        self.assertEqual(self.calls[0][:3], ("label", "create", "seat-open"))
        create = self.calls[1]
        self.assertEqual(create[:2], ("issue", "create"))
        self.assertIn("SEAT OPEN: ECO 43400-001 (class 27908)", create)
        body = create[create.index("--body") + 1]
        self.assertIn("@someone", body)
        self.assertIn("2 of 20 seats available", body)

    def test_comment_and_close_use_the_issue_number(self):
        check_seat.execute(["comment_alert"], self.info, 12)
        check_seat.execute(["close_alert"], {"status": "Closed", "available": 0, "capacity": 20, "enrolled": 20}, 12)
        self.assertEqual(self.calls[0][:3], ("issue", "comment", "12"))
        self.assertEqual(self.calls[1][:3], ("issue", "close", "12"))

    def test_test_alert_creates_then_closes_the_issue(self):
        check_seat.execute(["test_alert"], None, None)
        self.assertEqual(self.calls[1][:2], ("issue", "create"))
        self.assertIn("TEST", self.calls[1][3])
        self.assertEqual(self.calls[2][:3], ("issue", "close", "12"))

    def test_push_is_skipped_without_a_topic(self):
        self.assertFalse(check_seat.push("t", "m"))

    def test_push_posts_to_ntfy_with_ascii_headers(self):
        captured = {}

        class Resp:
            def read(self):
                return b""

        def fake_urlopen(request, timeout=0):
            captured["url"] = request.full_url
            captured["headers"] = dict(request.header_items())
            captured["data"] = request.data
            return Resp()

        with mock.patch.dict(os.environ, {"NTFY_TOPIC": "my-secret topic"}), \
                mock.patch.object(check_seat.urllib.request, "urlopen", fake_urlopen):
            self.assertTrue(check_seat.push("SEAT OPEN", "hello"))
        self.assertEqual(captured["url"], "https://ntfy.sh/my-secret%20topic")
        self.assertEqual(captured["data"], b"hello")
        for value in captured["headers"].values():
            value.encode("ascii")

    def test_push_failure_is_swallowed(self):
        with mock.patch.dict(os.environ, {"NTFY_TOPIC": "x"}), \
                mock.patch.object(check_seat.urllib.request, "urlopen", side_effect=OSError("down")):
            self.assertFalse(check_seat.push("t", "m"))


class MainFlowTests(unittest.TestCase):
    def run_main(self, info=None, error=None, issue=None, execute_error=None, test=False):
        env = {"TEST_ALERT": "true" if test else ""}
        executed = []

        def fake_check():
            if error:
                raise check_seat.CheckError(error)
            return info

        def fake_execute(actions, i, n):
            executed.append(actions)
            if execute_error:
                raise RuntimeError(execute_error)

        with mock.patch.dict(os.environ, env), \
                mock.patch.object(check_seat, "check", fake_check), \
                mock.patch.object(check_seat, "find_open_issue", lambda: issue), \
                mock.patch.object(check_seat, "execute", fake_execute):
            code = check_seat.main()
        return code, executed

    closed = {"status": "Closed", "available": 0, "capacity": 20, "enrolled": 20}
    opened = {"status": "Open", "available": 1, "capacity": 20, "enrolled": 19}

    def test_closed_is_quiet(self):
        self.assertEqual(self.run_main(info=self.closed), (0, []))

    def test_failed_check_is_quiet_and_does_not_fail_the_run(self):
        self.assertEqual(self.run_main(error="blocked"), (0, []))

    def test_open_seat_creates_alert(self):
        code, executed = self.run_main(info=self.opened)
        self.assertEqual(code, 0)
        self.assertEqual(executed, [["create_alert", "push_new"]])

    def test_alert_failure_on_open_seat_fails_the_run(self):
        code, _ = self.run_main(info=self.opened, execute_error="no permission")
        self.assertEqual(code, 1)

    def test_closing_failure_does_not_fail_the_run(self):
        code, _ = self.run_main(info=self.closed, issue=5, execute_error="oops")
        self.assertEqual(code, 0)

    def test_test_mode_runs_the_test_alert_even_when_closed(self):
        code, executed = self.run_main(info=self.closed, test=True)
        self.assertEqual((code, executed), (0, [["test_alert"]]))


if __name__ == "__main__":
    unittest.main()
