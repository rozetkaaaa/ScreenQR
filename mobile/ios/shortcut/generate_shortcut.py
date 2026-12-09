#!/usr/bin/env python3
"""Generate a structurally valid Apple Shortcuts binary plist (`ScreenQR-BackTap.shortcut`).

Workflow implemented inside the generated shortcut (zero App Store required):
  1. Take Screenshot (`is.workflow.actions.takescreenshot`)
  2. Store temporary screenshot reference (`TempScreenshot`)
  3. Detect QR codes natively (`is.workflow.actions.detect.qrcode`)
  4. Count detected QR payloads (`is.workflow.actions.count`)
  5. If count > 0:
       - If count > 1 -> Choose from List (`is.workflow.actions.choosefromlist`)
       - Copy chosen payload to Clipboard (`is.workflow.actions.setclipboard`)
       - Show instant confirmation Notification (`is.workflow.actions.notification`)
       - If payload starts with `https://` -> Open URL (`is.workflow.actions.openurl`)
         (Dangerous `javascript:`, `data:`, `file://`, and plain `http://` are NEVER auto-opened.)
     Else:
       - Show "No QR code found" notification
  6. Delete temporary screenshot (`is.workflow.actions.deletephotos`) to avoid Camera Roll spam.

Note on iOS 15+ Shortcut Signing:
  Apple Shortcuts on iOS 15+ requires `.shortcut` files imported from files/web to be signed
  on macOS via:
      shortcuts sign --mode anyone \\
        --input ScreenQR-BackTap.shortcut \\
        --output ScreenQR-BackTap-signed.shortcut
  Users without a Mac can recreate the exact same 4-block Shortcut manually in 20 seconds
  following `INSTALL_IOS.html`.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import plistlib
import sys
import uuid
from typing import Any

# Deterministic namespace so repeated runs produce identical, clean diffs.
_NS = uuid.UUID("6f7a8b9c-4d3e-4f21-9a10-5c8e3d1b7a01")


def _det_uuid(label: str) -> str:
    return str(uuid.uuid5(_NS, label)).upper()


def _action_output_var(output_uuid: str, output_name: str) -> dict[str, Any]:
    return {
        "Value": {
            "OutputName": output_name,
            "OutputUUID": output_uuid,
            "Type": "ActionOutput",
        },
        "WFSerializationType": "WFTextTokenAttachment",
    }


def _named_var(name: str) -> dict[str, Any]:
    return {
        "Value": {
            "Type": "Variable",
            "VariableName": name,
        },
        "WFSerializationType": "WFTextTokenAttachment",
    }


def _token_string_with_var(prefix: str, var_name: str, suffix: str = "") -> dict[str, Any]:
    """Build a WFTextTokenString embedding a named Shortcut variable at the U+FFFC placeholder."""
    placeholder = "\ufffc"
    full_text = f"{prefix}{placeholder}{suffix}"
    pos = len(prefix)
    return {
        "Value": {
            "attachmentsByRange": {
                f"{{{pos}, 1}}": {
                    "Type": "Variable",
                    "VariableName": var_name,
                }
            },
            "string": full_text,
        },
        "WFSerializationType": "WFTextTokenString",
    }


def build_shortcut_plist() -> dict[str, Any]:
    """Construct the complete Apple Shortcuts workflow dictionary."""
    uuid_screenshot = _det_uuid("action.takescreenshot")
    uuid_detect_qr = _det_uuid("action.detect.qrcode")
    uuid_count = _det_uuid("action.count")
    uuid_choose = _det_uuid("action.choosefromlist")

    grp_found = _det_uuid("group.if.found")
    grp_multi = _det_uuid("group.if.multiple")
    grp_https = _det_uuid("group.if.https")

    actions: list[dict[str, Any]] = [
        # 0. Helpful header comment visible inside the Shortcuts editor
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.comment",
            "WFWorkflowActionParameters": {
                "WFCommentActionText": (
                    "ScreenQR Instant Back Tap / Action Button Scanner\n"
                    "1) Takes a screenshot -> 2) Detects QR code(s) locally -> "
                    "3) Lets you pick if multiple -> 4) Copies to clipboard & opens safe HTTPS links -> "
                    "5) Cleans up temporary screenshot (zero Camera Roll spam).\n"
                    "Assign in Settings -> Accessibility -> Touch -> Back Tap (or Action Button)."
                )
            },
        },
        # 1. Take Screenshot
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.takescreenshot",
            "WFWorkflowActionParameters": {
                "CustomOutputName": "ScreenQR Screenshot",
                "UUID": uuid_screenshot,
            },
        },
        # 2. Save screenshot handle in a variable so we can scan AND clean it up
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.setvariable",
            "WFWorkflowActionParameters": {
                "WFInput": _action_output_var(uuid_screenshot, "ScreenQR Screenshot"),
                "WFVariableName": "TempScreenshot",
            },
        },
        # 3. Detect QR codes natively via iOS Shortcuts action
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.detect.qrcode",
            "WFWorkflowActionParameters": {
                "CustomOutputName": "Detected QR",
                "UUID": uuid_detect_qr,
                "WFInput": _named_var("TempScreenshot"),
            },
        },
        # 4. Count how many QR payloads were detected
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.count",
            "WFWorkflowActionParameters": {
                "CustomOutputName": "QR Count",
                "Input": _action_output_var(uuid_detect_qr, "Detected QR"),
                "UUID": uuid_count,
                "WFCountType": "Items",
            },
        },
        # 5. IF QR Count > 0
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.conditional",
            "WFWorkflowActionParameters": {
                "GroupingIdentifier": grp_found,
                "WFCondition": 2,  # Is Greater Than
                "WFControlFlowMode": 0,  # Start If
                "WFInput": {
                    "Type": "Variable",
                    "Variable": _action_output_var(uuid_count, "QR Count"),
                },
                "WFNumberValue": 0,
            },
        },
        # 6. Nested IF QR Count > 1 -> Choose from List
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.conditional",
            "WFWorkflowActionParameters": {
                "GroupingIdentifier": grp_multi,
                "WFCondition": 2,  # Is Greater Than
                "WFControlFlowMode": 0,
                "WFInput": {
                    "Type": "Variable",
                    "Variable": _action_output_var(uuid_count, "QR Count"),
                },
                "WFNumberValue": 1,
            },
        },
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.choosefromlist",
            "WFWorkflowActionParameters": {
                "CustomOutputName": "Chosen QR",
                "UUID": uuid_choose,
                "WFChooseFromListActionPrompt": "ScreenQR: Выберите QR-код / Choose QR Code",
                "WFChooseFromListActionSelectMultiple": False,
                "WFInput": _action_output_var(uuid_detect_qr, "Detected QR"),
            },
        },
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.setvariable",
            "WFWorkflowActionParameters": {
                "WFInput": _action_output_var(uuid_choose, "Chosen QR"),
                "WFVariableName": "SelectedQR",
            },
        },
        # ELSE (single QR detected)
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.conditional",
            "WFWorkflowActionParameters": {
                "GroupingIdentifier": grp_multi,
                "WFControlFlowMode": 1,  # Otherwise
            },
        },
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.setvariable",
            "WFWorkflowActionParameters": {
                "WFInput": _action_output_var(uuid_detect_qr, "Detected QR"),
                "WFVariableName": "SelectedQR",
            },
        },
        # END IF (multiple QR)
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.conditional",
            "WFWorkflowActionParameters": {
                "GroupingIdentifier": grp_multi,
                "WFControlFlowMode": 2,  # End If
            },
        },
        # 7. Copy selected QR payload to clipboard immediately
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.setclipboard",
            "WFWorkflowActionParameters": {
                "WFInput": _named_var("SelectedQR"),
                "WFLocalOnly": False,
            },
        },
        # 8. Show instant notification with decoded text
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.notification",
            "WFWorkflowActionParameters": {
                "WFNotificationActionBody": _token_string_with_var("Скопировано / Copied: ", "SelectedQR"),
                "WFNotificationActionSound": True,
                "WFNotificationActionTitle": "ScreenQR",
            },
        },
        # 9. Safety gate: auto-open ONLY https:// links (blocks javascript:/data:/file:// & plain http://)
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.conditional",
            "WFWorkflowActionParameters": {
                "GroupingIdentifier": grp_https,
                "WFCondition": 8,  # Begins With
                "WFConditionalActionString": "https://",
                "WFControlFlowMode": 0,
                "WFInput": {
                    "Type": "Variable",
                    "Variable": _named_var("SelectedQR"),
                },
            },
        },
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.openurl",
            "WFWorkflowActionParameters": {
                "WFInput": _named_var("SelectedQR"),
            },
        },
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.conditional",
            "WFWorkflowActionParameters": {
                "GroupingIdentifier": grp_https,
                "WFControlFlowMode": 2,
            },
        },
        # ELSE (count == 0 -> No QR found)
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.conditional",
            "WFWorkflowActionParameters": {
                "GroupingIdentifier": grp_found,
                "WFControlFlowMode": 1,
            },
        },
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.notification",
            "WFWorkflowActionParameters": {
                "WFNotificationActionBody": "QR-код на экране не найден / No QR code found on screen",
                "WFNotificationActionSound": False,
                "WFNotificationActionTitle": "ScreenQR",
            },
        },
        # END IF (count > 0)
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.conditional",
            "WFWorkflowActionParameters": {
                "GroupingIdentifier": grp_found,
                "WFControlFlowMode": 2,
            },
        },
        # 10. Clean up temporary screenshot reference so Camera Roll never gets spammed
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.deletephotos",
            "WFWorkflowActionParameters": {
                "photos": _named_var("TempScreenshot"),
            },
        },
    ]

    return {
        "WFWorkflowActions": actions,
        "WFWorkflowClientVersion": "2605.0.5",
        "WFWorkflowHasOutputFallback": False,
        "WFWorkflowHasShortcutInputVariables": False,
        "WFWorkflowIcon": {
            "WFWorkflowIconGlyphNumber": 61440,
            "WFWorkflowIconStartColor": 4274264319,  # Teal / Cyan accent
        },
        "WFWorkflowImportQuestions": [],
        "WFWorkflowInputContentItemClasses": [
            "WFImageContentItem",
            "WFPhotoMediaContentItem",
            "WFURLContentItem",
        ],
        "WFWorkflowMinimumClientVersion": 900,
        "WFWorkflowMinimumClientVersionString": "900",
        "WFWorkflowNoInputBehavior": {
            "Name": "WFWorkflowNoInputBehaviorShowError",
            "Parameters": {},
        },
        "WFWorkflowOutputContentItemClasses": [
            "WFStringContentItem",
            "WFURLContentItem",
        ],
        "WFWorkflowTypes": [
            "NCWidget",
            "ActionExtension",
            "QuickActions",
        ],
    }


def validate_shortcut_bytes(raw_bytes: bytes) -> dict[str, Any]:
    """Parse binary plist and assert structural integrity of all Shortcut control flows."""
    if not raw_bytes.startswith(b"bplist00"):
        raise ValueError("Generated shortcut does not have a valid Apple binary plist header (bplist00).")

    parsed = plistlib.loads(raw_bytes)
    if not isinstance(parsed, dict):
        raise ValueError("Top-level shortcut plist must be a dictionary.")

    actions = parsed.get("WFWorkflowActions")
    if not isinstance(actions, list) or not actions:
        raise ValueError("WFWorkflowActions must be a non-empty list.")

    identifiers = [a.get("WFWorkflowActionIdentifier", "") for a in actions]
    required = {
        "is.workflow.actions.takescreenshot",
        "is.workflow.actions.detect.qrcode",
        "is.workflow.actions.choosefromlist",
        "is.workflow.actions.setclipboard",
        "is.workflow.actions.notification",
        "is.workflow.actions.openurl",
        "is.workflow.actions.deletephotos",
    }
    missing = required.difference(identifiers)
    if missing:
        raise ValueError(f"Missing required shortcut actions: {sorted(missing)}")

    # Verify every conditional block opens (0) and closes (2) cleanly with matching GroupingIdentifier.
    open_groups: list[str] = []
    for action in actions:
        if action.get("WFWorkflowActionIdentifier") != "is.workflow.actions.conditional":
            continue
        params = action.get("WFWorkflowActionParameters", {})
        gid = params.get("GroupingIdentifier")
        mode = params.get("WFControlFlowMode")
        if not gid:
            raise ValueError("Conditional action missing GroupingIdentifier.")
        if mode == 0:
            open_groups.append(gid)
        elif mode == 1:
            if not open_groups or open_groups[-1] != gid:
                raise ValueError(f"Mismatched ELSE block for GroupingIdentifier={gid}")
        elif mode == 2:
            if not open_groups or open_groups[-1] != gid:
                raise ValueError(f"Mismatched END IF block for GroupingIdentifier={gid}")
            open_groups.pop()
        else:
            raise ValueError(f"Unknown WFControlFlowMode: {mode}")

    if open_groups:
        raise ValueError(f"Unclosed conditional GroupingIdentifiers: {open_groups}")

    return parsed


def generate_shortcut(output_path: Path) -> Path:
    """Write and validate `ScreenQR-BackTap.shortcut` as an Apple binary plist."""
    payload = build_shortcut_plist()
    binary_data = plistlib.dumps(payload, fmt=plistlib.FMT_BINARY, sort_keys=True)
    validate_shortcut_bytes(binary_data)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(binary_data)
    return output_path


def main(argv: list[str] | None = None) -> int:
    default_out = Path(__file__).resolve().parent / "ScreenQR-BackTap.shortcut"
    parser = argparse.ArgumentParser(
        description="Generate and validate ScreenQR-BackTap.shortcut (Apple binary plist)."
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=default_out,
        help="Destination path for the generated .shortcut file.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Only verify an existing .shortcut file without overwriting it.",
    )
    args = parser.parse_args(argv)

    if args.verify_only:
        data = args.output.read_bytes()
        parsed = validate_shortcut_bytes(data)
        print(
            f"[OK] Verified {args.output.name}: {len(data)} bytes, "
            f"{len(parsed['WFWorkflowActions'])} actions, valid Apple binary plist."
        )
        return 0

    out_file = generate_shortcut(args.output)
    raw = out_file.read_bytes()
    parsed = validate_shortcut_bytes(raw)
    print(
        f"[OK] Generated {out_file.name}: {len(raw)} bytes, "
        f"{len(parsed['WFWorkflowActions'])} actions, valid Apple binary plist."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
