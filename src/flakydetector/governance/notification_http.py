"""Jira Cloud and Slack API adapters for the opt-in notification worker."""

from __future__ import annotations

import os
import re
from typing import Literal

import httpx
from pydantic import BaseModel

from flakydetector.governance.notification_queue import Incident, Rejected, Route, Uncertain


class Message(BaseModel):
    ts: str
    text: str


class SlackResponse(BaseModel):
    ok: bool
    ts: str | None = None
    messages: list[Message] = []


class IssueFields(BaseModel):
    summary: str


class Issue(BaseModel):
    key: str
    fields: IssueFields


class SearchResult(BaseModel):
    issues: list[Issue]


def credential(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError("Missing credential")
    return value


class Provider:
    def __init__(self, route: Route, *, transport: httpx.BaseTransport | None = None) -> None:
        self.route = route
        self.transport = transport
        self.auth: httpx.BasicAuth | None = None
        self.bearer = self.reader = ""
        if route.service == "jira":
            self.base = f"https://{route.site}/rest/api/3/"
            self.auth = httpx.BasicAuth(credential("JIRA_EMAIL"), credential("JIRA_API_TOKEN"))
        else:
            self.base = "https://slack.com/api/"
            self.bearer = credential("SLACK_BOT_TOKEN")
            self.reader = os.getenv("SLACK_READ_TOKEN") or self.bearer

    def request(
        self,
        method: Literal["GET", "POST", "PUT"],
        path: str,
        *,
        params: dict[str, str] | None = None,
        payload: dict[str, object] | None = None,
    ) -> httpx.Response:
        headers = {"Accept": "application/json"}
        if self.route.service == "slack":
            headers["Authorization"] = "Bearer " + (self.reader if method == "GET" else self.bearer)
        try:
            with httpx.Client(
                transport=self.transport,
                auth=self.auth,
                headers=headers,
                timeout=10,
                trust_env=False,
                follow_redirects=False,
            ) as client:
                response = client.request(method, self.base + path, params=params, json=payload)
        except httpx.HTTPError:
            raise Uncertain from None
        if response.status_code in {400, 401, 403, 404, 422, 429}:
            raise Rejected
        if not response.is_success:
            raise Uncertain
        return response

    def issue_key(self, value: str) -> str:
        if not re.fullmatch(rf"{self.route.project}-[1-9][0-9]*", value):
            raise Uncertain
        return value

    def write(self, incident: Incident, reference: str | None) -> str:
        self.route.preview(incident)
        try:
            if self.route.service == "jira":
                fields: dict[str, object] = {
                    "summary": incident.summary,
                    "description": {
                        "version": 1,
                        "type": "doc",
                        "content": [
                            {
                                "type": "paragraph",
                                "content": [{"type": "text", "text": incident.message}],
                            }
                        ],
                    },
                }
                if reference:
                    self.request(
                        "PUT", "issue/" + self.issue_key(reference), payload={"fields": fields}
                    )
                    return reference
                fields.update(
                    project={"key": self.route.project},
                    issuetype={"id": self.route.issue_type},
                    labels=["fd-" + incident.key],
                )
                result = self.request("POST", "issue", payload={"fields": fields})
                return self.issue_key(result.json()["key"])
            payload: dict[str, object] = {
                "channel": self.route.channel,
                "text": incident.message,
                "mrkdwn": False,
                "unfurl_links": False,
                "unfurl_media": False,
            }
            if reference:
                payload["thread_ts"] = reference
            response = self.request("POST", "chat.postMessage", payload=payload)
            message = SlackResponse.model_validate_json(response.content)
            if not message.ok:
                raise Rejected
            if not message.ts:
                raise Uncertain
            return reference or message.ts
        except (ValueError, KeyError, TypeError):
            raise Uncertain from None

    def lookup(self, incident: Incident, reference: str | None) -> str | None:
        """An ambiguous request may only be acknowledged from an exact version marker."""
        self.route.preview(incident)
        try:
            if self.route.service == "jira":
                if reference:
                    response = self.request(
                        "GET", "issue/" + self.issue_key(reference), params={"fields": "summary"}
                    )
                    issue = Issue.model_validate_json(response.content)
                    if issue.key != reference:
                        raise Uncertain
                else:
                    response = self.request(
                        "GET",
                        "search/jql",
                        params={
                            "jql": f'project = "{self.route.project}" AND labels = "fd-{incident.key}"',
                            "fields": "summary",
                            "maxResults": "2",
                        },
                    )
                    issues = SearchResult.model_validate_json(response.content).issues
                    if not issues:
                        return None
                    if len(issues) > 1 or issues[0].fields.summary != incident.summary:
                        raise Uncertain
                    issue = issues[0]
                return (
                    self.issue_key(issue.key) if issue.fields.summary == incident.summary else None
                )
            params = {"channel": self.route.channel or "", "limit": "100"}
            if reference:
                params["ts"] = reference
            response = self.request(
                "GET",
                "conversations.replies" if reference else "conversations.history",
                params=params,
            )
            history = SlackResponse.model_validate_json(response.content)
            matches = [
                m.ts for m in history.messages if m.text.partition("\n")[0] == incident.summary
            ]
            if not history.ok or len(matches) > 1:
                raise Uncertain
            if len(matches) == 1:
                return reference or matches[0]
            return None
        except (ValueError, KeyError, TypeError):
            raise Uncertain from None
