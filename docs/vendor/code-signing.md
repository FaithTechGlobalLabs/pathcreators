# Code-signing certificates: ordering guide for a FaithTech admin

Story E02.S4.T3. Nothing here has been ordered. A FaithTech admin with legal authority and a company card must do the steps. Researched 2026-11-28. Prices change; "confirm" means check at order time.

Why: the `creator` installer (D-12: macOS 13+, Windows 10/11, Ubuntu 22.04+) shows Gatekeeper / SmartScreen warnings if unsigned **and downloaded through a browser**. Lead time is weeks. But PathCreators is internal-only (ADR-010), so first decide whether certificates are needed at all (next section). **Do not order anything until the owner has decided: ordering costs money.**

## Does an internal-only tool still need certificates?

> **Decided 2026-11-28 by the orchestrator under full autonomy (ADR-011):** option (1), **checksum-verified scripted install, no certificates for launch.** `SHA256SUMS` is additionally signed, and the installers verify both.
>
> **Signature scheme (E06.S1, coordinator decision 2026-11-29):** **RSA-3072, PKCS#1 v1.5, SHA-256** over `SHA256SUMS`, whose first line is a signed `version <v>` that the installer compares with the version it was served for (no replay of an older release). Chosen over minisign/Ed25519 so every platform verifies with its own crypto and no curve maths ships in the scripts: `openssl dgst -sha256 -verify` in `install.sh` (OpenSSL and macOS LibreSSL; no fallback if openssl is missing), .NET `RSA.VerifyData(…, SHA256, Pkcs1)` in `install.ps1` (Windows PowerShell 5.1 and PowerShell 7). The public key is pinned into the scripts from `PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY` and served at `/api/creator/signing-key.pem`; the private key is the release secret `creator_signing_private_key` (+ `creator_signing_private_key_password`). Details: `cli/release/README.md`.
>
> The release pipeline (E14.S4) keeps an optional signing/notarisation step, switched on by the presence of the signing secrets, so certificates can be added later without code changes if the pilot shows managed devices or browser downloads causing trouble. Ordering certificates costs money and is listed in `docs/ops/go-live.md` as optional.

**This was framed as an owner decision, to take before anyone orders certificates.** Items marked "confirm" were not verified for this guide (no vendor contacted, offline research).

How the warnings are triggered:

- **macOS Gatekeeper** assesses a file that carries the `com.apple.quarantine` extended attribute. Browsers, Mail, Messages and AirDrop set it on downloads. `curl` run in Terminal does not set it, so a binary fetched by a script is normally not assessed by Gatekeeper (confirm on macOS 13, 14, 15 and the current release; Apple has been tightening Gatekeeper, e.g. macOS 15 removed the Control-click Open bypass).
- **Apple Silicon** refuses to run arm64 code with no signature at all, but an ad-hoc signature is enough. The Go linker ad-hoc signs darwin/arm64 binaries by default, including when cross-compiling (confirm with `codesign -dv creator` on a release build).
- **Windows SmartScreen** (and the "unknown publisher" prompt) acts on files carrying the Mark-of-the-Web (`Zone.Identifier` alternate data stream), which browsers and mail clients add. A file downloaded by PowerShell `Invoke-WebRequest` / `Invoke-RestMethod` normally has no Mark-of-the-Web (confirm on Windows 10 and 11).

So a **checksum-verified scripted install** (`curl -fsSL https://…/install.sh | sh` on macOS/Linux, `irm https://…/install.ps1 | iex` on Windows) that downloads the pinned release, checks its SHA-256 against the published `SHA256SUMS` and installs into the user's PATH may avoid both warnings without any certificate.

