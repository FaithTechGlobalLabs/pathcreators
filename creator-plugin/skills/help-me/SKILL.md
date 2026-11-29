---
name: help-me
description: Get help from a person on the event team when the builder is stuck or something on their computer doesn't work. Sends a help request with a report of their setup (FaithTech PathCreators).
disable-model-invocation: true
allowed-tools: Bash(creator help-me --send --command --message "Sent with /help-me from Claude Code.")
---

# Get help

The builder typed /help-me: they are stuck and want help from a person. Creator has just sent a
help request with a report of their setup to the event's organisers (or says below why it
couldn't).

1. Tell them in one plain sentence whether the request was sent, and where to follow it (the
   team page link below), or, if it wasn't sent, the "How to get help" steps exactly as written.
2. Then say, in one or two plain sentences, what in the report needs attention, if anything.
3. While they wait, offer to keep going together on something you can do now.

Do not run any tools. Never print an access key or token.

!`creator help-me --send --command --message "Sent with /help-me from Claude Code."`
