# SPDX-License-Identifier: GPL-2.0-only
"""
Bone naming normalization, RNA FCurve path parsing, and automatic armature
bone-matching utilities for OptiTrack Motive live and offline retargeting.
"""

import os
import re
import bpy

from .auto_detect_lists.bones import build_default_alias_table

default_bone_aliases = {}
custom_bone_aliases = {}
merged_bone_aliases = {}

_POSE_BONE_PATH_RE = re.compile(
    r'^pose\.bones\[(?:"((?:[^"\\]|\\.)*)"|\'((?:[^\'\\]|\\.)*)\')\]'
)
_BONE_DELIMITERS_RE = re.compile(r'[_:\-\.\s/"\'\\|]+')
_TRAILING_DELIM_RE = re.compile(r'[_:\-\.\s/"\'\\|]')
_DIRECTIONAL_TOKENS = {"l", "r", "left", "right"}

_KNOWN_RIG_PREFIXES = (
    "mixamorig:",
    "cc_base_",
    "j_bip_c_",
    "j_bip_",
    "valvebiped_",
    "character1_",
    "armature|",
    "optitrack_",
    "motive_",
    "skeleton_",
    "joint_",
    "bone_",
    "def_",
    "def-",
    "bip001_",
    "bip01_",
    "bip1_",
)


def refresh_merged_aliases():
    """Rebuilds merged alias table with custom user aliases taking priority."""
    global merged_bone_aliases
    merged = {}
    all_keys = list(default_bone_aliases.keys())
    for key in custom_bone_aliases.keys():
        if key not in default_bone_aliases:
            all_keys.append(key)

    for key in all_keys:
        combined = []
        for alias in custom_bone_aliases.get(key, ()):
            low = alias.lower()
            if low not in combined:
                combined.append(low)
        for alias in default_bone_aliases.get(key, ()):
            low = alias.lower()
            if low not in combined:
                combined.append(low)
        merged[key] = combined

    merged_bone_aliases = merged


def load_detection_lists():
    """Loads built-in canonical aliases and merges saved custom schemes."""
    global default_bone_aliases, custom_bone_aliases
    from .custom_schemes_manager import load_custom_schemes

    default_bone_aliases = build_default_alias_table()
    custom_bone_aliases = load_custom_schemes()
    refresh_merged_aliases()


def normalize_bone_token(name):
    """Normalizes delimiters, strips common rig namespaces/suffixes, and lowercases."""
    cleaned = name.strip().lower()
    for ch in (" ", "-", ".", ":"):
        if ch != ":":
            cleaned = cleaned.replace(ch, "_")

    while "__" in cleaned:
        cleaned = cleaned.replace("__", "_")
    cleaned = cleaned.lstrip("_")

    for prefix in _KNOWN_RIG_PREFIXES:
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :]
            break

    cleaned = cleaned.replace(":", "_")
    while "__" in cleaned:
        cleaned = cleaned.replace("__", "_")

    if cleaned.endswith("_jnt"):
        cleaned = cleaned[:-4]
    elif cleaned.endswith("_bn") or cleaned.endswith("_end"):
        pass

    parts = cleaned.split("_")
    if len(parts) > 1 and parts[0].isdigit():
        cleaned = "_".join(parts[1:])

    return cleaned.strip("_")


def extract_bone_name_from_data_path(data_path):
    """
    Safely extracts and unescapes the pose bone name from a Blender FCurve RNA data_path.
    Handles quotes, backslashes, brackets, colons, spaces, and any special characters.
    """
    if not data_path:
        return ""
    match = _POSE_BONE_PATH_RE.match(data_path)
    if not match:
        return ""
    raw_name = match.group(1) if match.group(1) is not None else match.group(2)
    return re.sub(r"\\(.)", r"\1", raw_name)


def iter_action_fcurves(armature):
    """
    Returns all FCurves for an armature's active Action, supporting both legacy
    action.fcurves and Blender 4.4+/5.0 slotted Action channelbags.
    """
    if not armature or not armature.animation_data or not armature.animation_data.action:
        return []

    action = armature.animation_data.action
    if hasattr(action, "fcurves"):
        try:
            fcurves = list(action.fcurves)
            if fcurves:
                return fcurves
        except Exception:
            pass

    if hasattr(action, "layers"):
        slot = getattr(armature.animation_data, "action_slot", None)
        collected = []
        for layer in action.layers:
            for strip in getattr(layer, "strips", []):
                if slot is not None and hasattr(strip, "channelbag"):
                    bag = strip.channelbag(slot)
                    if bag and hasattr(bag, "fcurves"):
                        collected.extend(bag.fcurves)
                elif hasattr(strip, "channelbags"):
                    for bag in strip.channelbags:
                        if hasattr(bag, "fcurves"):
                            collected.extend(bag.fcurves)
        return collected

    return []


