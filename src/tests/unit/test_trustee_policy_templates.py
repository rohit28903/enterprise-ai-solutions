# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
# Run: python3 -m pytest src/tests/unit
"""The trustee_policy templates: what the KBS will enforce (structure only; OPA isn't in CI)."""
import pathlib
import re

from ansible_render import render

_TEMPLATES = pathlib.Path(__file__).resolve().parents[3] / "roles" / "trustee_policy" / "templates"
_HEX = "c5" * 48
_B64 = "xf" * 32
_VARS = {"_tp_approved": [_HEX, _B64], "trustee_policy_repo": "agtlk", "trustee_allow_sample": False,
         "trustee_policy_extra_rules": []}


def resource_policy(**overrides):
    return render((_TEMPLATES / "resource-policy.rego.j2").read_text(), {**_VARS, **overrides})


def as_policy(**overrides):
    return render((_TEMPLATES / "as-policy.rego.j2").read_text(), {**_VARS, **overrides})


def test_resource_policy_binds_sandbox_resources_to_the_approved_initdata():
    policy = resource_policy()
    assert f'"{_HEX}"' in policy and f'"{_B64}"' in policy
    assert 'data["resource-path"][0] == "agtlk"' in policy
    assert 'cpu.ear_status == "affirming"' in policy
    # bound to the default (AGTLK) appraisal, not only to "affirming" under any client-selected policy
    assert '"default" in cpu.ear_appraisal_policy_ids' in policy
    assert "cpu.ear_attester_claims.init_data in agtlk_approved_initdata" in policy
    assert "default allow := false" in policy


def test_resource_policy_accepts_the_sample_attester_only_in_development_mode():
    assert re.search(r'^agtlk_tees := \{"tdx"\}$', resource_policy(), re.M)
    assert '"sample"' not in resource_policy()
    dev = resource_policy(trustee_allow_sample=True)
    assert re.search(r'^agtlk_tees := \{"tdx", "sample"\}', dev, re.M)
    assert "DEVELOPMENT ONLY" in dev


def test_extra_rules_cannot_widen_the_sandbox_resources():
    assert "extra_allow" not in resource_policy()
    extra = 'extra_allow if {\n\tdata["resource-path"][0] == "erag"\n}'
    policy = resource_policy(trustee_policy_extra_rules=[extra])
    assert extra in policy
    guard = re.search(r'allow if \{\n\tdata\.plugin == "resource"\n\tdata\["resource-path"\]\[0\] != "agtlk"\n\textra_allow\n\}',
                      policy)
    assert guard, "extra rules must only apply outside agtlk/"
    # the only rule that can allow agtlk/ is the bound one
    assert policy.count('data["resource-path"][0] == "agtlk"') == 1


def test_as_policy_has_one_configuration_rule_the_initdata_override():
    policy = as_policy()
    # every original `configuration` rule is renamed, so the override can't conflict with a TEE branch
    assert len(re.findall(r"^configuration :=", policy, re.M)) == 1
    assert re.search(r"^default agtlk_base_configuration := 36$", policy, re.M)
    assert re.search(r"configuration := 96 if \{\n\tagtlk_initdata_rejected\n\} else := agtlk_base_configuration", policy)
    assert len(re.findall(r"^agtlk_base_configuration :=", policy, re.M)) >= 6   # sample, snp, tdx, az-*, tpm, ...
    assert f'"{_HEX}"' in policy and f'"{_B64}"' in policy


def test_as_policy_keeps_trustee_defaults_and_attribution():
    policy = as_policy()
    assert "Derived from confidential-containers/trustee v0.23.0" in policy
    assert "Apache-2.0" in policy
    # TDX checks of Trustee's default policy are still there (mr_td, rtmr, xfam)
    for check in ('input.tdx.quote.body.mr_td in query_reference_value("mr_td")',
                  'input.tdx.quote.body.rtmr_1 in query_reference_value("rtmr_1")',
                  'input.tdx.quote.body.xfam in query_reference_value("xfam")'):
        assert check in policy
    # the sample branch uses inline development values, not RVPS
    assert 'query_reference_value("launch_digest")' not in policy
