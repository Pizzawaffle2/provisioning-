# Operator guide

This guide is for the people who create onboarding and offboarding
requests. It assumes no knowledge of Helix's API or of the code. It
walks through every screen in the order you meet it.

## Before you start

- You reach the application through the organization's internal
  sign-in. Your login name appears at the top right of every page.
  If it does not, you can still preview requests, but you cannot
  execute them in live mode.
- Look at the top right badge and the coloured bar under the header
  **every time** before confirming anything:
  - **Offline · Simulation** (blue): executions use a built-in simulator.
    Nothing is written to Helix. Use it to practise and to check a
    request before the real thing.
  - **Live · Production Helix** (red): executions create real Change
    Requests and real tasks that other teams will act on.
- Have the employee's details ready: legal first and last name as they
  should appear in Helix, their network username, their email address,
  and their manager's full name.

## Step 1: start a request

1. Open the application. The Home page shows the mode, the state of the
   lifecycle matrix, and the most recent executions.
2. If the **Lifecycle matrix** card says *Unavailable*, stop and tell the
   administrator; nothing can be planned until the workbook loads.
3. If **Matrix health** says *Needs attention*, you can still proceed.
   Open *Matrix details* to see what is open; items tied to a task will
   block that task and the preview will tell you.
4. Click **Start a request**.

## Step 2: enter the request details

The form has four parts. Every field is checked when you press
*Preview plan*; problems are listed at the top of the form and nothing
is sent anywhere.

### Lifecycle

Choose **Onboarding** or **Offboarding**. This decides which task list
is used. The two are independent in the workbook: an offboarding is not
"the onboarding in reverse".

### Employee

| Field | What to enter | Limits |
|---|---|---|
| First name, Last name | As they should appear on the Change Request and in every task. | 60 characters each |
| Username | The network login, for example `doej`. No spaces. | 64 characters |
| Email | The employee's address. Must look like an email address. | 254 characters |
| Manager | The manager's full name. It is written into the Change Request and every task so the teams working them know who to ask. | 100 characters |

### Resources

- **All applicable tasks (recommended).** Every enabled task for the
  chosen lifecycle. Use this for a standard onboarding or offboarding.
- **Only selected resources.** Tick specific systems. Use this when the
  request is partial, for example an existing team member who only
  needs one tool. Tasks the workbook marks as *always required* are
  included even if you did not tick them. The list only shows resources
  that exist for the chosen lifecycle, and tells you how many you have
  ticked.

If you choose *Only selected resources* and tick nothing, the form will
ask you to pick at least one.

### Notes (optional)

Anything the teams working the tasks should know, such as a start date
or a special instruction. The notes are added to the Change Request's
description and to every task, so everyone who works any task sees
them. Do not put passwords or personal data beyond what the request
needs. Limit 2,000 characters.

Press **Preview plan**. Nothing is sent to Helix at this step.

## Step 3: review the plan

The preview page shows exactly what would be created. Read it top to
bottom.

### The headline

> *Onboarding for Jane Doe: one Change Request and 12 tasks.*

Check the lifecycle and the name. The badge on the right says either
**Ready to execute** or **Blocked: N errors**.

### Blocked plans

A red panel lists every reason the plan cannot run. Each line says what
is wrong and where:

- Lines about the request (a missing field, an unknown resource) are
  fixed by pressing **Edit request**, which returns you to the form with
  everything still filled in.
- Lines naming a workbook sheet and row (`Lifecycle!row 14`) or a
  *Review item* are workbook problems. You cannot fix them in the
  application. Send the line to the matrix owner. When the workbook is
  corrected, previewing again picks up the change automatically.

A blocked plan has no execute button. This is deliberate: the
application never guesses routing.

### Request card

What you entered, plus whether all tasks or selected resources were
requested. **Edit request** takes you back to the form with the values
kept.

### Change Request card

The CRQ that will be created: its summary line (limited to 100
characters), the Change Manager, Change Coordinator and support group.
These three are fixed for MiSOC and are not editable.

### Tasks table

One row per task, in the order they will be created.

| Column | Meaning |
|---|---|
| # | Creation order. Also the task's sequence number in Helix. |
| Resource | The system or item, with its key and the workbook task ID. |
| Task | The task title as it will appear in Helix. *Task notes* expands the full note text every assignee will see. |
| Routed to | **Queue** (a support group) or **Person** (a named individual plus their group), with the exact company / organization / group. **Unresolved** in red means the workbook does not say, and the plan is blocked. |