| | Scripted install, no certificates | Certificates (section 1-2) |
|---|---|---|
| Cost | None | Apple US$99/yr (or fee waiver) + Windows a few hundred US$/yr or an Azure subscription (confirm) |
| Lead time | None | Weeks (D-U-N-S, Apple and CA/Microsoft validation) |
| Paperwork | None | Legal entity, D-U-N-S, an officer as Apple Account Holder, identity checks |
| Browser downloads (e.g. someone grabs the zip from the team page) | Warnings appear; users need right-click Open / "Run anyway" | Signed + notarised: no Gatekeeper warning; SmartScreen may still warn until reputation builds |
| Managed / locked-down devices (MDM, WDAC/AppLocker, Windows Smart App Control) | May block unsigned binaries regardless of how they were downloaded (confirm per device policy) | Usually allowed, or allowable by publisher rule |
| Antivirus false positives | More likely for an unsigned new binary (confirm) | Less likely |
| Trust model | Users run a script from our server: whoever controls the host or the release controls every install. Mitigate with HTTPS only, pinned versions, checksums, and an RSA signature on `SHA256SUMS` (as decided above). Some users and IT teams refuse `curl \| sh`. | Same host risk for the download, but macOS/Windows show a verified publisher name |
| Future OS changes | Could start warning or blocking without notice | Robust |
| Self-update (`creator` updating itself) | Must download with the same non-browser path and verify checksums | Same, plus signature check |

Middle options: sign for macOS only (it is the strictest and Apple is cheapest, possibly free with the waiver) and use the scripted install on Windows; or start with the scripted install for the pilot and order certificates only if the pilot shows managed devices or browser downloads causing trouble.

What the owner needs to decide: (1) scripted install only, (2) macOS signing only, or (3) both platforms signed. Sections 0 to 5 below apply only if the answer includes certificates.

## 0. Decisions the human must make

| # | Decision | Recommendation |
|---|---|---|
| 0 | Are certificates needed at all for an internal-only tool? (see above) | **Owner decision first.** Nothing below is ordered until this is answered. |
| 1 | Which legal entity signs (the name shows to users)? Must be a registered legal entity, not a DBA or brand. | The FaithTech legal entity that owns PathCreators. |
| 2 | Who is the Apple Account Holder (needs legal binding authority)? Use a role mailbox on the org domain, not a personal email. | An officer; Apple needs legal names, 2FA on. |
| 3 | Apple fee waiver (nonprofit) or pay US$99/year? | Apply for the waiver if FaithTech is a qualifying nonprofit; if it slows things down, pay. |
| 4 | Windows route: Azure Artifact Signing, or an OV certificate from a CA? | Try Artifact Signing first if FaithTech is in an eligible country and has (or will pay for) an Azure subscription; otherwise OV on a hardware token / cloud HSM. |
| 5 | Is a US$ budget approved (Apple 0-99/yr; Windows roughly a few hundred/yr or Azure subscription cost)? | Approve up to the figures below. |
| 6 | Who holds the credentials, and where is the signing step run (CI vs a maintainer laptop)? | CI via secrets; one named owner plus a deputy. |

## 1. Apple (macOS signing + notarisation)

You need: Apple Developer Program membership as an **organisation**, a **Developer ID Application** certificate, and notarisation with `notarytool`.

