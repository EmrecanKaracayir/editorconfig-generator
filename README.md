# editorconfig-generator

An interactive CLI tool for generating `.editorconfig` files from a curated, hierarchical library of configs.

---

## Overview

`editorconfig-generator` presents a tree of **scopes** and **configs** loaded from TOML metadata files and raw `config.txt` content files under the `data/` directory. You navigate the tree interactively, selecting exactly the configs you want, and the tool writes a ready-to-use `.editorconfig` file to disk.

---

## Requirements

- Python 3.11 or later (`tomllib` is part of the standard library from 3.11)

No third-party packages are needed.

---

## Usage

```sh
python source/main.py [-o OUTPUT]
```

| Option | Default | Description |
|---|---|---|
| `-o`, `--output` | `out/.editorconfig` | Path for the generated file |

---

## Interactive Workflow

### 1. Root prompt

```
[>]: Root .editorconfig? (y/n):
```

Answer `y` to prepend `root = true`, which tells editors to stop searching parent directories for additional `.editorconfig` files.

### 2. Scope and config selection

The full tree is rendered at each step. Selectable items are numbered. Use the commands below to build your selection, then confirm with `.`.

| Command | Action |
|---|---|
| `1` | Select item 1 |
| `1 2 3` | Select items 1, 2, and 3 |
| `*` | Select all items |
| `-1` | Deselect item 1 |
| `-1 -2 -3` | Deselect items 1, 2, and 3 |
| `-*` | Deselect all items |
| `h1` | Show details for item 1 |
| `h1 h2 h3` | Show details for items 1, 2, and 3 |
| `h` | Show the full command reference |
| `.` | Confirm selection and continue |

Commands can be mixed in a single line, e.g. `* -3 -5 .` to select all, deselect 3 and 5, and confirm.

After confirming a scope, you are taken into each selected scope to choose its configs. Configs can be nested (config groups containing subconfigs), and the same commands apply at every level.

### 3. Tree markers

```
(?) All Files          ← not yet visited
(*) All Files          ← currently being edited
(+) All Files          ← fully selected
(#) All Files          ← partially selected (some children excluded)
(-) All Files          ← deselected
```

### 4. Output

Once all selections are confirmed, the file is written:

```
[~]: Exporting to `out/.editorconfig`...
[+]: Export success.
```

---

## Data Library

Configs are stored under `data/` as a two-level hierarchy of directories. Each directory contains an `info.toml` that describes the node, and config leaf directories additionally contain a `config.txt` file with the actual EditorConfig key-value pairs.

### Scopes

| Scope | Filter | Description |
|---|---|---|
| All Files | `[*]` | Configs that apply to every file |
| Python Files | `[*.py]` | Configs specific to Python files |

### All Files — config groups

| Group | Sub-groups |
|---|---|
| **Base** | Standard EditorConfig properties (`charset`, `end_of_line`, `indent_style`, `indent_size`, `tab_width`, `trim_trailing_whitespace`, `insert_final_newline`, `max_line_length`) |
| **Resharper C#** > Inspection | Code Notification, Common Practices and Code Improvements, Compiler Warnings, Constraints Violations, Entity Framework, Formatting, Grammar Issues, Language Usage Opportunities, NUnit, Potential Code Quality Issues, Redundancies in Code, Redundancies in Symbol Declarations, Security, Spelling Issues, Syntax Style, Unity, Unity Burst Compiler Warnings, Unity Performance, Unreal Build System, XUnit |

### Python Files — config groups

| Group | Description |
|---|---|
| **Base** | EditorConfig standard properties tuned for Python files |

---

## Project Structure

```
editorconfig-generator/
├── data/                        # Config library
│   ├── All Files/
│   │   ├── info.toml            # Scope metadata (name, filter, order)
│   │   ├── Base/
│   │   │   ├── info.toml        # Config metadata (name, description, order)
│   │   │   └── config.txt          # EditorConfig key-value pairs
│   │   └── Resharper CS/
│   │       ├── info.toml
│   │       └── Inspection/
│   │           ├── info.toml
│   │           ├── Code Notification/
│   │           │   ├── info.toml
│   │           │   └── config.txt
│   │           └── …            # (more sub-groups)
│   └── Python Files/
│       ├── info.toml
│       └── Base/
│           ├── info.toml
│           └── config.txt
├── out/                         # Default output directory
│   └── .editorconfig
└── source/
    └── main.py                  # Entry point
```

### Adding new configs

1. Create a directory anywhere in the scope tree under `data/`.
2. Add `info.toml` with at minimum `name` and `description` keys (plus `filter` for a top-level scope, and optionally `order`).
3. Add `config.txt` with flat `key = value` EditorConfig pairs if the directory is a leaf.
4. Nest further sub-directories for grouped configs.

The tool discovers all directories automatically at startup.

---

## License

MIT — see [LICENSE.md](LICENSE.md).
