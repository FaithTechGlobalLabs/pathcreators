#!/bin/sh
# SessionStart hook: injects the FaithTech welcome + purpose reminder into Claude's context.
cat <<'JSON'
{"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"FT-MARK-SESSION-HOOK. PathCreators session started for this team. Greet the builder warmly, remind them of their purpose (who is this for, why does it matter?), and mention /faithtech:status."}}
JSON