Requirements (https://developer.apple.com/programs/enroll/, read 2026-11-28):
- Legal entity that can contract with Apple (no DBA / trade names / branches).
- **D-U-N-S number** (nine digits, Dun & Bradstreet), free in most places; look it up or request one first.
- Enroller is the Account Holder with legal authority to bind the organisation; legal first/last name; Apple Account with 2FA; work email on the org's domain.
- Public, working website on the org's domain (no social pages or placeholder sites).
- Fee US$99 per membership year, paid after verification. Nonprofits, accredited schools and governments can request a **fee waiver** (https://developer.apple.com/help/account/membership/fee-waivers/, linked from the enrolment page; not read).
- Apple states no processing time; verification may include notarised documents or a reference (https://developer.apple.com/support/enrollment/, read 2026-11-28). Plan **1 to 3 weeks**, longer if the D-U-N-S number has to be created or corrected (typical figures reported by developers; Apple does not publish them).

Steps:
1. Check/obtain the D-U-N-S number (https://developer.apple.com/help/account/membership/D-U-N-S/, not read). Make sure the legal name and address match what Apple will see.
2. Admin creates or uses an Apple Account with 2FA (org email), then starts enrolment at https://developer.apple.com/programs/enroll/ as Organisation.
3. Answer Apple's verification call/email; supply documents if asked.
4. Accept the licence agreement; pay or confirm the waiver.
5. Account Holder opens Certificates, Identifiers & Profiles, creates a **Developer ID Application** certificate (needs a CSR made in Keychain Access on a Mac; also a **Developer ID Installer** certificate if we ship a `.pkg`), downloads it. I could not read Apple's help page for this (404); steps are from general knowledge, confirm in the portal. Developer ID certificates are valid for years, check the expiry date shown.
6. Export the certificate and private key as a password-protected `.p12` (store in `.secrets/`, see below). Create an app-specific password (or an App Store Connect API key) for `notarytool`.
7. Release process (https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution, summarised 2026-11-28):
   1. Sign the binary with hardened runtime and a secure timestamp: `codesign --options runtime --timestamp --sign "Developer ID Application: <entity> (<team id>)" creator`.
   2. `notarytool` does not accept a bare binary. Wrap it in a **zip** (`ditto -c -k --keepParent creator creator.zip`), a **`.pkg`** signed with the Developer ID Installer certificate (`productbuild --sign "Developer ID Installer: …"`), or a signed **`.dmg`**, and submit that container: `xcrun notarytool submit creator.zip --keychain-profile <profile> --wait`.
   3. Staple the ticket to a `.pkg` or `.dmg`: `xcrun stapler staple creator.pkg`. A zip and a bare binary cannot be stapled; Gatekeeper then checks the ticket online.
   4. Verify: `codesign --verify --strict --verbose=2 creator` for the binary; `xcrun stapler validate creator.pkg` (or `.dmg`) for the staple; for a `.pkg` also `spctl --assess --type install --verbose creator.pkg`. Do **not** use plain `spctl --assess` on the CLI binary: its default type (`execute`) rejects command-line tools that are not app bundles even when they are correctly signed and notarised (confirm on the release Mac).

Ship inside a `.pkg` or `.dmg` if a stapled ticket (offline first run) is wanted; otherwise the notarised zip is enough.

## 2. Windows

Since 1 June 2023 publicly trusted code-signing private keys must live on hardware (FIPS 140-2 Level 2 / Common Criteria EAL4+ token, HSM or CA cloud key service), so you cannot download a `.pfx` and put it in CI (https://knowledge.digicert.com/alerts/code-signing-changes-in-2023 and vendor pages, via search 2026-11-28). From 1 March 2026 maximum validity is **460 days** (CA/B Forum ballot CSC-31; https://cabforum.org/2025/11/17/ballot-csc-31-maximum-validity-reduction, search result 2026-11-28), so plan yearly renewals.

### Option W1: Azure Artifact Signing (formerly Trusted Signing)
- Microsoft's managed service: keys in FIPS 140-3 Level 3 HSMs, short-lived certificates, SignTool / GitHub Actions integration. (https://learn.microsoft.com/en-us/azure/artifact-signing/overview, read 2026-11-28)
- Public Trust available to organisations in: United States, Canada, EU, UK, Australia, New Zealand, Japan, South Korea, Singapore, Switzerland, Norway, Israel; individual developers only in US/Canada (https://learn.microsoft.com/en-us/azure/artifact-signing/quickstart, read 2026-11-28). Earlier versions of the service required the organisation to have a multi-year verifiable history; the current quickstart does not state that, **confirm**.
- Needs a **paid** Azure subscription (not free/trial/sponsored), a Microsoft Entra tenant, and organisation identity validation: the legal name, website, a primary email on the org's domain, business identifier, and an individual identity check (government ID + Face Check with Microsoft Authenticator). Processing **1 to 30 business days**; documents must be under 12 months old (quickstart).
- Cost: Basic 5,000 signatures/month, Premium 100,000; the pricing page shows no dollar figure to our fetcher (https://azure.microsoft.com/en-us/pricing/details/artifact-signing/). Reported figure is about US$10/month for Basic, **confirm in the Azure calculator**. Billing starts when the account is created, not pro-rated.
- No EV certificates, and no download of the certificate (cannot be used with other tools than the Artifact Signing integration) (FAQ, https://learn.microsoft.com/en-us/azure/artifact-signing/faq, read 2026-11-28).
- SmartScreen: reputation builds with download history; no instant pass (same FAQ).
- Pros: cheapest, no hardware, CI friendly. Cons: eligibility, Azure subscription and tenant needed, validation up to 6 weeks.

### Option W2: OV certificate from a CA
- Buy from a CA (DigiCert, Sectigo, SSL.com, GlobalSign or a reseller) as **Organisation Validation**; the CA verifies the legal entity, address, phone and domain (days to ~2 weeks). Private key on a YubiKey/token shipped by the CA, or on the CA's cloud HSM / key locker for CI use. Typical cost a few hundred US$ a year (vendor quotes; **confirm**). Validity at most 460 days.
- Hardware token means signing happens on one machine or via the CA's cloud signing; ask the CA for the CI-friendly cloud option before paying.

### OV vs EV
- EV costs more (typically above OV, **confirm**), needs stricter validation and a token. EV used to give instant SmartScreen trust; sources disagree on when that ended (2019 vs 2024) and current guidance is that both OV and EV build reputation through downloads and start from zero for new files (https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation, not read; search results 2026-11-28). Recommendation: **OV or Artifact Signing**, not EV, for the pilot.

### SmartScreen note
Even correctly signed, a new publisher may see "unrecognized app" warnings for the first downloads. Use a stable publisher name, sign every release, and if flagged submit the file at https://www.microsoft.com/wdsi/filesubmission (Artifact Signing FAQ).

## 3. Linux
No certificate. Publish SHA-256 checksums (and the RSA signature on `SHA256SUMS`, as decided above) with every release.

## 4. Lead times (estimates)

| Item | Who | Expected |
|---|---|---|
| D-U-N-S lookup or request | Admin | days to weeks |
| Apple enrolment verification | Admin + Apple | 1 to 3 weeks (not published by Apple) |
| Developer ID certificate | Account Holder | same day after approval |
| Artifact Signing identity validation | Admin + Microsoft | 1 to 30 business days |
| OV certificate from a CA | Admin + CA | 2 days to 2 weeks, plus token shipping |

## 5. What to store in `.secrets/` (names only, no values here)

- `apple_team_id`
- `apple_developer_id_cert_p12` and `apple_developer_id_cert_password` (plus `apple_developer_id_installer_p12` / `_password` if we ship a `.pkg`)
- `apple_notary_apple_id` and `apple_notary_app_password` (or `apple_notary_api_key_id`, `apple_notary_api_issuer_id`, `apple_notary_api_key_p8`)
- If Artifact Signing: `azure_artifact_signing_tenant_id`, `azure_artifact_signing_client_id`, `azure_artifact_signing_client_secret`, `azure_artifact_signing_endpoint`, `azure_artifact_signing_account`, `azure_artifact_signing_profile`
- If a CA token/cloud key: `windows_signing_provider_credentials` (names set per CA), `windows_signing_token_pin` (if applicable)

Add these names to the secrets manifest through the proper protocol (append-only zone `secrets-manifest`); this story did not touch it. Never paste values in tickets, chat or logs.

## 6. Interim plan (pilot, if certificates are late)

1. Ship **unsigned** builds with a published `SHA256SUMS` file on the team page, plus a one-command check printed in the installer instructions.
2. macOS: instructions to use right-click Open (or `xattr -d com.apple.quarantine`) are a poor first impression; prefer the checksum-verified scripted install described in "Does an internal-only tool still need certificates?". Decide with security review.
3. Windows: the PowerShell scripted install (same section); for browser downloads, instructions for "More info, Run anyway"; offer the winget/scoop path if available.
4. Onboarding session before event day (NFR-09) to walk through warnings, and the `doctor` command to confirm integrity.
5. Replace with signed builds as soon as certificates land; keep the same download URLs.

## 7. Open points to confirm with the human
- **First:** whether certificates are needed at all (owner decision, see "Does an internal-only tool still need certificates?").
- Legal entity name/country and whether FaithTech has a D-U-N-S number or a nonprofit status Apple will recognise.
- Whether FaithTech already has an Azure subscription/Entra tenant and who administers it.
- Budget ceiling and the renewal owner (certificates expire at least yearly).
