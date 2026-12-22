"""Tests for the Anthropic WIF authentication-only preflight. All HTTP is mocked."""
import json
import sys
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).parent))
import wif_preflight as wif  # noqa: E402


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def read(self, _limit=-1):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class FakeOpener:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, request, timeout=0):
        self.requests.append((request, timeout))
        if not self.responses:
            raise AssertionError("unexpected HTTP request")
        return FakeResponse(self.responses.pop(0))


def base_env():
    return {
        "GITHUB_REPOSITORY": wif.EXPECTED_REPOSITORY,
        "GITHUB_REF": wif.EXPECTED_BRANCH,
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "BANTAY_GITHUB_REF_PROTECTED": "true",
        "GITHUB_JOB": "anthropic-wif-authentication-only",
        "BANTAY_GITHUB_WORKFLOW_REF": (
            "jusbreakindacycle/bantay-national-analytical-system/"
            ".github/workflows/bantay-runtime-wif.yml@refs/heads/main"
        ),
        "GITHUB_TOKEN": "ghs-readonly-test-token",
        "ACTIONS_ID_TOKEN_REQUEST_URL": (
            "https://pipelines.actions.githubusercontent.com/example/oidc?api-version=2.0"
        ),
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "actions-oidc-request-token",
        "ANTHROPIC_FEDERATION_RULE_ID": "fdrl_1234567890",
        "ANTHROPIC_ORGANIZATION_ID": "11111111-2222-4333-8444-555555555555",
        "ANTHROPIC_SERVICE_ACCOUNT_ID": "svac_1234567890",
        "ANTHROPIC_WORKSPACE_ID": "wrkspc_1234567890",
    }


def protected_environment():
    return {
        "name": wif.EXPECTED_ENVIRONMENT,
        "protection_rules": [{
            "type": "required_reviewers",
            "reviewers": [{"type": "User", "reviewer": {"login": "owner"}}],
            "prevent_self_review": True,
        }],
        "deployment_branch_policy": {
            "protected_branches": True,
            "custom_branch_policies": False,
        },
    }


def successful_exchange():
    return {
        "access_token": "sk-ant-oat01-" + "x" * 48,
        "token_type": "Bearer",
        "expires_in": 600,
        "scope": "workspace:inference",
    }


class WifConfigTests(unittest.TestCase):
    def test_only_canonical_manual_protected_main_context_is_accepted(self):
        env = base_env()
        result = wif.validate_context(env)
        self.assertEqual(result["repository"], wif.EXPECTED_REPOSITORY)
        for key, value in (
            ("GITHUB_REF", "refs/heads/feat/not-main"),
            ("GITHUB_EVENT_NAME", "pull_request"),
            ("BANTAY_GITHUB_REF_PROTECTED", "false"),
            ("GITHUB_JOB", "engineering-tests"),
            ("GITHUB_REPOSITORY", "someone/fork"),
        ):
            with self.subTest(key=key):
                invalid = dict(env)
                invalid[key] = value
                with self.assertRaises(wif.WifPreflightError):
                    wif.validate_context(invalid)

    def test_workflow_file_must_itself_be_referenced_from_main(self):
        env = base_env()
        env["BANTAY_GITHUB_WORKFLOW_REF"] = (
            "jusbreakindacycle/bantay-national-analytical-system/"
            ".github/workflows/bantay-runtime-wif.yml@refs/heads/feature"
        )
        with self.assertRaises(wif.WifPreflightError):
            wif.validate_context(env)

    def test_oidc_request_url_rejects_nonstandard_ports_userinfo_and_fragments(self):
        for url in (
            "https://pipelines.actions.githubusercontent.com:444/oidc",
            "https://user@pipelines.actions.githubusercontent.com/oidc",
            "https://pipelines.actions.githubusercontent.com/oidc#fragment",
            "https://pipelines.actions.githubusercontent.com:bad/oidc",
            "http://pipelines.actions.githubusercontent.com/oidc",
            "https://attacker.example/oidc",
        ):
            with self.subTest(url=url), self.assertRaises(wif.WifPreflightError):
                wif._oidc_url(url)

    def test_credential_sources_that_override_wif_are_rejected_even_when_blank(self):
        for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE",
                     "ANTHROPIC_IDENTITY_TOKEN"):
            with self.subTest(name=name):
                env = base_env()
                env[name] = ""
                with self.assertRaises(wif.WifPreflightError):
                    wif.federation_config(env)

    def test_federation_ids_and_workspace_are_validated(self):
        for name, value in (
            ("ANTHROPIC_FEDERATION_RULE_ID", "bad"),
            ("ANTHROPIC_ORGANIZATION_ID", "not-a-uuid"),
            ("ANTHROPIC_SERVICE_ACCOUNT_ID", "bad"),
            ("ANTHROPIC_WORKSPACE_ID", "default"),
        ):
            with self.subTest(name=name):
                env = base_env()
                env[name] = value
                with self.assertRaises(wif.WifPreflightError):
                    wif.federation_config(env)

    def test_environment_requires_required_reviewers_self_review_prevention_and_branch_policy(self):
        env = base_env()
        for body in (
            {"protection_rules": [], "deployment_branch_policy": {"protected_branches": True}},
            {"protection_rules": [{
                "type": "required_reviewers", "reviewers": [],
                "prevent_self_review": True,
            }], "deployment_branch_policy": {"protected_branches": True}},
            {"protection_rules": [{
                "type": "required_reviewers",
                "reviewers": [{"type": "User"}],
                "prevent_self_review": False,
            }], "deployment_branch_policy": {"protected_branches": True}},
            {"protection_rules": [{
                "type": "required_reviewers",
                "reviewers": [{"type": "User"}],
                "prevent_self_review": True,
            }], "deployment_branch_policy": None},
        ):
            opener = FakeOpener([body])
            with self.subTest(body=body), self.assertRaises(wif.WifPreflightError):
                wif.verify_protected_environment(env, opener)

    def test_custom_deployment_branch_policy_must_be_exactly_main(self):
        env = base_env()
        environment = {
            "name": wif.EXPECTED_ENVIRONMENT,
            "protection_rules": [{
                "type": "required_reviewers", "reviewers": [{"type": "User"}],
                "prevent_self_review": True,
            }],
            "deployment_branch_policy": {
                "protected_branches": False, "custom_branch_policies": True,
            },
        }
        with self.assertRaises(wif.WifPreflightError):
            wif.verify_protected_environment(env, FakeOpener([
                environment, {"branch_policies": [{"name": "main"}, {"name": "release/*"}]}
            ]))
        result = wif.verify_protected_environment(env, FakeOpener([
            environment, {"branch_policies": [{"name": "main"}]}
        ]))
        self.assertEqual(result["branch_policy"], "exact-main-only")


