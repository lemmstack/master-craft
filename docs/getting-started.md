# Getting started

[Documentation home](README.md) · [How to use aiharness](how-to-use.md) ·
[CLI reference](cli-reference.md)

This guide gets `aiharness` installed and runs a first analysis. It takes about
five minutes.

## 1. Check the prerequisites

You need:

- Python 3.10 or newer;
- Git;
- access to this GitHub repository (it is currently private).

```bash
python --version
git --version
```

Git is required for installation from GitHub and for revision-aware commands.
Static analysis does not need model credentials, API keys, or network access
after installation.

## 2. Clone the repository

```bash
git clone https://github.com/lemmstack/master-craft.git
cd master-craft
```

## 3. Create and activate a virtual environment

macOS or Linux:

```bash
python -m venv .venv
source .venv/bin/activate
```

Windows PowerShell:

```powershell
py -3.10 -m venv .venv
.venv\Scripts\Activate.ps1
```

## 4. Install and verify the CLI

```bash
python -m pip install -e .
aiharness --version
```

`-e` installs the working copy in editable mode. Pulling repository updates is
enough to update the code used by the active environment.

## 5. Run the first analysis

```bash
aiharness analyze examples/agents/code-reviewer.md --summary
```

This example is covered by the repository's `.aiharness.json`. The command
validates the file, applies the matching expectations and policy, and prints a
short decision table.

To see every finding and metric instead:

```bash
aiharness analyze examples/agents/code-reviewer.md
```

## 6. Analyze a file in another repository

Keep the virtual environment active, change to the repository you want to
inspect, and pass the resource path:

```bash
cd /path/to/your/repository
aiharness analyze skills/example/SKILL.md --summary
```

A configuration file is optional. Without one, `aiharness` uses its built-in
resource discovery and default policy.

## 7. Add project-specific requirements (optional)

Create `.aiharness.json` at the root of the repository being inspected:

```json
{
  "resources": {
    "prompts/**/*.md": {
      "must_not_contain": ["TODO"],
      "max_tokens": 2000,
      "policy": "default"
    }
  }
}
```

Then run:

```bash
aiharness check prompts/example.md
aiharness analyze prompts/example.md --summary
```

`check` runs only the requirements declared in `.aiharness.json`. `analyze`
also runs provider validation, repository checks, lexical metrics, and the
selected policy.

## 8. Read the result correctly

| Exit status | Meaning |
|---:|---|
| `0` | The selected gate did not fail |
| `1` | An analysis or policy gate failed |
| `2` | The command, configuration, file, or Git environment was invalid |

Exit `0` is not a universal quality certificate. The current implementation
can validate covered schemas, repository structure, exact expectations, and
recorded behavior. It cannot generally determine whether arbitrary instruction
text is semantically correct or achieves its intended purpose. The summary
reports unassessed dimensions explicitly; the default policy may report an
inconclusive result without failing.

The current proof status is tracked in
[Acceptance status](acceptance-status.md). Continue with
[How to use aiharness](how-to-use.md) for the normal analyze, compare, and CI
workflows.
