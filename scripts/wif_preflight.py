#!/usr/bin/env python3
"""Fail-closed, authentication-only Anthropic WIF preflight for GitHub Actions.

This command verifies the protected GitHub environment, exchanges one GitHub
OIDC assertion for a short-lived Anthropic WIF access token, validates its
least-privilege scope and expiry, and then discards it. It does not persist or
print either token and does not make a model inference request.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Callable


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Do not forward OIDC assertions or exchange bodies to redirected hosts."""

    def redirect_request(self, request, fp, code, message, headers, newurl):
        return None


def _safe_urlopen(request, timeout=15):
    opener = urllib.request.build_opener(_NoRedirectHandler())
    return opener.open(request, timeout=timeout)

EXPECTED_REPOSITORY = "jusbreakindacycle/bantay-national-analytical-system"
EXPECTED_BRANCH = "refs/heads/main"
EXPECTED_ENVIRONMENT = "bantay-runtime"
EXPECTED_AUDIENCE = "https://api.anthropic.com"
EXPECTED_SCOPE = "workspace:inference"
TOKEN_ENDPOINT = "https://api.anthropic.com/v1/oauth/token"
GITHUB_API = "https://api.github.com"


class WifPreflightError(RuntimeError):
    """WIF preflight failed closed. No model request was made."""


def _required(env: dict[str, str], name: str) -> str:
    value = env.get(name, "")
    if not isinstance(value, str) or not value.strip():
        raise WifPreflightError(f"required non-secret environment value is missing: {name}")
    return value.strip()


def validate_context(env: dict[str, str]) -> dict:
    repository = _required(env, "GITHUB_REPOSITORY")
    if repository.lower() != EXPECTED_REPOSITORY:
        raise WifPreflightError("WIF is restricted to the canonical BANTAY repository")
    if _required(env, "GITHUB_REF") != EXPECTED_BRANCH:
        raise WifPreflightError("WIF is permitted only from refs/heads/main")
    if _required(env, "GITHUB_EVENT_NAME") != "workflow_dispatch":
        raise WifPreflightError("WIF preflight is manual-dispatch only")
    if _required(env, "BANTAY_GITHUB_REF_PROTECTED").lower() != "true":
        raise WifPreflightError("the main branch is not reported as protected by GitHub")
    if _required(env, "GITHUB_JOB") != "anthropic-wif-authentication-only":
        raise WifPreflightError("OIDC is restricted to the dedicated WIF authentication job")
    workflow_ref = _required(env, "BANTAY_GITHUB_WORKFLOW_REF")
    if workflow_ref != (
        f"{EXPECTED_REPOSITORY}/.github/workflows/bantay-runtime-wif.yml@{EXPECTED_BRANCH}"
    ):
        raise WifPreflightError("OIDC is restricted to the canonical WIF workflow on protected main")
    return {
        "repository": EXPECTED_REPOSITORY,
        "ref": EXPECTED_BRANCH,
        "event": "workflow_dispatch",
        "job": "anthropic-wif-authentication-only",
    }


def federation_config(env: dict[str, str]) -> dict:
    # Credential sources that override WIF must be entirely absent, not blank.
    forbidden = (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_PROFILE",
        "ANTHROPIC_IDENTITY_TOKEN",
    )
    present = [name for name in forbidden if name in env]
    if present:
        raise WifPreflightError("credential precedence conflict: unset " + ", ".join(present))

    rule = _required(env, "ANTHROPIC_FEDERATION_RULE_ID")
    organization = _required(env, "ANTHROPIC_ORGANIZATION_ID")
    service_account = _required(env, "ANTHROPIC_SERVICE_ACCOUNT_ID")
    workspace = _required(env, "ANTHROPIC_WORKSPACE_ID")
    if not re.fullmatch(r"fdrl_[A-Za-z0-9_-]{8,}", rule):
        raise WifPreflightError("ANTHROPIC_FEDERATION_RULE_ID has an invalid format")
    try:
        uuid.UUID(organization)
    except (ValueError, AttributeError) as exc:
        raise WifPreflightError("ANTHROPIC_ORGANIZATION_ID must be a UUID") from exc
    if not re.fullmatch(r"svac_[A-Za-z0-9_-]{8,}", service_account):
        raise WifPreflightError("ANTHROPIC_SERVICE_ACCOUNT_ID has an invalid format")
    if not re.fullmatch(r"wrkspc_[A-Za-z0-9_-]{8,}", workspace):
        raise WifPreflightError("ANTHROPIC_WORKSPACE_ID must identify one explicit workspace")
    return {
        "federation_rule_id": rule,
        "organization_id": organization,
        "service_account_id": service_account,
        "workspace_id": workspace,
    }