def _get_all_known_bone_values():
    known = set()
    for key, values in merged_bone_aliases.items():
        known.add(key.lower())
        for val in values:
            known.add(val.lower())
    return known


def compute_common_bone_prefix(bone_names, known_bone_values=None):
    """
    Detects a shared skeleton/namespace prefix across bone names in an armature
    (e.g. 'Kel1_TR25"a_', 'mixamorig:', 'Actor 1 - ', or delimiter-less 'Actor1').
    Never strips directional prefixes such as 'Left', 'Right', 'L_', or 'R_'.
    """
    valid_names = [n for n in bone_names if n]
    if len(valid_names) < 2:
        return ""

    prefix_counts = {}
    for name in valid_names:
        seen_for_bone = set()
        for match in _TRAILING_DELIM_RE.finditer(name):
            end_idx = match.end()
            if end_idx >= len(name):
                continue
            prefix = name[:end_idx]
            if prefix in seen_for_bone:
                continue
            seen_for_bone.add(prefix)

            tokens = [t.lower() for t in _BONE_DELIMITERS_RE.split(prefix) if t]
            if not tokens or tokens[-1] in _DIRECTIONAL_TOKENS:
                continue

            prefix_counts[prefix] = prefix_counts.get(prefix, 0) + 1

    min_count = len(valid_names) if len(valid_names) == 2 else max(3, int(len(valid_names) * 0.6))
    best_delim_prefix = ""
    for prefix, count in prefix_counts.items():
        if count >= min_count and len(prefix) > len(best_delim_prefix):
            best_delim_prefix = prefix

    if best_delim_prefix:
        return best_delim_prefix

    lcp = os.path.commonprefix(valid_names)
    if lcp and lcp.lower() not in _DIRECTIONAL_TOKENS:
        if known_bone_values is None:
            known_bone_values = _get_all_known_bone_values()
        matched_after_strip = 0
        for name in valid_names:
            remainder = name[len(lcp) :]
            if remainder and (
                remainder.lower() in known_bone_values
                or normalize_bone_token(remainder) in known_bone_values
            ):
                matched_after_strip += 1
        if matched_after_strip >= min(3, len(valid_names)):
            return lcp

    return ""


def build_bone_name_candidates(bone_name, common_prefix=""):
    """
    Generates ordered, deduplicated normalized candidate strings for matching
    a bone name against merged_bone_aliases regardless of user prefix or punctuation.
    """
    candidates = []

    def _add(val):
        if val and val not in candidates:
            candidates.append(val)

    if common_prefix and bone_name.startswith(common_prefix):
        stripped = bone_name[len(common_prefix) :]
        if stripped:
            _add(stripped.lower())
            _add(normalize_bone_token(stripped))

    _add(bone_name.lower())
    _add(normalize_bone_token(bone_name))

    tokens = [t for t in _BONE_DELIMITERS_RE.split(bone_name) if t]
    if len(tokens) > 1:
        for idx in range(1, len(tokens)):
            sub_under = "_".join(tokens[idx:])
            _add(sub_under.lower())
            _add(normalize_bone_token(sub_under))
            sub_joined = "".join(tokens[idx:])
            _add(sub_joined.lower())

    return candidates


def detect_bone(armature_obj, canonical_key, bone_name_source=None):
    """Finds the best matching PoseBone name on armature_obj for a canonical key."""
    if not armature_obj or armature_obj.type != "ARMATURE":
        return ""

    if not merged_bone_aliases:
        load_detection_lists()

    fallback_name = bone_name_source or canonical_key
    target_prefix = compute_common_bone_prefix([b.name for b in armature_obj.pose.bones])

    custom_aliases = custom_bone_aliases.get(canonical_key, ())
    if custom_aliases:
        alias_set = {a.lower() for a in custom_aliases}
        for bone in armature_obj.pose.bones:
            if bone.name.lower() in alias_set:
                return bone.name

    aliases = merged_bone_aliases.get(canonical_key, ())
    if aliases:
        alias_set = set(aliases)
        for bone in armature_obj.pose.bones:
            candidates = build_bone_name_candidates(bone.name, target_prefix)
            if any(c in alias_set for c in candidates):
                return bone.name

    fallback_low = fallback_name.lower()
    for bone in armature_obj.pose.bones:
        if bone.name.lower() == fallback_low:
            return bone.name

    return ""


