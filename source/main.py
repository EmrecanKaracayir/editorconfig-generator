#!/usr/bin/env python3

"""
Interactive .editorconfig generator.

Reads a hierarchical set of scopes and configs from TOML metadata files and
raw `.config` content files under the `data/` directory, lets the user pick
which ones to include, and writes the resulting `.editorconfig` file to disk.

Usage:
    python main.py [-o OUTPUT]
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

# +--------------------------------------------------------------------------+ #
# | Data classes                                                             | #
# +--------------------------------------------------------------------------+ #


class State(Enum):
    """
    Selection state of a scope or config node.

    Values:
        PENDING:    Not yet visited by the user.
        SELECTED:   Explicitly included.
        DESELECTED: Explicitly excluded.
    """

    PENDING = "?"
    SELECTED = "+"
    DESELECTED = "-"


@dataclass
class Scope:
    """
    A top-level file-matching scope (e.g. `[*]`, `[*.cs]`).

    Attributes:
        name:        Human-readable name shown during selection.
        description: Short explanation of what this scope covers.
        filter:      Glob pattern used as the EditorConfig section header.
        order:       Optional ordering hint for output (lower comes first).
        configs:     Nested configs that belong to this scope.
        state:       Current selection state.
    """

    name: str
    description: str
    filter: str
    order: int | None = None

    configs: list[Config] = field(default_factory=list)
    state: State = State.PENDING


@dataclass
class Config:
    """
    A config (or config group) that lives under a scope or another config.

    Attributes:
        parent:       The owning `Scope` or parent `Config`.
        name:         Human-readable name shown during selection.
        description:  Short explanation of what this config covers.
        level:        Nesting depth (1 = direct child of scope).
        order:        Optional ordering hint for output (lower comes first).
        content_path: Path to the `config.txt` file with key-value pairs,
                      or `None` when the config is only a grouping container.
        subconfigs:   Recursively nested child configs.
        state:        Current selection state.
    """

    parent: Scope | Config

    name: str
    description: str
    level: int
    order: int | None = None
    content_path: Path | None = None

    subconfigs: list[Config] = field(default_factory=list)
    state: State = State.PENDING


# +--------------------------------------------------------------------------+ #
# | Data loading                                                             | #
# +--------------------------------------------------------------------------+ #


def _load_data(data_dir: Path) -> list[Scope]:
    """
    Discover and load every scope directory under *data_dir*.

    Each immediate sub-directory that contains an `info.toml` is treated as a
    scope. Directories without an `info.toml` are silently skipped after a
    warning is printed.

    Args:
        data_dir: Root directory that contains scope sub-directories.

    Returns:
        A list of fully populated `Scope` objects (with nested configs).
    """

    scopes: list[Scope] = []

    for scope_dir in sorted(data_dir.iterdir(), key=lambda d: d.name):
        if not scope_dir.is_dir():
            continue

        scope_info_file = scope_dir / "info.toml"
        if not scope_info_file.exists():
            print(f"[!]: Missing scope info for {scope_dir.name}, skipping...")
            continue

        with open(scope_info_file, "rb") as f:
            scope_info = tomllib.load(f)

        scope = Scope(
            name=scope_info["name"],
            description=scope_info["description"],
            filter=scope_info["filter"],
            order=scope_info.get("order"),
        )
        scope.configs = _load_configs(scope_dir, scope)
        scopes.append(scope)

    return scopes


def _load_configs(parent_dir: Path, parent: Scope | Config, level: int = 1) -> list[Config]:
    """
    Recursively load configs from sub-directories of *parent_dir*.

    A config directory must contain an `info.toml`. It may optionally contain
    a `config.txt` file with the actual EditorConfig key-value pairs, and further
    sub-directories that represent nested config groups.

    Args:
        parent_dir: Directory whose children to scan.
        parent:     The owning `Scope` or parent `Config`.
        level:      Current nesting depth (starts at 1).

    Returns:
        A list of `Config` objects, each with its own subconfigs populated.
    """

    configs: list[Config] = []

    for config_dir in sorted(parent_dir.iterdir(), key=lambda d: d.name):
        if not config_dir.is_dir():
            continue

        config_info_file = config_dir / "info.toml"
        if not config_info_file.exists():
            print(f"[!]: Missing config info for {config_dir.name}, skipping...")
            continue

        with open(config_info_file, "rb") as f:
            config_info = tomllib.load(f)

        config_file = config_dir / "config.txt"
        config = Config(
            parent=parent,
            name=config_info["name"],
            description=config_info["description"],
            level=level,
            order=config_info.get("order"),
            content_path=config_file if config_file.exists() else None,
        )
        config.subconfigs = _load_configs(config_dir, config, level=level + 1)
        configs.append(config)

    return configs


# +--------------------------------------------------------------------------+ #
# | Interactive prompts                                                      | #
# +--------------------------------------------------------------------------+ #

_HEADER_WIDTH = 50


def _compute_marker(node: Scope | Config, is_active: bool = False) -> str:
    """
    Return the single-character display marker for a node.

    Markers:
        `*` - currently being edited (active).
        `+` - selected (all descendants also selected or leaf).
        `-` - deselected.
        `#` - partially selected (some descendants deselected).
        `?` - not yet visited.

    Args:
        node:      The scope or config to inspect.
        is_active: Whether this node is the one currently being edited.

    Returns:
        A single marker character.
    """

    if is_active:
        return "*"

    if node.state == State.PENDING:
        return "?"

    if node.state == State.DESELECTED:
        return "-"

    # State is SELECTED — check children for partial selection
    children = node.configs if isinstance(node, Scope) else node.subconfigs
    if children and _has_any_deselected(children):
        return "#"

    return "+"


def _has_any_deselected(configs: list[Config]) -> bool:
    """
    Recursively check if any config in the tree is deselected.
    """

    for config in configs:
        if config.state == State.DESELECTED:
            return True
        if config.subconfigs and _has_any_deselected(config.subconfigs):
            return True

    return False


def _format_header(path_segments: list[str]) -> str:
    """
    Build a breadcrumb-style section header.

    Example: `# >-------< /All files/Base/ >--------< #`

    The path is centered within _HEADER_WIDTH characters, padded with
    dashes on both sides.

    Args:
        path_segments: List of names forming the breadcrumb path.

    Returns:
        The formatted header string.
    """

    path = "/" + "/".join(path_segments) + "/" if path_segments else "/"
    inner_width = _HEADER_WIDTH - 4  # account for `# ` and ` #`

    # Truncate long paths with leading ellipsis
    max_path = inner_width - 6  # room for `>< >< ` padding
    if len(path) > max_path:
        path = "..." + path[-(max_path - 3) :]

    # Center the path between >---< markers
    # Fixed chars within inner: `>` + `< ` + ` >` + `<` = 6
    remaining = inner_width - len(path) - 6
    left = remaining // 2
    right = remaining - left

    return f"# >{'-' * left}< {path} >{'-' * right}< #"


def _render_tree(
    scopes: list[Scope],
    active_scope: Scope | None = None,
    active_config: Config | None = None,
    selectable_items: list[Scope] | list[Config] | None = None,
) -> None:
    """
    Print the full scope/config tree with status markers.

    Selectable items (children of the active node) are numbered. All other
    nodes show only their marker and name.

    Args:
        scopes:           All scopes in the data set.
        active_scope:     The scope currently being edited (shown as `*`).
        active_config:    The config whose children are being selected.
        selectable_items: The items currently up for selection (scopes or configs).
    """

    selectable_set = set(id(r) for r in selectable_items) if selectable_items else set()
    selectable_idx = (
        {id(r): i + 1 for i, r in enumerate(selectable_items)}
        if selectable_items
        else {}
    )

    # Compute max index width for padding
    max_idx = max(selectable_idx.values(), default=1)
    idx_width = len(str(max_idx))

    for scope in scopes:
        is_active = scope is active_scope and active_config is None
        marker = _compute_marker(scope, is_active=is_active)

        if id(scope) in selectable_set:
            idx = selectable_idx[id(scope)]
            print(f"{str(idx).rjust(idx_width)}. ({marker}) {scope.name}")
        else:
            print(f"({marker}) {scope.name}")

        # Only show children if they've been visited or are currently selectable
        if _should_render_children(scope.configs, selectable_set):
            _render_configs(
                scope.configs,
                indent="    ",
                active_config=active_config,
                selectable_set=selectable_set,
                selectable_idx=selectable_idx,
                idx_width=idx_width,
            )


def _should_render_children(
    children: list[Config],
    selectable_set: set[int],
) -> bool:
    """
    Determine whether a node's children should be rendered.

    Children are shown only if at least one has been visited (is not
    PENDING) or if any of them are in the current selectable set.

    Args:
        children:       The list of child configs.
        selectable_set: Set of `id(item)` for currently selectable items.

    Returns:
        True if the children should be displayed.
    """

    if not children:
        return False

    for child in children:
        if child.state != State.PENDING:
            return True
        if id(child) in selectable_set:
            return True

    return False


def _render_configs(
    configs: list[Config],
    indent: str,
    active_config: Config | None,
    selectable_set: set[int],
    selectable_idx: dict[int, int],
    idx_width: int,
) -> None:
    """
    Recursively render config nodes with indentation.

    Only expands into subconfigs if they have been visited or are
    currently selectable.

    Args:
        configs:        Configs to render at this level.
        indent:         Current indentation string.
        active_config:  The config whose children are being selected.
        selectable_set: Set of `id(config)` for items that should be numbered.
        selectable_idx: Mapping of `id(config)` -> 1-based display index.
        idx_width:      Fixed width for index padding.
    """

    for config in configs:
        is_active = config is active_config
        marker = _compute_marker(config, is_active=is_active)

        if id(config) in selectable_set:
            idx = selectable_idx[id(config)]
            print(f"{indent}{str(idx).rjust(idx_width)}. ({marker}) {config.name}")
        else:
            print(f"{indent}({marker}) {config.name}")

        if _should_render_children(config.subconfigs, selectable_set):
            _render_configs(
                config.subconfigs,
                indent=indent + "    ",
                active_config=active_config,
                selectable_set=selectable_set,
                selectable_idx=selectable_idx,
                idx_width=idx_width,
            )


def _print_help() -> None:
    """
    Print usage help for the selection prompt.
    """

    print()
    print("Usage:")
    print("  select one     -  `1`")
    print("  select many    -  `1 2 3`")
    print("  select all     -  `*`")
    print("  deselect one   -  `-1`")
    print("  deselect many  -  `-1 -2 -3`")
    print("  deselect all   -  `-*`")
    print("  get info       -  `h1`")
    print("  get info many  -  `h1 h2 h3`")
    print("  done           -  `.`")
    print()


def _print_item_info(item: Scope | Config, index: int) -> None:
    """
    Print detailed info about a scope or config.

    Args:
        item:  The scope or config to describe.
        index: 1-based display index.
    """

    if isinstance(item, Scope):
        type_label = "Scope"
    elif item.content_path:
        type_label = "Config"
    elif item.content_path and item.subconfigs:
        type_label = "Config + Group"
    else:
        type_label = "Group"

    order_str = str(item.order) if item.order is not None else "N/A"

    print()
    print(f"{index}. [{type_label}] {item.name}")
    print(f"  description  -  {item.description}")
    if isinstance(item, Scope):
        print(f"  filter       -  {item.filter}")
    print(f"  order        -  {order_str}")
    print()


def _finalize_pending(items: list[Scope] | list[Config]) -> None:
    """
    Set any remaining PENDING items to DESELECTED.

    Called when the user confirms a selection — unvisited items are
    treated as excluded.

    Args:
        items: The items at the current level.
    """

    for item in items:
        if item.state == State.PENDING:
            item.state = State.DESELECTED


def _selection_loop(
    scopes: list[Scope],
    items: list[Scope] | list[Config],
    path_segments: list[str],
    kind: str,
    active_scope: Scope | None = None,
    active_config: Config | None = None,
) -> None:
    """
    Run the interactive toggle-selection loop for a list of items.

    Displays the full tree at each iteration, reads user commands to
    select/deselect items, shows help or info, and confirms with `.`.
    After confirmation, recursively descends into selected items that
    have children.

    Args:
        scopes:        All top-level scopes (for full tree rendering).
        items:         The items being selected at this level.
        path_segments: Breadcrumb path segments for the header.
        kind:          Either `"scopes"` or `"configs"` for the prompt text.
        active_scope:  The scope currently being drilled into.
        active_config: The config whose children are being selected.
    """

    if not items:
        return

    n = len(items)
    first_render = True

    while True:
        print()

        if first_render:
            print(_format_header(path_segments))
            print()
            first_render = False

        _render_tree(
            scopes,
            active_scope=active_scope,
            active_config=active_config,
            selectable_items=items,
        )

        # Prompt
        prompt_path = "/" + "/".join(path_segments) + "/" if path_segments else "/"
        print(f"\n{prompt_path}...")
        print(f"Select {kind} (`h` for help):")
        tokens = input("> ").strip().split()

        # Empty input
        if not tokens:
            print("Enter h for help.")
            continue

        # Process tokens
        should_confirm = False
        for token in tokens:
            lower = token.lower()

            if lower == ".":
                should_confirm = True

            elif lower == "h":
                _print_help()

            elif lower.startswith("h") and lower[1:].isdigit():
                idx = int(lower[1:])
                if 1 <= idx <= n:
                    _print_item_info(items[idx - 1], idx)
                else:
                    print(f"[!]: Out of range: {token}. Valid: h1-h{n}")

            elif lower == "*":
                for item in items:
                    item.state = State.SELECTED

            elif lower == "-*":
                for item in items:
                    item.state = State.DESELECTED

            elif lower.startswith("-") and lower[1:].isdigit():
                idx = int(lower[1:])
                if 1 <= idx <= n:
                    items[idx - 1].state = State.DESELECTED
                else:
                    print(f"[!]: Out of range: {token}. Valid: 1-{n}")

            elif lower.isdigit():
                idx = int(lower)
                if 1 <= idx <= n:
                    items[idx - 1].state = State.SELECTED
                else:
                    print(f"[!]: Out of range: {token}. Valid: 1-{n}")

            else:
                print(f"[!]: Unknown input: {token}. Enter h for help.")

        if should_confirm:
            _finalize_pending(items)

            print()
            _render_tree(scopes)
            break

    # Recurse into selected items that have children
    for item in items:
        if item.state != State.SELECTED:
            continue

        if isinstance(item, Scope) and item.configs:
            _selection_loop(
                scopes=scopes,
                items=item.configs,
                path_segments=[item.name],
                kind="configs",
                active_scope=item,
            )
        elif isinstance(item, Config) and item.subconfigs:
            _selection_loop(
                scopes=scopes,
                items=item.subconfigs,
                path_segments=path_segments + [item.name],
                kind="configs",
                active_scope=active_scope,
                active_config=item,
            )


def _prompt_root() -> bool:
    """
    Ask the user whether the generated file should be the root config.

    When `root = true` is set, editors stop searching parent directories
    for additional `.editorconfig` files.

    Returns:
        `True` if the user answers yes, `False` otherwise.
    """

    while True:
        answer = input("\n[>]: Root .editorconfig? (y/n): ").strip().lower()
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        print("Enter y or n.")


def _prompt_selection(data: list[Scope]) -> None:
    """
    Interactively select scopes and their configs using a toggle UI.

    Scopes are presented first. After the user confirms, each selected
    scope's configs are presented for selection, recursing into subconfigs.

    Args:
        data: The full list of scopes.
    """

    _selection_loop(
        scopes=data,
        items=data,
        path_segments=[],
        kind="scopes",
    )


# +--------------------------------------------------------------------------+ #
# | Output building                                                          | #
# +--------------------------------------------------------------------------+ #

_OUTPUT_LINE_WIDTH = 100


def _fmt_scope_separator() -> str:
    """
    Build the separator line placed before a scope section header.

    Example: `# >---...---< #`
    """

    dashes = _OUTPUT_LINE_WIDTH - 6  # 3 for "# >" + 3 for "< #"
    return "# >" + "-" * dashes + "< #"


def _fmt_level1_separator(name: str) -> list[str]:
    """
    Build the three-line banner placed before a level-1 config.

    Example:
        # +---...---+ #
        # | ::::: NAME CONFIGS ::::: | #
        # +---...---+ #
    """

    bar = "# +" + "-" * (_OUTPUT_LINE_WIDTH - 6) + "+ #"
    label = name.upper() + " CONFIGS"
    inner_width = _OUTPUT_LINE_WIDTH - 8  # 4 for "# | " + 4 for " | #"
    colons_total = inner_width - len(label) - 2  # 2 for surrounding spaces
    left = colons_total // 2
    right = colons_total - left
    middle = "# | " + ":" * left + " " + label + " " + ":" * right + " | #"
    return [bar, middle, bar]


def _fmt_level2_separator(name: str) -> str:
    """
    Build the single separator line placed before a level-2 config.

    Example: `# >---< Name >---< #`
    """

    # Fixed chars: "# >" (3) + "< " (2) + " >" (2) + "< #" (3) = 10
    dashes_total = _OUTPUT_LINE_WIDTH - 10 - len(name)
    left = dashes_total // 2
    right = dashes_total - left
    return "# >" + "-" * left + "< " + name + " >" + "-" * right + "< #"


def _fmt_level3_separator(name: str) -> str:
    """
    Build the simple comment placed before a level-3+ config.

    Example: `# Name`
    """

    return "# " + name


def _align_config_content(content: str) -> str:
    """
    Align the `=` signs in a block of EditorConfig key-value pairs.

    All lines in *content* are padded so that `=` appears at the same
    column: (longest key length) + 1 space.  Lines that contain no `=`
    are passed through unchanged.

    Args:
        content: Raw text from a single `config.txt` file.

    Returns:
        The content with `=` signs aligned.
    """

    raw_lines = content.splitlines()

    # Parse each line into (key, value) or leave unparsed
    parsed: list[tuple[str, str] | str] = []
    for line in raw_lines:
        before, sep, after = line.partition("=")
        if sep:
            key = before.rstrip()
            value = after.lstrip()
            parsed.append((key, value))
        else:
            parsed.append(line)

    max_key_len = max(
        (len(key) for entry in parsed if isinstance(entry, tuple) for key, _ in [entry]),
        default=0,
    )

    result: list[str] = []
    for entry in parsed:
        if isinstance(entry, tuple):
            key, value = entry
            result.append(f"{key:<{max_key_len + 1}}= {value}")
        else:
            result.append(entry)

    return "\n".join(result)


def _build_structure(is_root: bool, data: list[Scope]) -> list[str]:
    """
    Assemble the final `.editorconfig` content as a list of lines.

    Only scopes and configs with `State.SELECTED` are included. Items
    are emitted in their `order` (lowest first); items without an
    explicit order are placed at the end.

    Args:
        is_root: If `True`, a `root = true` directive is prepended.
        data:    The full list of scopes (filtered by state).

    Returns:
        A list of strings, one per output line.
    """

    lines: list[str] = []

    if is_root:
        lines.append("root = true")

    for scope in sorted(
        data, key=lambda s: s.order if s.order is not None else float("inf")
    ):
        if scope.state != State.SELECTED:
            continue

        lines.append("")
        lines.append("")
        lines.append(_fmt_scope_separator())
        lines.append("")
        lines.append(f"[{scope.filter}]")
        _build_config_lines(lines, scope.configs)

    return lines


def _build_config_lines(lines: list[str], configs: list[Config]) -> None:
    """
    Append config content lines into *lines*, recursing into subconfigs.

    Only configs with `State.SELECTED` are included; all others are skipped.

    Args:
        lines:   Accumulator list that is mutated in-place.
        configs: Configs to render (sorted by `order`).
    """

    for config in sorted(
        configs, key=lambda c: c.order if c.order is not None else float("inf")
    ):
        if config.state != State.SELECTED:
            continue

        if config.level == 1:
            lines.append("")
            for separator_line in _fmt_level1_separator(config.name):
                lines.append(separator_line)
            if config.content_path:
                lines.append("")
        elif config.level == 2:
            lines.append("")
            lines.append(_fmt_level2_separator(config.name))
        else:
            lines.append("")
            lines.append(_fmt_level3_separator(config.name))

        if config.content_path and config.content_path.exists():
            content = config.content_path.read_text().strip()
            lines.append(_align_config_content(content))

        if config.subconfigs:
            _build_config_lines(lines, config.subconfigs)


# +--------------------------------------------------------------------------+ #
# | Entry point                                                              | #
# +--------------------------------------------------------------------------+ #

_DEFAULT_OUTPUT = "out/.editorconfig"

_BANNER = """\
# +--------------------------------------------+ #
# | ::::::::: Editorconfig Generator ::::::::: | #
# +--------------------------------------------+ #
"""


def main() -> None:
    """
    Parse arguments, run the interactive workflow, and write the result.
    """

    parser = argparse.ArgumentParser(
        description="Generate .editorconfig files interactively.",
    )
    parser.add_argument(
        "-o",
        "--output",
        default=_DEFAULT_OUTPUT,
        help=f"Output file path (default: {_DEFAULT_OUTPUT})",
    )
    args = parser.parse_args()

    print(_BANNER)

    data_dir = Path(__file__).resolve().parent.parent / "data"
    if not data_dir.exists():
        print(f"[x]: Data directory not found at {data_dir}!")
        sys.exit(1)

    print("[~] Loading data...")
    data = _load_data(data_dir)
    print("[+] Data loaded.")

    is_root = _prompt_root()

    _prompt_selection(data)

    lines = _build_structure(is_root=is_root, data=data)

    output_path = Path(args.output)
    print(f"\n[~]: Exporting to `{output_path}`...")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines) + "\n")
    print("[+]: Export success.")


if __name__ == "__main__":
    main()
