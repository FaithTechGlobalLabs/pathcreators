"""File-based email templates (Jinja2), owned by the feature that sends them.

A template called ``sign_in`` is three files in the feature's own folder:

* ``sign_in.subject.txt``: one line;
* ``sign_in.txt``: the plain-text body (always sent, so every client can read it);
* ``sign_in.html``: optional HTML body. Values are HTML-escaped automatically.

Missing values raise instead of rendering as blanks. Write copy for Maya
(docs/brand/voice-and-copy.md): plain words, one next step, no hype.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import jinja2


@dataclass(frozen=True)
class RenderedEmail:
    subject: str
    text: str
    html: str | None


class EmailTemplates:
    """Renders the templates in one folder of one package."""

    def __init__(self, loader: jinja2.BaseLoader) -> None:
        self._text = jinja2.Environment(
            loader=loader,
            autoescape=False,  # noqa: S701 - plain-text subject and body, never HTML
            undefined=jinja2.StrictUndefined,
            keep_trailing_newline=True,
        )
        self._html = jinja2.Environment(
            loader=loader,
            autoescape=True,
            undefined=jinja2.StrictUndefined,
            keep_trailing_newline=True,
        )

    @classmethod
    def for_package(cls, package: str, folder: str = "email_templates") -> EmailTemplates:
        return cls(jinja2.PackageLoader(package, folder))

    def render(self, template: str, /, **context: Any) -> RenderedEmail:
        subject = self._text.get_template(f"{template}.subject.txt").render(**context)
        text = self._text.get_template(f"{template}.txt").render(**context)
        try:
            html_template = self._html.get_template(f"{template}.html")
        except jinja2.TemplateNotFound:
            html = None
        else:
            html = html_template.render(**context)
        # A subject is a single header line: collapse any newline a template left in.
        return RenderedEmail(subject=" ".join(subject.split()), text=text, html=html)