def _github_request(url: str, token: str, opener: Callable = _safe_urlopen) -> dict:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2026-03-10",
        },
        method="GET",
    )
    try:
        with opener(request, timeout=15) as response:
            payload = response.read(1024 * 1024)
    except urllib.error.HTTPError as exc:
        raise WifPreflightError(f"GitHub environment verification failed (HTTP {exc.code})") from None
    except (OSError, urllib.error.URLError, TimeoutError):
        raise WifPreflightError("GitHub environment verification request failed") from None
    try:
        value = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        raise WifPreflightError("GitHub environment response was not valid JSON") from None
    if not isinstance(value, dict):
        raise WifPreflightError("GitHub environment response was not an object")
    return value


def verify_protected_environment(env: dict[str, str], opener: Callable = _safe_urlopen) -> dict:
    github_token = _required(env, "GITHUB_TOKEN")
    url = f"{GITHUB_API}/repos/{EXPECTED_REPOSITORY}/environments/{EXPECTED_ENVIRONMENT}"
    body = _github_request(url, github_token, opener)
    if body.get("name") != EXPECTED_ENVIRONMENT:
        raise WifPreflightError("GitHub returned a different deployment environment")
    rules = body.get("protection_rules")
    if not isinstance(rules, list):
        raise WifPreflightError("bantay-runtime environment has no protection rules")
    reviewer_rules = [
        item for item in rules
        if isinstance(item, dict) and item.get("type") == "required_reviewers"
    ]
    if len(reviewer_rules) != 1:
        raise WifPreflightError("bantay-runtime must have exactly one required-reviewers protection rule")
    reviewers = reviewer_rules[0].get("reviewers")
    if not isinstance(reviewers, list) or not reviewers:
        raise WifPreflightError("bantay-runtime required-reviewers rule has no reviewers")
    if reviewer_rules[0].get("prevent_self_review") is not True:
        raise WifPreflightError("bantay-runtime must prevent self-review")

    policy = body.get("deployment_branch_policy")
    if not isinstance(policy, dict):
        raise WifPreflightError("bantay-runtime has no deployment branch policy")
    if policy.get("protected_branches") is True:
        branch_policy = "protected-branches-only"
    elif policy.get("custom_branch_policies") is True:
        policies_url = (
            f"{GITHUB_API}/repos/{EXPECTED_REPOSITORY}/environments/"
            f"{EXPECTED_ENVIRONMENT}/deployment-branch-policies"
        )
        policies = _github_request(policies_url, github_token, opener).get("branch_policies")
        names = {
            item.get("name") for item in policies
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        } if isinstance(policies, list) else set()
        if names != {"main"}:
            raise WifPreflightError("bantay-runtime custom deployment policy must contain only the main branch")
        branch_policy = "exact-main-only"
    else:
        raise WifPreflightError("bantay-runtime must restrict deployments to protected branches or exact main")
    return {"reviewers": len(reviewers), "self_review_prevented": True, "branch_policy": branch_policy}


def _oidc_url(raw_url: str) -> str:
    try:
        parts = urllib.parse.urlsplit(raw_url)
        valid = (
            parts.scheme == "https"
            and parts.hostname == "pipelines.actions.githubusercontent.com"
            and parts.port in (None, 443)
            and parts.username is None
            and parts.password is None
            and not parts.fragment
        )
    except ValueError:
        valid = False
    if not valid:
        raise WifPreflightError("GitHub OIDC request URL is not the expected Actions issuer")
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    query = [(key, value) for key, value in query if key != "audience"]
    query.append(("audience", EXPECTED_AUDIENCE))
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(query), ""))


