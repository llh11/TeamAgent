"""Summarize recorded work within one team. Member IDs are shared across its projects."""
import time

import store


PROJECT_ACTIVITY = """
SELECT member, date(ts, 'unixepoch', '+8 hours') AS day, MAX(ts) AS last_activity,
       SUM(kind='agent_done') AS agent_done, SUM(kind='human_done') AS human_done,
       SUM(kind='paper_done') AS paper_done, SUM(kind='push') AS pushes
FROM (
  SELECT assignee AS member, finished_at AS ts, 'agent_done' AS kind FROM tasks WHERE status='done'
  UNION ALL
  SELECT s.member_id, t.finished, 'human_done'
    FROM human_tasks t JOIN human_submissions s ON s.id=(
      SELECT MAX(id) FROM human_submissions WHERE task_id=t.id AND state='approved')
    WHERE t.status='approved'
  UNION ALL
  SELECT owner, finished, 'paper_done' FROM paper_sections WHERE status='done'
  UNION ALL
  SELECT member_id, ts, CASE WHEN kind='push' THEN 'push' ELSE 'task' END
    FROM events WHERE kind='push' OR (task_id IS NOT NULL AND kind IN ('start','doing','review','done','blocked','note'))
  UNION ALL
  SELECT member_id, ts, 'submit' FROM human_submissions
  UNION ALL
  SELECT reviewer, ts, 'review' FROM human_reviews
  UNION ALL
  SELECT author, ts, 'writing' FROM paper_revisions WHERE origin NOT IN ('ai','agent')
  UNION ALL
  SELECT member_id, created, 'comment' FROM paper_comments
  ) AS activity WHERE ts BETWEEN ? AND ? AND member IS NOT NULL
  GROUP BY member, day
"""

PROJECT_BACKLOG = """
SELECT member, COUNT(*) AS pending, SUM(overdue) AS overdue FROM (
  SELECT assignee AS member, 0 AS overdue FROM tasks WHERE status IN ('todo','doing','review','blocked')
  UNION ALL
  SELECT assignee, CASE WHEN due_ts>0 AND due_ts<? THEN 1 ELSE 0 END FROM human_tasks
    WHERE status NOT IN ('approved','rejected','cancelled')
) AS pending_rows GROUP BY member
"""


def summarize(projects, days, owner):
    now = time.time()
    with store.project_scope('default'):
        members = store.rows("SELECT id,name,role FROM members WHERE role IN ('admin','member') ORDER BY id")
    totals = {}
    active_days = {}
    for member in members:
        mid = member['id']
        totals[mid] = dict(member, owner=mid == owner, agent_done=0, human_done=0, paper_done=0, pushes=0,
                           pending=0, overdue=0, last_activity=None)
        active_days[mid] = set()
    for project in projects:
        with store.project_scope(project['id']):
            activity = store.rows(PROJECT_ACTIVITY, (now - days * 86400, now))
            backlog = store.rows(PROJECT_BACKLOG, (now,))
        for row in activity:
            mid = row['member']
            if mid in totals:
                active_days[mid].add(row['day'])
                member = totals[mid]
                for metric in ('agent_done', 'human_done', 'paper_done', 'pushes'):
                    member[metric] += row[metric]
                member['last_activity'] = max(member['last_activity'] or 0, row['last_activity'])
        for row in backlog:
            if row['member'] in totals:
                member = totals[row['member']]
                member['pending'] += row['pending']
                member['overdue'] += row['overdue']
    return [dict(row, active_days=len(active_days[mid])) for mid, row in totals.items()]
