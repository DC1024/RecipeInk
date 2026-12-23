import copy
import json
import unittest

from jsonschema import Draft202012Validator as Validator
from pydantic import ValidationError

from app.api.models import Cleanup, CleanupConfirm, ModelRead, Restore, SearchResult
from app.api.routes import catalogue
from app.display.snapshot import Snapshot
from app.domain.catalog import Catalog, builtin_catalog
from app.domain.display import Confirm, DeviceProfile, Manifest, NextFrame
from app.domain.recipe import Recipe
from tests.test_examples import fixture
from tools.export_contracts import ROOT, STANDALONE, artifacts, openapi


def schema(name):
    return json.loads((ROOT / "contracts" / (name + ".v1.schema.json")).read_text())


def snapshot():
    f = fixture("party")
    settings = f["confirm"]
    pages = []
    frames = []
    for n, kind in enumerate(f["expected"]["kinds"], 1):
        page = dict(page=n, kind=kind, width=480, height=800,
                    item_positions=[n-2] if n > 2 else [1, 2, 3])
        pages.append(page)
        frames.append({**page, "url": f"/api/device/frame?batch=b42&page={n}",
                       "format": "png_bw", "size_bytes": 1000, "sha256": "1" * 64,
                       "width": 800, "height": 480})
    return dict(batch="b42", target_id=settings["target_id"], target_revision=1,
                items=[dict(**s, doc=d) for s, d in zip(settings["items"], f["docs"], strict=True)],
                plan=dict(schema_version=1, pages=pages, language="zh-CN",
                          profile={**fixture("device")["profile"], "transport": "pull",
                                   "input": "short_long", "wake": "manual", "local_pages": 5,
                                   "atomic_batch": True},
                          slots=[], renderer_version="r1", template_version="t1", font_revision="cjk1",
                          options={k: v for k, v in settings.items()
                                   if k not in ("items", "preview_id", "target_id")},
                          manifest=dict(**f["next"], frames=frames)))