def _post_json(url: str, body: dict, opener: Callable = _safe_urlopen) -> dict:
    payload = json.dumps(body, separators=(",", ":"), allow_nan=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with opener(request, timeout=20) as response:
            raw = response.read(1024 * 1024)
    except urllib.error.HTTPError as exc:
        # Never echo provider response bodies; they are not needed for safe diagnosis.
        raise WifPreflightError(f"Anthropic WIF token exchange failed (HTTP {exc.code})") from None
    except (OSError, urllib.error.URLError, TimeoutError):
        raise WifPreflightError("Anthropic WIF token exchange request failed") from None
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise WifPreflightError("Anthropic WIF token response was not valid JSON") from None
    if not isinstance(value, dict):
        raise WifPreflightError("Anthropic WIF token response was not an object")
    return value


def exchange_wif_token(env: dict[str, str], opener: Callable = _safe_urlopen) -> dict:
    config = federation_config(env)
    actions_url = _required(env, "ACTIONS_ID_TOKEN_REQUEST_URL")
    actions_request_token = _required(env, "ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    oidc_url = _oidc_url(actions_url)
    oidc_request = urllib.request.Request(
        oidc_url,
        headers={"Authorization": f"Bearer {actions_request_token}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with opener(oidc_request, timeout=15) as response:
            oidc_payload = json.loads(response.read(1024 * 1024))
    except (urllib.error.HTTPError, OSError, urllib.error.URLError, TimeoutError, ValueError, UnicodeDecodeError):
        raise WifPreflightError("GitHub OIDC token request failed") from None
    if not isinstance(oidc_payload, dict) or not isinstance(oidc_payload.get("value"), str):
        raise WifPreflightError("GitHub OIDC response did not contain a token")
    assertion = oidc_payload["value"]
    if len(assertion) < 100 or len(assertion) > 16 * 1024:
        raise WifPreflightError("GitHub OIDC assertion size is outside the expected bounds")

    request_body = {
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": assertion,
        "federation_rule_id": config["federation_rule_id"],
        "organization_id": config["organization_id"],
        "service_account_id": config["service_account_id"],
        "workspace_id": config["workspace_id"],
    }
    token_response = _post_json(TOKEN_ENDPOINT, request_body, opener)
    access_token = token_response.get("access_token")
    token_type = token_response.get("token_type")
    expires_in = token_response.get("expires_in")
    scope = token_response.get("scope")
    if not isinstance(access_token, str) or not access_token.startswith("sk-ant-oat01-"):
        raise WifPreflightError("Anthropic WIF response did not contain a valid short-lived access token")
    if token_type != "Bearer":
        raise WifPreflightError("Anthropic WIF returned an unexpected token type")
    if isinstance(expires_in, bool) or not isinstance(expires_in, int) or expires_in != 600:
        raise WifPreflightError("Anthropic WIF token expiry must match the configured 600-second federation rule")
    if scope != EXPECTED_SCOPE:
        raise WifPreflightError("Anthropic WIF token scope must be exactly workspace:inference")

    # The WIF identity assertion and access token are intentionally never written
    # to disk, included in output, or passed into an agent process in this task.
    result = {
        "result": "PASS",
        "authentication": "anthropic-wif",
        "scope": scope,
        "expires_in_seconds": expires_in,
        "workspace_scoped": True,
        "identity_token_persisted": False,
        "access_token_persisted": False,
        "access_token_printed": False,
        "model_inference_called": False,
    }
    del assertion, oidc_payload, token_response, access_token
    return result


def run_preflight(env: dict[str, str], opener: Callable = _safe_urlopen) -> dict:
    validate_context(env)
    protected = verify_protected_environment(env, opener)
    exchanged = exchange_wif_token(env, opener)
    return {**exchanged, "github_environment": EXPECTED_ENVIRONMENT, "environment_protection": protected}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    try:
        result = run_preflight(dict(os.environ))
    except WifPreflightError as exc:
        print(json.dumps({"result": "BLOCKED", "reason": str(exc)}, sort_keys=True))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
