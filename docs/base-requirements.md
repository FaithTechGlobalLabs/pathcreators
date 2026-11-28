# FaithTech Toolbox — PRD Overview

Nov 28, 2026 · @Kristaps · Hackathon team

## 1. Summary

The FaithTech Toolbox gives every builder who joins a FaithTech build a ready-to-use set of tools: an AI assistant, hosting, design inspiration and a brainstorming board. Teams get it through one self-service flow on Pathfinder. We are not building new tools. We are building easy access to tools that already exist.

## 2. Problem statement

**People who give up their time to build for God's kingdom lose momentum because there is no single, ready-to-use set of tools, set up for them, with clear guidance on how and why to use them.**

What we heard:

- **Why people come.** Participants sacrifice their time to learn how to build in a redemptive way. They want to serve God with their talents and learn how to use their skills for Him.
- **What they need.** To build something meaningful they need four things: a place, tools, instructions and skills to use those tools, and a purpose for using them.
- **The gap.** Readiness is uneven. Some know what to use and how to use it. Others don't. Some have never built anything.
- **Where we fall short.** A lack of organisation and preparation leads to a fragmented, frustrating experience. People don't know where to start. Organisers don't know who is coming or what they need.
- **The logistical hassle.** Every tool has its own download, register, pay and activate loop. Multiplied across tools and teams, this eats the time meant for building.

## 3. Who it's for

- **New builders:** have never built and need a clear starting point.
- **Experienced builders:** know their tools and want fast access without setup friction.
- **Teams:** build together under one shared account.
- **Event manager:** sets up, supports and closes access for teams.

## 4. Desired outcome

The Toolbox is ready for everyone. It is easy to set up and easy to use, so each team's creative process comes to life without friction.

Our guiding picture: **Thought (Holy Spirit) → Build (Holy Spirit + tool).** The Toolbox removes everything that stands between the idea and the build.

Every tool in the Toolbox is judged on three tests:

1. **Access:** can a team get into it in minutes?
2. **Cost:** is it affordable to provide per team?
3. **Usability (Purpose):** does it serve what the team is building?

## 5. Solution: the Toolbox

**Build decision:** repurpose existing tools and build only the access layer, delivered self-service through Pathfinder. No new platform.

| # | Need | Tool |
| --- | --- | --- |
| 1 | LLM | Claude + a FaithTech skill |
| 2 | Hosting | Claude MCP connected to AWS or DigitalOcean |
| 3 | Design (front end) | Mobbin for inspiration, plus its MCP |
| 4 | Brainstorming | Miro board, already embedded in our website |

## 6. Access flow

1. Team registers on Pathfinder (self-service).
2. Team receives one FaithTech account (1 team = 1 account).
3. The account gets a Claude seat (email + password) with the skill attached.
4. Team members access the Toolbox: Claude, hosting MCP, Mobbin, Miro.
5. The event manager handles one-time-password (OTP) forwarding during the event.
6. At the end of the event, access is removed and seats are rotated to the next team on request.

## 7. What needs to be achieved

1. **Define the team account model:** one FaithTech account per team, and how seats are created, assigned and rotated.
2. **Set up Claude + skill:** provision seats and write the skill that guides teams from idea to build.
3. **Connect hosting:** choose AWS or DigitalOcean and configure the Claude MCP to deploy to it.
4. **Set up design access:** confirm Mobbin access and connect its MCP.
5. **Confirm brainstorming:** make sure the embedded Miro board works for each team.
6. **Build the Pathfinder Toolbox page:** one place to register, request access and find the tools.
7. **Add pre-event intake:** capture who is coming, their skill level and what they need.
8. **Write the event manager runbook:** onboarding, OTP forwarding, support and end-of-event access removal.
9. **Pilot end to end:** run one team through the full flow before launch and fix what breaks.

## 8. Success criteria

- Every team has working access before build time starts.
- No participant downloads, registers or pays for any tool separately.
- Organisers know each team's skill level and needs before the event.
- All seats are reclaimed after the event and reusable for the next one.

## 9. Out of scope (v1)

- Building new tools.
- Our own LLM (later stage).
- Database, Git and staging environments (later stage).
- Detailed guides for each tool.

## 10. Open questions

- **Hosting:** AWS or DigitalOcean?
- **Cost:** who pays for seats and hosting, and how is a team account activated?
- **OTP forwarding:** how does the event manager forward codes simply and securely?
- **Mobbin:** confirm MCP availability and licensing for team use.
