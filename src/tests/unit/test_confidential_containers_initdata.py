# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
# Run: python3 -m pytest src/tests/unit
"""The confidential_containers initdata: with a KBS, every TD must load its image-security policy from the KBS
before an image pull (attestation at start); without one, initdata carries only the agent policy."""
import pathlib
import tomllib

from ansible_render import render

_TEMPLATE = (pathlib.Path(__file__).resolve().parents[3] / "roles" / "confidential_containers" / "templates"
             / "initdata.toml.j2")
_KBS = "https://trustee-kbs.trustee.svc.cluster.local:8080"
_URI = "kbs:///agtlk/security-policy/default"
_VARS = {"_cc_kbs_address": _KBS, "_cc_kbs_cert": "", "cc_image_security_policy_uri": _URI}


def initdata(**overrides):
    # the agent policy is included from another template; its content isn't under test here
    source = _TEMPLATE.read_text().replace("{% include 'policy.rego.j2' %}", "package agent_policy")
    return tomllib.loads(render(source, {**_VARS, **overrides}))


def cdh(doc):
    return tomllib.loads(doc["data"]["cdh.toml"])


def test_with_a_kbs_every_image_pull_needs_the_policy_from_the_kbs():
    c = cdh(initdata())
    assert c["kbc"]["url"] == _KBS
    assert c["image"]["image_security_policy_uri"] == _URI


def test_without_a_kbs_there_is_no_attestation_config():
    doc = initdata(_cc_kbs_address="")
    assert set(doc["data"]) == {"policy.rego"}


def test_the_cdh_gets_the_installer_proxy_for_its_own_image_pull():
    c = cdh(initdata(https_proxy="http://proxy.example:912", no_proxy="localhost,.svc"))
    assert c["image"]["image_pull_proxy"] == {"https_proxy": "http://proxy.example:912", "no_proxy": "localhost,.svc"}
    assert "image_pull_proxy" not in cdh(initdata())["image"]
