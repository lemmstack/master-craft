"""Tests for canonical serialization and the determinism proof engine."""
import json

from aiharness.determinism import canonical_json, content_hash, prove_determinism


class TestCanonicalJson:
    def test_keys_are_sorted(self):
        assert canonical_json({"b": 1, "a": 2}) == '{"a":2,"b":1}'

    def test_floats_are_rounded_stably(self):
        one = canonical_json({"x": 0.1 + 0.2})
        two = canonical_json({"x": 0.3})
        assert one == two == '{"x":0.3}'

    def test_nested_structures(self):
        payload = {"z": [{"b": 1.23456789, "a": None}], "y": True}
        assert canonical_json(payload) == '{"y":true,"z":[{"a":null,"b":1.2346}]}'

    def test_output_is_valid_json(self):
        payload = {"a": [1, 2.5, "s"], "b": {"c": False}}
        assert json.loads(canonical_json(payload)) == {
            "a": [1, 2.5, "s"],
            "b": {"c": False},
        }

    def test_content_hash_stable(self):
        h1 = content_hash({"a": 1, "b": [2, 3]})
        h2 = content_hash({"b": [2, 3], "a": 1})
        assert h1 == h2
        assert len(h1) == 64  # sha256 hex


class TestProveDeterminism:
    def test_identical_runs_pass(self):
        proof = prove_determinism(lambda: {"score": 42.0}, runs=5)
        assert proof.deterministic is True
        assert proof.runs == 5
        assert len(set(proof.hashes)) == 1

    def test_divergent_runs_fail(self):
        state = {"n": 0}

        def flaky():
            state["n"] += 1
            return {"score": state["n"]}

        proof = prove_determinism(flaky, runs=3)
        assert proof.deterministic is False
        assert len(set(proof.hashes)) == 3

    def test_proof_as_dict(self):
        proof = prove_determinism(lambda: {"v": 1}, runs=2)
        d = proof.as_dict()
        assert d["deterministic"] is True
        assert d["runs"] == 2
        assert isinstance(d["hashes"], list)

    def test_minimum_runs_enforced(self):
        proof = prove_determinism(lambda: {"v": 1}, runs=1)
        assert proof.runs == 2  # clamped to at least 2

