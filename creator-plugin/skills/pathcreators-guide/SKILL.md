---
name: pathcreators-guide
description: Quick PathCreators build-night reference - time and AI budget left, when to save your work, and how to reach a person on the event team. The step-by-step build guide is the faithtech skill.
---

# PathCreators quick reference

The step-by-step guide from idea to a live app is the **faithtech** skill: use it when the
team asks where to start, what to do next, or how to put their app live.

- **Time and AI budget:** `/team-status` shows the AI budget used, the time left tonight, the
  app's address and whether the latest change is live.
- **Save often:** commit and push to `main` whenever something works. Every push to `main` puts
  the app live within a few minutes. Ask before pushing. "Put it live" means commit, push and
  follow the deploy with `creator deploy-status --wait` (the faithtech skill's ship stage).
- **Design ideas:** `/inspire <screen or flow>` shows how real apps do it (for example
  `/inspire onboarding`).
- **Near the end:** with under 30 minutes left, help the team commit and push what works now.
- **Stuck:** `/help-me` sends a help request, with a report of their setup, to a person on the
  event team.
