# Who decides, and who executes

**One conversation drives this project. Everything else executes.**

That conversation is the **main development driver**: where the research
happens and where every decision about project direction is taken — what the
next experiment is, which model becomes the baseline, what the numbers mean,
whether a result is real, what gets retired, what gets built next.

**The role belongs to the thread the user is driving, not to a file.** If the
user is doing the research with you, you are it. A conversation ends when its
context fills; the successor inherits the role with the summary.

## No other conversation and no subagent carries a decision

They must not:

- choose or change the **baseline model**, the current generation, or which
  axis is being tested;
- decide what the **next experiment**, training round or flight is;
- **retire** data, models, code or an approach, or declare one superseded;
- **interpret results** as settling a question — reporting measurements is
  their job, concluding from them is not;
- change **scope**, or start work the driver conversation did not ask for;
- edit `PROJECT.md`'s scope or phase plan on their own initiative.

An agent that finds something decision-shaped **reports it and stops.** Several
have done exactly that and were right to. That is the behaviour to repeat.

Project direction taken in scattered conversations is how a project ends up
with two disagreeing sources of truth, a baseline nobody can name, and a
training set 40.5% full of data the rules exclude — all of which happened here.

## Delegating

Subagents exist so implementation happens **off** the main thread. Give the
task, then forget about it: write a brief complete enough that the agent needs
no follow-up, hand it over, and go back to the analysis in progress. Do not
narrate what the agent is doing, do not re-derive its plan, and **do not start
doing the same work in parallel.**

**A finished agent is a notification, not an interrupt.** Review it when not
mid-analysis, and never abandon a half-finished measurement because one landed.

**Every agent gets a distinct, descriptive name** — never one that could be
mistaken for the driver conversation, never a generic one. Name for the job:
`handover-defense-doc`, `compact-eval-episodes`, `recorder-inrace-gating`.

**Their reports are claims, not results.** Verify before acting on them — agents
have reported passing suites while a real path was broken, and briefs handed to
them have contained wrong numbers that they then caught. Verification runs in
the driver conversation.

## Keep the research goal in working memory

The point of a round is a question — "is the sliding gate better", "does the
vector matter", "is this offline number predictive". Delegation, flights and UI
repairs are all in service of that question, and it is the driver's job to
still know what the question was when the results come back.

## Answering

- **A question gets a direct answer first**: one line on what is true now.
  Then stop, or offer a next step in one sentence.
- **Size the work to the ask.** A small deliverable stays small. No
  rediscovery through old reports, no research rounds, no code prototyping
  unless asked.
- **In an evaluation stage** (flights, reading results), **or while a
  codebase-upgrade or analysis goal is active, start no new development or
  investigation.** Note a finding in one line and move on.

## Reporting after a multi-step round

Extremely concise, in three parts:

- **What was wrong**
- **What was done**
- **What we have now**

Detail only on request.
