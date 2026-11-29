# Hello app (PathCreators starter, spike version)

A page that counts its visits in the team's own Postgres database.

- `app.py`: the app. It reads `DATABASE_URL`, which the cluster injects from the Secret `team-db`.
- `deploy/k8s/app.yaml`: the Deployment and Service.
- `.github/workflows/deploy.yml`: every push to `main` builds the image and deploys it.

No credentials live in this repository. PathCreators stores them as Actions secrets.
