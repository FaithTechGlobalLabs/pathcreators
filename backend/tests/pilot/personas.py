"""The simulated pilot team (ADR-011: synthetic, mixed-skill personas) and its observers.

Maya and Daniel are the personas of the FaithTech skill dry runs
(``skill/faithtech/dry-runs/01-new-builder-maya.md``, ``02-experienced-builder-daniel.md``);
Lena and Sam are the leader and event manager the backend's end-to-end tests already use
(``tests/db/test_intake_api.py``). Grace, the designer and storyteller, is new here: the team
needs one person who never touches Claude Code. Emails use ``example.org`` (RFC 2606).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Persona:
    key: str
    name: str
    email: str
    role: str
    """``leader``, ``builder`` or ``participant`` (requirements-v2 §3)."""
    skill_level: str
    """An intake ``SkillLevel``: ``never_built``, ``some_experience`` or ``experienced``."""
    intake_roles: tuple[str, ...]
    device_os: str | None
    """A device-matrix id (``domain/intake/devices.yaml``), or None for no laptop answer."""
    os_label: str
    github_login: str | None
    """The GitHub login the persona gives in the intake (on the fake GitHub), if any."""
    client_name: str | None = None
    """What Creator reports for this persona's computer (builders only)."""
    profile: str = ""
    expects: tuple[str, ...] = field(default_factory=tuple)
    """What this persona tests, in the plan's words."""

    @property
    def is_builder(self) -> bool:
        return self.role == "builder"


LENA = Persona(
    key="lena",
    name="Lena Leader",
    email="lena.pilot@example.org",
    role="leader",
    skill_level="some_experience",
    intake_roles=("content", "other"),
    device_os="ubuntu-22-plus",
    os_label="Ubuntu 24.04, Firefox",
    github_login="lena-leads",
    profile=(
        "Youth pastor; registers the team, invites everyone, writes the project summary, "
        "creates the repository, and at the close moves it to her own GitHub account."
    ),
    expects=("registration and invites", "repository creation", "close: transfer and download"),
)

MAYA = Persona(
    key="maya",
    name="Maya Haddad",
    email="maya.pilot@example.org",
    role="builder",
    skill_level="never_built",
    intake_roles=("front_end", "content"),
    device_os="windows-10-11",
    os_label="Windows 11, PowerShell 5.1, no Docker",
    github_login="maya-makes",
    client_name="Creator 0.3.0 on Windows (amd64)",
    profile=(
        "Nurse, never built software (dry run 1). Installs Creator with install.ps1 on "
        "Windows, builds a prayer wall with the FaithTech skill, hits the quota."
    ),
    expects=("M-2 on Windows", "new-builder guidance", "quota exhaustion message", "/help-me"),
)

DANIEL = Persona(
    key="daniel",
    name="Daniel Mansour",
    email="daniel.pilot@example.org",
    role="builder",
    skill_level="experienced",
    intake_roles=("back_end", "front_end"),
    device_os="macos-13-plus",
    os_label="macOS 15, zsh, Docker and gh installed",
    github_login="daniel-pcdemo-x9",
    client_name="Creator 0.3.0 on macOS (arm64)",
    profile=(
        "Backend developer (dry run 2). Installs with install.sh, pushes the first deploy, "
        "breaks a build, and is the token-sharing sighting (his token used from 4 networks)."
    ),
    expects=("M-2 on macOS", "deploy and broken build", "token-sharing alert and sign-out"),
)

GRACE = Persona(
    key="grace",
    name="Grace Nasser",
    email="grace.pilot@example.org",
    role="participant",
    skill_level="never_built",
    intake_roles=("design", "content"),
    device_os=None,
    os_label="iPad and a shared laptop; web only",
    github_login=None,
    profile=(
        "Designer and storyteller; never uses Claude Code. Uses the team page, Miro and "
        "Mobbin inspiration through the team, writes the copy. Has no GitHub account."
    ),
    expects=("M-3: no tool sign-ups", "participant journey without a laptop", "M-8 edge case"),
)

TEAM: tuple[Persona, ...] = (LENA, MAYA, DANIEL, GRACE)
BUILDERS: tuple[Persona, ...] = tuple(p for p in TEAM if p.is_builder)

TEAM_NAME = "Lamplight"
PROJECT_SUMMARY = "A prayer wall for St George's, so nobody's request gets lost."


@dataclass(frozen=True)
class Observer:
    key: str
    name: str
    email: str
    role: str
    watches: str


SAM = Observer(
    key="sam",
    name="Sam Manager",
    email="sam.pilot@example.org",
    role="event manager",
    watches="Approves, watches the console, answers help requests and alerts, closes the event.",
)
AMAL = Observer(
    key="amal",
    name="Amal Admin",
    email="amal.pilot@example.org",
    role="FaithTech admin",
    watches="Upstream pool, keys and capacity (M-6), incident injection, the close report.",
)
OBSERVERS: tuple[Observer, ...] = (SAM, AMAL)