class Contracts(unittest.TestCase):
    def test_generated_files_are_current(self):
        for name, content in artifacts():
            self.assertEqual((ROOT / name).read_text(), content, name)

    def test_schema_and_examples(self):
        for name in STANDALONE:
            Validator.check_schema(schema(name))
        for key in ("complex_tea", "godfather", "iced_pour", "missing"):
            Validator(schema("recipe")).validate(fixture(key)["doc"])
        data = fixture("party")
        for name, value in [
            ("display-confirm", data["confirm"]), ("next-frame", data["next"]),
            ("device-profile", fixture("device")["profile"]),
            ("catalog", builtin_catalog().model_dump(mode="json")),
            ("display-snapshot", snapshot()),
        ]:
            Validator(schema(name)).validate(value)
            STANDALONE[name].model_validate(value)

    def test_baseline_examples_round_trip(self):
        import re
        source = (ROOT / "docs/baseline-v2.0.md").read_text()
        examples = [json.loads(v) for v in re.findall(r"```json\n(.+?)\n```", source, re.S)]
        self.assertEqual(examples, [fixture("godfather")["doc"], fixture("device")["profile"],
                                    fixture("party")["next"], fixture("party")["confirm"]])
        for typ, data in zip((Recipe, DeviceProfile, NextFrame, Confirm), examples, strict=True):
            self.assertEqual(typ.model_validate(data).model_dump(mode="json", exclude_unset=True), data)

    def test_openapi_references_and_parameters(self):
        import re
        spec = openapi()
        ops = catalogue()
        self.assertEqual(len(set(o.name for o in ops)), len(ops))
        self.assertEqual(sum(map(len, spec["paths"].values())), len(ops))

        def check_refs(node):
            if isinstance(node, list):
                for item in node:
                    check_refs(item)
            if isinstance(node, dict):
                if "$ref" in node:
                    ref = node["$ref"]
                    self.assertTrue(ref.startswith("#/components/"))
                    resolved = spec
                    for key in ref.split("/")[1:]:
                        resolved = resolved[key]
                for value in node.values():
                    check_refs(value)

        check_refs(spec)
        for op in ops:
            entry = spec["paths"][op.path][op.method.lower()]
            keys = {p["name"] for p in entry["parameters"] if p["in"] == "path" and p["required"]}
            self.assertEqual(keys, set(re.findall(r"{(\w+)}", op.path)))
            for status in ["204", "304"]:
                self.assertNotIn("content", entry["responses"].get(status, {}))
        responses = spec["paths"]["/api/device/next"]["get"]["responses"]
        for status in ("200", "304"):
            self.assertIn("ETag", responses[status]["headers"])

    def test_privilege_matrix_and_public_data(self):
        for op in catalogue():
            if op.method != "GET" and op.name not in {"setup", "login", "pair"}:
                self.assertEqual(op.access, "admin", op.name)
            if "/versions" in op.path or "/preferences" in op.path or "/settings" in op.path:
                self.assertEqual(op.access, "admin")
            if op.path.startswith("/api/device/") and op.name != "pair":
                self.assertEqual(op.access, "device")
            if "{token}" in op.path:
                self.assertEqual(op.access, "screen")
            if op.access in {"public", "optional", "screen", "device"} and isinstance(op.result, type):
                fields = str(op.result.model_json_schema())
                for field in ("private_notes", "stars", "api_key", "password", "token_digest"):
                    self.assertNotIn(field, fields)
        with self.assertRaises(ValidationError):
            ModelRead(config=None, api_key="forbidden")

    def test_literal_types_and_cleanup_boundaries(self):
        for bad in (True, "1", 1.0):
            with self.assertRaises(ValidationError):
                Recipe(name="x", schema_version=bad)
        for bad in (False, 1, "yes"):
            with self.assertRaises(ValidationError):
                Restore(preview_id="p", confirm_replace=bad)
        for body in (dict(scope="one"), dict(scope="all", recipe_id=1),
                     dict(scope="one", recipe_id=1, purpose="change_limit")):
            with self.assertRaises(ValidationError):
                Cleanup(keep=1, **body)
        with self.assertRaises(ValidationError):
            CleanupConfirm(keep=1, scope="all", purpose="change_limit", preview_id="p")

    def test_limit_candidates_and_catalog_references(self):
        example = dict(candidate_id="x", variant_label="a", doc=fixture("godfather")["doc"],
                       missing_keys=[])
        self.assertEqual(SearchResult(candidates=[]).candidates, ())
        with self.assertRaises(ValidationError):
            SearchResult(candidates=[example] * 4)
        with self.assertRaises(ValidationError):
            Catalog(schema_version=1, slots=[], tags=[], rules=[dict(all_of=["a"], suggest=["b"])])

    def test_single_frame_and_blocked_preview(self):
        from app.domain.display import Preview
        data = snapshot()
        plan = data["plan"]
        plan["profile"] = fixture("device")["profile"]
        del plan["manifest"]
        with self.assertRaises(ValidationError):
            Snapshot.model_validate(data)
        plan["options"].update(start_page=1, selected_page=2)
        plan["pages"] = [{**plan["pages"][1], "page": 1}]
        self.assertEqual(Snapshot.model_validate(data).plan.pages[0].kind, "prep")
        blocked = dict(preview_id="failed", pages=[], issues=[], can_save=False,
                       expires_at="2026-01-01T00:00:00Z")
        with self.assertRaises(ValidationError):
            Preview.model_validate(blocked)
        blocked["issues"] = [dict(code="overflow", message_key="preview.overflow")]
        self.assertFalse(Preview.model_validate(blocked).can_save)

    def test_manifest_invariants(self):
        data = snapshot()["plan"]["manifest"]
        Manifest.model_validate(data)
        bad = copy.deepcopy(data)
        bad["frames"][0]["controls"] = [
            dict(action="jump", destination=9, left=0, top=0, width=50, height=25)]
        for changed in [bad, {**data, "frames": data["frames"][:-1]}, {**data, "start_page": 6},
                        {**data, "image_url": "https://example.invalid/frame"},
                        {**data, "frames": data["frames"][::-1]}]:
            with self.assertRaises(ValidationError):
                Manifest.model_validate(changed)

    def test_snapshot_rejects_unreachable_or_mismatched_output(self):
        for path, value in [
            (("profile", "input"), "short"),
            (("profile", "transport"), "none"),
            (("options", "selected_page"), 2),
            (("manifest", "frames", 1, "width"), 480),
            (("pages", 0, "item_positions"), [4]),
            (("pages", 0, "summary"), True),
            (("pages", 0, "height"), 480),
        ]:
            data = snapshot()
            parent = data["plan"]
            for key in path[:-1]:
                parent = parent[key]
            parent[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValidationError):
                Snapshot.model_validate(data)
