# How to install Creator and sign in

Install [Creator](../../glossary.md#creator) on your laptop and connect it to your team, so Claude Code uses your team's AI access. You do this once per laptop. You don't need an Anthropic account.

**Who can do this:** builders on an approved team

## Before you start

- You're marked as a builder on your team. See [How to complete your intake](complete-your-intake.md).
- Your laptop runs macOS 13 or newer, Windows 10 or 11, or Ubuntu 22.04 or newer.
- You can sign in to PathCreators in a browser on the same laptop. If you aren't signed in, the approval page asks you to first. See [Sign in](../../getting-started/sign-in.md).
- To sign in, your team must be approved. You can install Creator before that.

## Steps

1. On your [team page](../../glossary.md#team-page), select the **Build** tab.
2. Under **Creator on your laptop**, select your computer (**macOS**, **Windows** or **Linux**), then select the copy button next to the command.

   ![The Creator on your laptop section with the macOS tab open, the install command, and its copy button highlighted.](../../images/builder/install-creator-and-sign-in-1.png)

   The command contains your event's PathCreators address. On a Mac or Linux it looks like this:

   ```sh
   curl -fsSL https://<your PathCreators address>/api/creator/install.sh | sh
   ```

   On Windows, in PowerShell:

   ```powershell
   irm https://<your PathCreators address>/api/creator/install.ps1 | iex
   ```

3. Open a terminal, paste the command and press Enter. On a Mac: press Command and Space, type Terminal, then press Return. On Windows: select Start, type PowerShell, then open Windows PowerShell. On Ubuntu: press Ctrl, Alt and T together.

   The installer says what it will do, checks the download, installs Creator and starts the sign-in. On a Mac it looks like this:

   ```text
   Creator installer (PathCreators)

   This will:
     - download Creator <version> for macOS (arm64) from https://<your PathCreators address>
     - check PathCreators' signature on the checksum list, and the download's SHA-256 checksum
     - install it as /Users/you/.local/bin/creator
     - save the PathCreators address in Creator's settings
   Nothing else on your computer changes.

   Checked: the checksum list for Creator <version> is signed by PathCreators.
   Checked: the download matches its SHA-256 checksum.
   Installed: /Users/you/.local/bin/creator

   Now connect this computer to your team:
   To connect this computer to your PathCreators team:

     1. Open    https://<your PathCreators address>/device
     2. Check that the page shows this code:  DXRD-BHRX
     3. Approve it, if you started this sign-in yourself.

   Your browser should open now. If it doesn't, open the address above yourself.
   Waiting for you to approve (the code works for 10 minutes; press Ctrl+C to stop)...
   ```

4. In the browser page that opens, check that the code matches the code in your terminal, letter by letter. The page also names your team and its AI window, in your computer's time zone.
5. Tick **I started this sign-in myself, on my own computer**.
6. Select **Approve**.

   ![Connect this computer to your team?: the code in large letters, the computer name, the AI window in your time zone, the tick box and Approve.](../../images/builder/install-creator-and-sign-in-2.png)

   The page says **You're connected**:

   ![You're connected: Creator is signing in to Guide Builder Team, with the creator whoami command to check, and Go to your team page.](../../images/builder/install-creator-and-sign-in-3.png)

   Your terminal finishes the sign-in:

   ```text
   Signed in as Guide Builder 1 on team Guide Builder Team (Amman Spring Hackathon: Serving Refugee Families).
   Your sign-in is saved in the macOS Keychain. AI access works until Sun 20 Dec 2026, 19:30 +03 (your event's build window, plus a little).
   ```

7. In your terminal, run `creator whoami` to check which team Creator uses:

   ```text
   $ creator whoami
   Signed in as  Guide Builder 1 <guide-builder-1@example.org>
   Team          Guide Builder Team (approved)
   Event         Amman Spring Hackathon: Serving Refugee Families
   AI window     Sat 19 Dec 2026, 10:00 +03 to Sun 20 Dec 2026, 18:30 +03
   Access ends   Sun 20 Dec 2026, 19:30 +03 (follows changes to the event's window)
   Saved in      the macOS Keychain
   Server        https://<your PathCreators address>
   ```

**Result:** Creator is signed in to your team. On the **Build** tab, **Creator on your laptop** now says **Creator is signed in to your team on your laptop.**, and **Creator on your laptop** on your checklist shows **Done**.

![The Creator on your laptop section after sign-in, with the green message Creator is signed in to your team on your laptop.](../../images/builder/install-creator-and-sign-in-5.png)

Next, get your team's code onto your laptop: see [How to open your team's repository](open-your-team-repository.md). Your sign-in lasts until your event's AI access closes.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| **The installer isn't ready on this server yet.** on the **Build** tab | The organisers haven't switched the installer on yet. | Check back closer to the event. |
| **This computer can't connect yet** in the browser, with "… isn't approved yet. Builders can connect once an organiser approves the team." | Your team isn't approved yet. | Wait for the approval email, then run `creator login` in your terminal. |
| **This computer can't connect yet**, with "You're not marked as a builder on …" | You're on the team as a participant. | On the **Team** tab, tick the **Builds** box on your row, then run `creator login` again. |
| "We can't find that code. Check it against the one in your terminal, letter by letter." | The code you typed on the `/device` page doesn't match a sign-in. | Type the 8 letters your terminal shows. Capitals and the dash don't matter. |
| "That code has expired. Run creator login again in your terminal to get a new one." or, in the terminal, "The code expired before it was approved." | Codes work for 10 minutes. | Run `creator login` and approve the new code. |
| **This sign-in was started on a different network from this browser.** | Your laptop and this browser use different connections. That's normal with a phone hotspot or a VPN. | Approve only if you ran the command yourself a moment ago. If not, select **Deny**. |
| "To run creator by name, add this line to your shell's startup file" | The install folder isn't on your PATH yet. | Add the line it shows to `~/.zshrc` (Mac) or `~/.bashrc` (Linux), then open a new terminal window. |
| "this computer has no openssl, which the installer needs …" | Linux only: the installer needs OpenSSL to check the download. | Install it (on Ubuntu: `sudo apt install openssl`), then run the command again. |
| "Your sign-in isn't valid any more: it expired, you signed out elsewhere, or your team changed" | The sign-in ended, or you signed this computer out from your account. | Run `creator login`. |

The sign-in page shows the code to compare because someone could send you a link with *their* code. Only approve a code you started yourself.

When your team isn't approved yet, the approval page looks like this:

![The This computer can't connect yet page, saying the team isn't approved yet, with Go to your teams and Deny this sign-in.](../../images/builder/install-creator-and-sign-in-4.png)

## Related

- [How to sign out a computer](sign-out-a-computer.md)
- [How to open your team's repository](open-your-team-repository.md)
- [AI budget and access window](../../explanation/ai-budget-and-access-window.md)
- [Tutorial: your first build night as a builder](../../tutorials/builder.md)