class WifExchangeTests(unittest.TestCase):
    def test_successful_exchange_discards_tokens_and_reports_only_safe_metadata(self):
        env = base_env()
        identity = "eyJ" + "i" * 160
        access = successful_exchange()
        opener = FakeOpener([
            protected_environment(),
            {"value": identity},
            access,
        ])
        result = wif.run_preflight(env, opener)
        self.assertEqual(result["result"], "PASS")
        self.assertEqual(result["scope"], "workspace:inference")
        self.assertEqual(result["expires_in_seconds"], 600)
        self.assertFalse(result["identity_token_persisted"])
        self.assertFalse(result["access_token_persisted"])
        self.assertFalse(result["access_token_printed"])
        self.assertFalse(result["model_inference_called"])
        safe = json.dumps(result)
        self.assertNotIn(identity, safe)
        self.assertNotIn(access["access_token"], safe)
        self.assertEqual(len(opener.requests), 3)

        oidc_request = opener.requests[1][0]
        self.assertEqual(
            parse_qs(urlsplit(oidc_request.full_url).query)["audience"],
            [wif.EXPECTED_AUDIENCE],
        )
        self.assertEqual(oidc_request.get_header("Authorization"), "Bearer actions-oidc-request-token")

        exchange_request = opener.requests[2][0]
        body = json.loads(exchange_request.data)
        self.assertEqual(body["assertion"], identity)
        self.assertEqual(body["grant_type"], "urn:ietf:params:oauth:grant-type:jwt-bearer")
        self.assertEqual(body["federation_rule_id"], env["ANTHROPIC_FEDERATION_RULE_ID"])
        self.assertEqual(body["workspace_id"], env["ANTHROPIC_WORKSPACE_ID"])
        self.assertNotIn("Authorization", exchange_request.headers)

    def test_wrong_scope_is_refused(self):
        access = successful_exchange()
        access["scope"] = "workspace:developer"
        with self.assertRaises(wif.WifPreflightError):
            wif.exchange_wif_token(base_env(), FakeOpener([
                {"value": "eyJ" + "i" * 160}, access
            ]))

    def test_long_expiry_is_refused(self):
        access = successful_exchange()
        access["expires_in"] = 3600
        with self.assertRaises(wif.WifPreflightError):
            wif.exchange_wif_token(base_env(), FakeOpener([
                {"value": "eyJ" + "i" * 160}, access
            ]))

    def test_shorter_token_expiry_is_refused_when_rule_requires_600_seconds(self):
        access = successful_exchange()
        access["expires_in"] = 300
        with self.assertRaises(wif.WifPreflightError):
            wif.exchange_wif_token(base_env(), FakeOpener([
                {"value": "eyJ" + "i" * 160}, access
            ]))

    def test_access_token_is_never_accepted_from_a_non_wif_prefix(self):
        access = successful_exchange()
        access["access_token"] = "not-an-anthropic-wif-token"
        with self.assertRaises(wif.WifPreflightError):
            wif.exchange_wif_token(base_env(), FakeOpener([
                {"value": "eyJ" + "i" * 160}, access
            ]))

    def test_http_redirects_are_not_followed(self):
        self.assertIsNone(wif._NoRedirectHandler().redirect_request(
            object(), None, 302, "Found", {"Location": "https://attacker.example/steal"}, 
            "https://attacker.example/steal"
        ))

    def test_only_authentication_job_has_oidc_permission(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "bantay-runtime-wif.yml").read_text()
        self.assertEqual(workflow.count("id-token: write"), 1)
        self.assertIn("if: ${{ inputs.federation_check == true && github.ref == 'refs/heads/main' }}", workflow)
        self.assertIn("name: bantay-runtime", workflow)
        self.assertIn("BANTAY_GITHUB_WORKFLOW_REF: ${{ github.workflow_ref }}", workflow)
        self.assertIn("BANTAY_GITHUB_REF_PROTECTED: ${{ github.ref_protected }}", workflow)
        self.assertIn("default: false", workflow)

    def test_missing_environment_ids_refuse_before_oidc_request(self):
        env = base_env()
        env.pop("ANTHROPIC_FEDERATION_RULE_ID")
        opener = FakeOpener([])
        with self.assertRaises(wif.WifPreflightError):
            wif.exchange_wif_token(env, opener)
        self.assertEqual(opener.requests, [])


if __name__ == "__main__":
    unittest.main()
