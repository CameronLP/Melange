"""Integrity test for the mini-visualizer settings persistence.

Guards the "single source of truth" invariant: every saved setting must
be either a descriptor attribute (kind_settings.KIND_REGISTRY) or an
explicit entry in HIDDEN_ATTRS (camera / window-level state). A setting
added to a descriptor but forgotten in the save list - or saved after
its control was removed - fails this test.

Runs without PyGObject (kind_settings / mini_viz_settings don't import
gi at module load), and maps the app's `melange` package onto src/ so
`from melange.kind_settings import ...` resolves in the source tree.
"""

import sys
import types
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC))

# The app imports its own modules as `melange.<name>`; for tests we map
# `melange` to src/ so those imports resolve without a Flatpak install.
melange_pkg = types.ModuleType("melange")
melange_pkg.__path__ = [str(SRC)]
sys.modules["melange"] = melange_pkg

from melange.kind_settings import HIDDEN_ATTRS, KIND_REGISTRY, SAVED_SETTINGS  # noqa: E402
from melange.mini_viz_settings import Group, collect_saved_attrs  # noqa: E402


def _iter_settings(items):
    """Yield every Setting in a descriptor list, descending into Groups."""
    for item in items:
        if isinstance(item, Group):
            yield from _iter_settings(item.items)
        else:
            yield item


class SettingsIntegrityTest(unittest.TestCase):

    def test_every_descriptor_attr_is_saved(self):
        descriptor = set(collect_saved_attrs(KIND_REGISTRY))
        missing = descriptor - set(SAVED_SETTINGS)
        self.assertEqual(
            missing, set(),
            f"descriptor attrs not in SAVED_SETTINGS (they'd reset on launch): {sorted(missing)}",
        )

    def test_no_orphaned_saved_attrs(self):
        descriptor = set(collect_saved_attrs(KIND_REGISTRY))
        orphaned = set(SAVED_SETTINGS) - descriptor - set(HIDDEN_ATTRS)
        self.assertEqual(
            orphaned, set(),
            f"saved attrs with no descriptor and not in HIDDEN_ATTRS (stuck settings): {sorted(orphaned)}",
        )

    def test_hidden_attrs_do_not_shadow_descriptors(self):
        descriptor = set(collect_saved_attrs(KIND_REGISTRY))
        overlap = descriptor & set(HIDDEN_ATTRS)
        self.assertEqual(
            overlap, set(),
            f"attrs declared in both a descriptor and HIDDEN_ATTRS: {sorted(overlap)}",
        )

    def test_depends_on_names_a_real_attr(self):
        for kind, get_settings in KIND_REGISTRY.items():
            settings = list(_iter_settings(get_settings()))
            attrs = {s.attr for s in settings}
            for setting in settings:
                if setting.depends_on is not None:
                    self.assertIn(
                        setting.depends_on, attrs,
                        f"{kind}: '{setting.attr}' depends_on unknown attr '{setting.depends_on}'",
                    )


if __name__ == "__main__":
    unittest.main()
