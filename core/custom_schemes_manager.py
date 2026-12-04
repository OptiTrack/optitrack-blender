# SPDX-License-Identifier: GPL-2.0-only
"""Persistence helpers for user-defined character bone naming schemes."""

import json
import pathlib
import bpy

from . import detection_manager

DEFAULT_SCHEME_PATH = (
    pathlib.Path(__file__).resolve().parent.parent
    / "resources"
    / "custom_bones"
    / "custom_bone_list.json"
)
SCHEME_FORMAT = "optitrack_motive_bone_schemes"
SCHEME_VERSION = 1


def _normalize_scheme_map(raw_bones):
    cleaned = {}
    if not isinstance(raw_bones, dict):
        return cleaned
    for key, aliases in raw_bones.items():
        if not isinstance(aliases, list):
            continue
        unique_aliases = []
        for alias in aliases:
            if not isinstance(alias, str):
                continue
            low = alias.strip().lower()
            if low and low not in unique_aliases:
                unique_aliases.append(low)
        if unique_aliases:
            cleaned[str(key)] = unique_aliases
    return cleaned


def load_custom_schemes(file_path=DEFAULT_SCHEME_PATH):
    """Loads custom bone alias mappings from a JSON scheme file."""
    path = pathlib.Path(file_path)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}

    if not isinstance(payload, dict):
        return {}
    if payload.get("format") != SCHEME_FORMAT and payload.get("motive_custom_names") is None:
        return {}
    return _normalize_scheme_map(payload.get("bones", {}))


def save_custom_schemes(schemes, file_path=DEFAULT_SCHEME_PATH):
    """Writes normalized custom bone alias mappings to a JSON file."""
    path = pathlib.Path(file_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "format": SCHEME_FORMAT,
        "version": SCHEME_VERSION,
        "bones": _normalize_scheme_map(schemes),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")


def _persist_and_reload():
    save_custom_schemes(detection_manager.custom_bone_aliases)
    detection_manager.load_detection_lists()


def record_live_bone_override(canonical_key, selected_bone, previous_detected=""):
    """Records a user's manual live-actor bone override into the custom scheme map."""
    if not canonical_key or not selected_bone:
        return

    custom_map = detection_manager.custom_bone_aliases
    aliases = list(custom_map.get(canonical_key, []))

    prev_low = (previous_detected or "").strip().lower()
    if prev_low:
        aliases = [a for a in aliases if a.lower() != prev_low]

    sel_low = selected_bone.strip().lower()
    aliases = [a for a in aliases if a.lower() != sel_low]
    aliases.insert(0, sel_low)
    custom_map[canonical_key] = aliases


def record_retarget_overrides(scene=None):
    """Captures manual retarget bone overrides from the active Bone List UI."""
    active_scene = scene or getattr(bpy.context, "scene", None)
    if active_scene is None:
        return False

    armature_target = detection_manager.get_target_armature()
    bone_list = getattr(active_scene, "motive_retargeting_bone_list", None)
    if not armature_target or not bone_list:
        return False

    auto_matches = detection_manager.detect_retarget_bones()
    custom_map = detection_manager.custom_bone_aliases
    changed = False

    for item in bone_list:
        src_name = (item.bone_name_source or "").strip()
        tgt_name = (item.bone_name_target or "").strip()
        if not src_name or not tgt_name:
            continue

        auto_target, auto_key = auto_matches.get(src_name, ("", ""))
        if auto_target == tgt_name:
            continue

        src_low = src_name.lower()
        tgt_low = tgt_name.lower()

        if auto_key and auto_key != "spine":
            existing = list(custom_map.get(auto_key, []))
            auto_tgt_low = auto_target.lower()
            if auto_tgt_low in existing:
                if auto_key.startswith("custom_bone_") and len(existing) == 2:
                    custom_map.pop(auto_key, None)
                    changed = True
                else:
                    existing = [a for a in existing if a != auto_tgt_low]
                    custom_map[auto_key] = existing
                    detection_manager.refresh_merged_aliases()
                    refreshed = detection_manager.detect_retarget_bones()
                    new_tgt, _ = refreshed.get(src_name, ("", ""))
                    if new_tgt.lower() == tgt_low:
                        changed = True
                        continue

            updated = [a for a in custom_map.get(auto_key, []) if a != tgt_low]
            updated.insert(0, tgt_low)
            custom_map[auto_key] = updated
            changed = True
        else:
            custom_map["custom_bone_" + src_low] = [src_low, tgt_low]
            changed = True

    if changed:
        _persist_and_reload()
    return changed


def merge_scheme_file(filepath):
    """Imports and merges custom bone schemes from an external JSON file."""
    imported = load_custom_schemes(pathlib.Path(filepath))
    if not imported:
        return False

    custom_map = detection_manager.custom_bone_aliases
    for key, existing in custom_map.items():
        merged = list(imported.get(key, []))
        for alias in existing:
            if alias not in merged:
                merged.append(alias)
        imported[key] = merged

    detection_manager.custom_bone_aliases = imported
    _persist_and_reload()
    return True


def export_scheme_file(filepath):
    """Exports active custom bone schemes to the specified JSON path."""
    if not detection_manager.custom_bone_aliases:
        return None
    out_path = pathlib.Path(filepath)
    save_custom_schemes(detection_manager.custom_bone_aliases, file_path=out_path)
    return out_path.name


def reset_custom_schemes():
    """Clears all saved custom bone schemes and reloads default aliases."""
    detection_manager.custom_bone_aliases = {}
    _persist_and_reload()
