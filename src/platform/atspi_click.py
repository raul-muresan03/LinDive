"""Click one accessible element by name. Run with /usr/bin/python3.

The uv venv python has no gi/Atspi bindings; the system python does
(gi.repository.Atspi). Usage: atspi_click.py <element name>
Exit codes: 0 clicked, 1 not found / click failed, 2 ambiguous, 64 usage.
"""

import sys


def _normalize(value: str) -> str:
    return "".join(char for char in value.lower() if char.isalnum())


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: atspi_click.py <element name>", file=sys.stderr)
        return 64
    target = _normalize(argv[1])
    if not target:
        return 64

    import gi

    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi

    desktop = Atspi.get_desktop(0)
    if desktop is None:
        print("no accessibility desktop", file=sys.stderr)
        return 1

    matches: list[tuple[object, int, str]] = []
    stack: list[object] = [desktop]
    seen = 0
    while stack and seen < 20000:
        node = stack.pop()
        seen += 1
        children: list[object] = []
        try:
            count = node.get_child_count()
            children = [node.get_child_at_index(index) for index in range(count)]
        except Exception:  # noqa: BLE001 - accessibility nodes can die mid-walk
            children = []
        stack.extend(children)
        name = ""
        try:
            name = node.get_name() or ""
        except Exception:  # noqa: BLE001 - accessibility nodes can die mid-walk
            name = ""
        if target not in _normalize(name):
            continue
        action_count = 0
        try:
            action_count = node.get_n_actions()
        except Exception:  # noqa: BLE001 - accessibility nodes can die mid-walk
            action_count = 0
        for action_index in range(action_count):
            action_name = ""
            try:
                action_name = node.get_action_name(action_index)
            except Exception:  # noqa: BLE001 - accessibility nodes can die mid-walk
                action_name = ""
            if action_name == "click":
                matches.append((node, action_index, name))
                break

    if not matches:
        print(f"element not found: {argv[1]}", file=sys.stderr)
        return 1
    if len(matches) > 1:
        print(f"ambiguous element: {argv[1]} ({len(matches)} matches)", file=sys.stderr)
        return 2

    node, action_index, name = matches[0]
    coords = "?,?"
    try:
        iface = node.get_component_iface()
        x, y, width, height = iface.get_extents(Atspi.CoordType.SCREEN)
        coords = f"{x},{y},{width}x{height}"
    except Exception:  # noqa: BLE001 - extents are decorative; the click matters
        coords = "?,?"
    if not node.do_action(action_index):
        print(f"click action failed for: {name}", file=sys.stderr)
        return 1
    print(f"clicked {name} at {coords}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