Red text under a task is the specific problem with that task.

### Warnings

Yellow items do not block execution but deserve a look, for example a
disabled workbook row that was skipped, or an open review item about a
tool. If a warning worries you, do not execute; ask the matrix owner.

## Step 4: confirm and execute

The confirmation panel looks different in each mode so that you cannot
mistake one for the other.

### Offline mode (blue panel, "Run the offline simulation")

1. Tick *I understand this is a simulation*.
2. Press **Run simulation**.

The simulator returns placeholder identifiers. The result is recorded in
History and labelled *Simulated*.

### Live mode (red panel, "Create in production Helix")

The panel restates what will be created: one Change Request and the
number of tasks, for whom, and which lifecycle. Read the three-point
checklist and confirm each point to yourself.

1. If a **Helix API account password** field is shown, enter it. It is
   used once to sign in and is not stored. If no field is shown, the
   password is configured on the server.
2. Type `CREATE-PROD` in the confirmation box. The button stays disabled
   until the phrase is exact.
3. Press **Create in production Helix** once. The button changes to
   *Working…* and the page may take up to a minute: Helix creates the
   Change Request, the application waits for Helix to finish assigning
   it, then creates each task in turn.

Do not press the button twice, do not refresh, and do not press Back.
If you do, the application recognises the repeat and shows you the
existing result instead of creating a second Change Request.

If you see **Execution not available** instead of the panel, the plan
is fine but you are not allowed to execute in live mode. The message
says why (no sign-in, or your login is not on the authorized list).
Ask the administrator.

## Step 5: read the result

The result page opens automatically and is also reachable later from
History. The coloured header tells you the outcome.

### Provisioning completed (green)

Every task was created. The **Identifiers** card lists the CRQ and each
TAS. *What to do next* says to open the CRQ in Helix, review the tasks,
and move the Change Request out of Draft. Use **Plain-text summary**
to copy the identifiers into a ticket or email.

### Provisioning partially completed (amber)

The Change Request and some tasks exist in Helix; one task failed and
the ones after it were not attempted. **Do not resubmit the request.**

1. Note the CRQ number.
2. In the Tasks table, the row marked **Failed** shows the error Helix
   returned (open *Technical details* for the full text). The rows
   marked **Not attempted** were never sent.
3. Open the CRQ in Helix and compare its task list with this page
   before creating anything. A task marked **Failed** can still exist in
   Helix when Helix accepted it but did not answer properly. If the CRQ
   already has a task this page does not show as **Created**, do not
   create it again.
4. Create the tasks that are genuinely missing by hand under the same
   CRQ. Their titles are on this page. For the full notes and routing
   of each one, start a new request with the same employee details,
   lifecycle and resources, press **Preview plan**, read *Task notes*
   and *Routed to* for those tasks, and then leave the preview without
   executing it. The plain-text summary on this page contains
   identifiers, titles, statuses and errors only, not the notes.
5. Tell the administrator what the error said so the cause can be fixed
   in the workbook or raised with the Helix team.

### Provisioning failed (red)

One of three things happened; the *Errors* card says which.

- **Helix refused the Change Request** (the error begins *Change
  Request creation failed*). Nothing exists in Helix. Fix the cause
  shown and start again.
- **The Change Request was created but could not be read back** (a CRQ
  number is shown). The CRQ exists with no tasks. Open it in Helix and
  add the tasks by hand rather than running the request again, which
  would create a second CRQ.
- **The request was accepted but no CRQ number came back** (the error
  begins *Change interface entry was created, but*). A Change Request
  may still appear in Helix. Do not start again; tell the administrator,
  who will check Helix before anyone retries.

### Provisioning did not finish (grey)

The server stopped in the middle of the run. The identifiers listed were
created before it stopped. Wait a minute and refresh; if it still says
*did not finish*, check the CRQ in Helix before doing anything else and
contact the administrator.

## History

**History** in the top bar lists every execution, newest first, with
its status, CRQ, task count and operator. Click the date to reopen the
result page. Simulated runs are labelled. Use it to find an identifier
you forgot to note.

## Things the application will not let you do

- Execute a plan with any error.
- Execute a plan that differs from the one you previewed, for example
  if the workbook changed in between. You are asked to preview again.
- Execute a preview from a different browser session, or one that has
  already been used.
- Create a second Change Request by resubmitting the same confirmation.
- Execute in live mode without an identified, authorized login and the
  typed phrase.

If you need something the application refuses, that is a conversation
with the administrator, not a workaround.
