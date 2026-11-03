# class-seat-watcher

Watches one CUNY Global Search class (ECO 43400-001, City College, Spring 2027, class number 27908) every 10 minutes and alerts when a seat opens.

## How it works

- A GitHub Actions workflow (`.github/workflows/seat-check.yml`) runs `check_seat.py` on a schedule.
- The script opens CUNY Global Search, picks the college and term, opens the class page and reads Status and Available Seats. (Global Search only shows a class page to a session that has already chosen a college and term, which is why it takes three requests.)
- If a seat is open it opens a GitHub issue that @-mentions the repository owner, so GitHub emails them and pushes to the GitHub mobile app. While the seat stays open it adds a reminder comment about every 30 minutes, and the issue closes itself when the class is full again.
- A check that fails (CUNY down, page changed) never alerts. It shows up as a warning in that run's log.
- A second workflow (`.github/workflows/keepalive.yml`) stops GitHub from switching the schedule off for inactivity (see Limits).

## Optional phone push (ntfy)

1. Install the free ntfy app and subscribe to a long, random topic name.
2. In this repository, go to Settings, Secrets and variables, Actions, and add a repository secret named `NTFY_TOPIC` with that topic name.

Open-seat alerts then also arrive as a loud push. Without the secret, only the GitHub issue alert is used.

## Test it

Actions, Seat watcher, Run workflow. Leave `test_alert` off to just check the class (the run summary shows the status and seat count). Turn it on to send a clearly labelled test alert.

## Stop it

Actions, Seat watcher, the three-dot menu, Disable workflow. Do the same for Keepalive, or it will keep making a small commit every few weeks.

## Watch a different class

Edit the constants at the top of `check_seat.py` (college code, term code, class number, course name).

## Limits

- GitHub can delay scheduled runs when it is busy.
- GitHub turns off scheduled workflows in a public repository after 60 days with no repository activity. Keepalive runs every Monday and, if the last commit is 21 or more days old, commits a small marker file (`.github/keepalive.txt`). If runs ever stop appearing in the Actions tab, open Seat watcher there and click Enable workflow.
- If you make the repository private, change the cron line in the workflow to every 30 minutes to stay inside the free Actions minutes. The 60-day rule only applies to public repositories, so Keepalive is not needed there.

## Tests

`python3 -m unittest discover -s tests -v`
