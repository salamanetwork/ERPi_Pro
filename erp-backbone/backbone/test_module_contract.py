import tempfile
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command,CommandError
from django.test import TestCase,Client
from backbone import mfa
from backbone.compatibility import PLATFORM_VERSION,compatible_modules
from backbone.manifest_loader import load_builtin_manifests,merge_manifests
from backbone.registry import MANIFESTS,PERMISSION_METADATA,enabled_modules
from backbone.models import Authenticator


class ModuleContractTests(TestCase):
    def test_declarations_and_shared_metadata(self):
        supported_versions={"0.1","1.0"}
        contract_v1_modules={"expenses","bank_reconciliation","subscriptions","automation","bi_analytics"}
        self.assertTrue(contract_v1_modules<=MANIFESTS.keys())
        for key,manifest in MANIFESTS.items():
            self.assertIn(manifest["contract_version"],supported_versions,key)
            if key in contract_v1_modules:
                self.assertEqual(manifest["contract_version"],"1.0",key)
            self.assertEqual(manifest["dependencies"],manifest["required_dependencies"])
            missing_deps=sorted(set(manifest["dependencies"])-MANIFESTS.keys())
            self.assertEqual(missing_deps,[],f"{key}: missing required dependencies: {', '.join(missing_deps)}")
            for code,item in manifest["permission_definitions"].items():
                self.assertEqual(item["description_ar"],PERMISSION_METADATA[code]["description"]["ar"])
                self.assertEqual(item["description_en"],PERMISSION_METADATA[code]["description"]["en"])
        self.assertTrue({"platform","automation"}<=enabled_modules())

    def test_automation_depends_on_platform(self):
        automation=MANIFESTS["automation"]
        self.assertEqual(automation["dependencies"],["platform"])
        self.assertEqual(automation["required_dependencies"],["platform"])
        self.assertIn("platform",MANIFESTS)

    def test_audit_modules_rejects_unknown_required_dependency(self):
        fake_manifest={
            **MANIFESTS["automation"],
            "id":"broken_dep_mod",
            "dependencies":["unknown_core"],
            "required_dependencies":["unknown_core"],
            "permissions":[],
            "permission_definitions":{},
            "navigation":[],
            "sop_guides":[],
        }
        with patch.dict("backbone.management.commands.audit_modules.MANIFESTS",{"broken_dep_mod":fake_manifest}):
            with self.assertRaises(CommandError) as ctx:
                call_command("audit_modules",stdout=StringIO())
        self.assertIn("broken_dep_mod",str(ctx.exception))
        self.assertIn("unknown_core",str(ctx.exception))

    def test_compatible_modules_dependency_rules(self):
        base={"platform_compatibility":PLATFORM_VERSION}
        sample={
            "core":{**base,"required_dependencies":[]},
            "missing_req":{**base,"required_dependencies":["does_not_exist"]},
            "bad_dep":{"platform_compatibility":"99.9","required_dependencies":[]},
            "mid_dep":{**base,"required_dependencies":["bad_dep"]},
            "leaf_dep":{**base,"required_dependencies":["mid_dep"]},
            "opt_missing":{**base,"required_dependencies":["core"],"optional_dependencies":["missing_optional"]},
        }
        available=compatible_modules(sample)
        self.assertIn("core",available)
        self.assertNotIn("missing_req",available)
        self.assertNotIn("bad_dep",available)
        self.assertNotIn("mid_dep",available)
        self.assertNotIn("leaf_dep",available)
        self.assertIn("opt_missing",available)

    def test_audit_modules_allows_missing_optional_dependency(self):
        fake_manifest={
            **MANIFESTS["automation"],
            "optional_dependencies":["non_existent_optional_module"],
        }
        with patch.dict("backbone.management.commands.audit_modules.MANIFESTS",{"automation":fake_manifest}):
            out=StringIO()
            call_command("audit_modules",stdout=out)
        self.assertIn("contracts passed.",out.getvalue())

    def test_core_cannot_disable(self):
        user=get_user_model().objects.create_superuser("contract-admin")
        self.client.force_login(user)
        device=Authenticator.objects.create(user=user,encrypted_key="test-session-stamp")
        session=self.client.session
        session[mfa.VERIFIED]=mfa.stamp(device)
        session.save()
        self.assertEqual(self.client.get("/admin/modules").status_code,200)
        self.assertEqual(self.client.patch("/api/modules/platform",{"enabled":False},content_type="application/json").status_code,409)
        self.assertIn("platform",enabled_modules())
        self.assertEqual(self.client.patch("/api/modules/supply",{"enabled":True},content_type="application/json").status_code,409)

    def test_command_rejects_existing_name(self):
        with self.assertRaises(CommandError):
            call_command("create_erpi_module","sales",name_en="Example",name_ar="مثال",stdout=StringIO())

    def test_bootstrap_manifest_resolution_and_mixed_chains(self):
        base={"platform_compatibility":PLATFORM_VERSION}
        builtin={
            "platform":{**base,"required_dependencies":[]},
            "hr":{**base,"required_dependencies":[]},
            "accounting":{**base,"required_dependencies":[]},
        }
        extensions={
            "ext_single":{**base,"required_dependencies":["hr"]},
            "ext_multi":{**base,"required_dependencies":["platform","accounting"]},
            "ext_chain":{**base,"required_dependencies":["ext_single","accounting"]},
            "ext_missing":{**base,"required_dependencies":["hr","missing_builtin"]},
            "ext_opt":{**base,"required_dependencies":["ext_chain"],"optional_dependencies":["missing_opt"]},
        }
        merged=merge_manifests(builtin,extensions)
        available=compatible_modules(merged)
        self.assertIn("ext_single",available)
        self.assertIn("ext_multi",available)
        self.assertIn("ext_chain",available)
        self.assertIn("ext_opt",available)
        self.assertNotIn("ext_missing",available)

    def test_duplicate_manifest_ids_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"a.json").write_text('{"id":"dup_mod"}',encoding="utf-8")
            (root/"b.json").write_text('{"id":"dup_mod"}',encoding="utf-8")
            with self.assertRaises(ValueError):
                load_builtin_manifests(root,["a.json","b.json"])
        with self.assertRaises(ValueError):
            merge_manifests({"hr":{"id":"hr"}},{"hr":{"id":"hr"}})

    def test_projects_and_extensions_registered_in_django(self):
        self.assertIn("projects",settings.ERP_COMPATIBLE_EXTENSION_APPS)
        self.assertIn("projects",settings.INSTALLED_APPS)
        self.assertIn("automation",settings.ERP_COMPATIBLE_EXTENSION_APPS)
        self.assertIn("automation",settings.INSTALLED_APPS)
        self.assertIn("hr",MANIFESTS["projects"]["required_dependencies"])
        self.assertIn("hr",MANIFESTS)
        self.assertEqual(MANIFESTS["automation"]["required_dependencies"],["platform"])
        self.assertIn("platform",MANIFESTS)
        project_model=apps.get_model("projects","Project")
        self.assertEqual(project_model._meta.label,"projects.Project")
        expected_compatible=compatible_modules(MANIFESTS)
        for ext_app in settings.ERP_EXTENSION_APPS:
            if ext_app in expected_compatible:
                self.assertIn(ext_app,settings.ERP_COMPATIBLE_EXTENSION_APPS,ext_app)
                self.assertIn(ext_app,settings.INSTALLED_APPS,ext_app)
