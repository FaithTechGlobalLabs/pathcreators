# How to give someone a role from the command line

Use the admin command to give someone the admin role or the organiser role (`event-manager`, shown in the app as **Organiser**), or to take it away. Admins can do the same in the app, without a terminal: see [How to give someone a role](give-someone-a-role.md). Use the command to make the first admin, or when nobody can sign in as an admin.

**Who can do this:** whoever can run commands where the PathCreators API runs: the platform team, or an admin with access to the server.

## Before you start

- Have the email address the person signs in with.
- To limit an organiser to one event, have the event's id: the last part of the event page's address (`/events/<id>`).
- Locally, run the commands from the `backend` folder of the PathCreators code. On the server (staging or production), run them through `kubectl`.

## Steps

1. Give the role.

   Locally:

   ```sh
   cd backend
   uv run python -m pathcreators.domain.users grant --email sam@example.org --role event-manager
   ```

   On the server:

   ```sh
   kubectl -n pathcreators-system exec deploy/pathcreators-api -- \
     python -m pathcreators.domain.users grant --email sam@example.org --role event-manager
   ```

   Use `--role admin` for an admin. Add `--event <event id>` to make someone an organiser of one event only.

2. Read the answer. When it worked, it says:

   ```text
   Granted event-manager to sam@example.org (every event).
   ```

   If the person has never signed in, it also says "Created an account for sam@example.org. It is theirs when they first sign in." Nobody can open that account without access to the email address.

3. If the command refuses because the account came from an invite link, see [When the account came from an invite link](#when-the-account-came-from-an-invite-link).

4. Check who has which role.

   ```sh
   uv run python -m pathcreators.domain.users list
   ```

   ```text
   event-manager  sam@example.org  (every event)
   ```

**Result:** the person has the role the next time they load or reload a PathCreators page. An organiser sees **Console** and **Events** in the sidebar; an admin also sees **AI gateway**, **People and roles** and **System status**.

## When the account came from an invite link

An account set up through an invite link has a password chosen by whoever held the link. Until the owner proves the address by signing in with an email link or code, `grant` refuses, so the role can't go to the wrong person:

```text
sam@example.org has an unverified account created through an invite link, so a role granted now could go to whoever set its password. Ask the person to sign in with an email link or code first, then grant again. Or run grant with --reclaim to remove its password and end its sessions, Creator tokens and device approvals before granting (on the People page: "Remove password and give role").
```

It also refuses when the password was last set through an organiser's reset link. An email sign-in doesn't help then:

```text
sam@example.org's password was set through an organiser's reset link, so a role granted now could go to whoever used that link. Signing in by email won't change that. Run grant with --reclaim to remove its password and end its sessions, Creator tokens and device approvals before granting (on the People page: "Remove password and give role").
```

Choose one:

- **Ask them to sign in by email first** (best for an invite-link password). They sign in once with **Email me a link or code**, then you run the same `grant` again. This doesn't help when an organiser's reset link set the password: use `--reclaim`.
- **Grant now with `--reclaim`.** This removes the account's password and ends its sessions, Creator tokens and device approvals before granting. The owner then signs in by email, and can set a new password from a [reset link](make-a-password-reset-link.md).

  ```sh
  uv run python -m pathcreators.domain.users grant --email sam@example.org --role event-manager --reclaim
  ```

  ```text
  Removed the invite password of sam@example.org and ended its sessions, Creator tokens and device approvals. Only an email sign-in opens it now.
  Granted event-manager to sam@example.org (every event).
  ```

  On the server, put the same arguments after `kubectl -n pathcreators-system exec deploy/pathcreators-api -- python -m pathcreators.domain.users`.

## Take a role away

```sh
uv run python -m pathcreators.domain.users revoke --email sam@example.org --role event-manager
```

```text
Removed event-manager from sam@example.org.
```

If you granted the role for one event, add the same `--event <event id>`.

`revoke` refuses to remove the last admin: "That would leave PathCreators with no FaithTech admin. Make someone else an admin first."

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "… has an unverified account created through an invite link, …" or "…'s password was set through an organiser's reset link, …" | Nobody has proved the address yet, or an organiser's reset link set the password. | See [When the account came from an invite link](#when-the-account-came-from-an-invite-link). |
| "There's no event with id … Copy the id from the event's page." | The `--event` id is wrong. | Copy the id from the event page's address and run the command again. |
| "… already has event-manager. Nothing changed." | They already have this role. | Nothing to do. |
| "That would leave PathCreators with no FaithTech admin. Make someone else an admin first." | You tried to revoke the last admin. | Grant `admin` to someone else first. |
| "… does not have event-manager. Nothing changed." | `revoke` found no such role (or not for that `--event`). | Run `list` to see their roles. |
| "That doesn't look like an email address" | The `--email` value isn't an address. | Check the spelling. |
| "argument --role: invalid choice: 'participant'" | Only `admin` and `event-manager` can be granted. Everyone is a participant already. | Use `admin` or `event-manager`. |
| "database_url is not set. …" | The command can't find the database settings. | Run it where the API runs (the `backend` folder locally, or through `kubectl` on the server). |

## Related

- [How to give someone a role](give-someone-a-role.md) (the **People and roles** page)
- [How to invite an organiser](invite-an-organiser.md) (for someone without an account)
- [How to make a password reset link for someone](make-a-password-reset-link.md)
- [Invite links and accounts](../../explanation/invite-links-and-accounts.md)
- [Roles and permissions](../../reference/roles-and-permissions.md)