def get_source_armature():
    if hasattr(bpy.context.scene, "motive_retargeting_armature_source"):
        return bpy.context.scene.motive_retargeting_armature_source
    return None


def get_target_armature():
    if hasattr(bpy.context.scene, "motive_retargeting_armature_target"):
        return bpy.context.scene.motive_retargeting_armature_target
    return None


def _map_spine_chain(spines_source, spines_target):
    """Distributes source spine bones cleanly onto target spine/chest bones."""
    if not spines_source or not spines_target:
        return {}
    mapping = {spines_source[0]: spines_target[0]}
    for idx, src_spine in enumerate(reversed(spines_source[1:]), start=1):
        if idx <= len(spines_target) - 1:
            mapping[src_spine] = spines_target[-idx]
    return mapping


def detect_retarget_bones():
    """
    Matches animated bones from the source armature to pose bones on the target armature.
    Returns: {source_bone_name: (target_bone_name, canonical_key)}
    """
    if not merged_bone_aliases:
        load_detection_lists()

    armature_source = get_source_armature()
    armature_target = get_target_armature()
    if not armature_source or not armature_target:
        return {}
    if not armature_source.animation_data or not armature_source.animation_data.action:
        return {}

    source_fcurves = iter_action_fcurves(armature_source)
    animated_bones = []
    for fc in source_fcurves:
        extracted = extract_bone_name_from_data_path(fc.data_path)
        if extracted and extracted not in animated_bones:
            animated_bones.append(extracted)

    known_values = _get_all_known_bone_values()
    source_prefix = compute_common_bone_prefix(
        animated_bones or [b.name for b in armature_source.pose.bones],
        known_bone_values=known_values,
    )
    target_prefix = compute_common_bone_prefix(
        [b.name for b in armature_target.pose.bones],
        known_bone_values=known_values,
    )

    hip_aliases = set(merged_bone_aliases.get("hip", ()))
    has_source_hip = any(
        any(c in hip_aliases or c == "hip" for c in build_bone_name_candidates(b, source_prefix))
        for b in animated_bones
    )
    if not has_source_hip:
        obj_candidates = build_bone_name_candidates(armature_source.name, source_prefix)
        has_obj_anim = any(not fc.data_path.startswith("pose.bones") for fc in source_fcurves)
        if any("hip" in c or c in hip_aliases for c in obj_candidates) or has_obj_anim:
            animated_bones.insert(0, armature_source.name)

    retargeting_dict = {}
    spines_source = []
    claimed_keys = set()
    spine_aliases = set(merged_bone_aliases.get("spine", ()))

    for bone_name in animated_bones:
        candidates = build_bone_name_candidates(bone_name, source_prefix)
        matched_key = ""

        for canonical_key, aliases in merged_bone_aliases.items():
            if canonical_key == "chest" or canonical_key in claimed_keys:
                continue
            alias_set = set(aliases)
            key_low = canonical_key.lower()
            if any(c in alias_set or c == key_low for c in candidates):
                matched_key = canonical_key
                if matched_key != "spine":
                    claimed_keys.add(matched_key)
                break

        retargeting_dict[bone_name] = ("", matched_key)
        if not matched_key:
            continue

        is_custom_spine = (
            matched_key.startswith("custom_bone_")
            and normalize_bone_token(matched_key[len("custom_bone_") :]) in spine_aliases
        )
        if matched_key == "spine" or is_custom_spine:
            spines_source.append(bone_name)
            if matched_key == "spine":
                continue

        target_bone = detect_bone(armature_target, matched_key, bone_name_source=bone_name)
        retargeting_dict[bone_name] = (target_bone, matched_key)

    spines_target = [
        bone.name
        for bone in armature_target.pose.bones
        if any(c in spine_aliases for c in build_bone_name_candidates(bone.name, target_prefix))
    ]
    spine_map = _map_spine_chain(spines_source, spines_target)
    for src_spine, tgt_spine in spine_map.items():
        if src_spine in retargeting_dict and not retargeting_dict[src_spine][0]:
            retargeting_dict[src_spine] = (tgt_spine, retargeting_dict[src_spine][1])

    return retargeting_dict
