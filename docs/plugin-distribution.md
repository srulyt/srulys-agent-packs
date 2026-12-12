# Downloadable Cowork plugins

The [Package Cowork plugins workflow](../.github/workflows/package-plugins.yml)
builds ZIPs for the plugins opted in through [plugin-builds.json](../plugin-builds.json).
Initially, only `spec-writer` and `brief-writer` are enabled. Older packs are not packaged.

## Download and install

Download `<name>-cowork.zip` from a **Cowork plugins** entry on the repository's
[Releases page](https://github.com/srulyt/srulys-agent-packs/releases).
Each ZIP is also available inside its matching GitHub Actions artifact.
Extract the Actions artifact's outer ZIP before installing the inner plugin ZIP.

Cowork supports full plugins in the **Microsoft 365 app package** format. Each
archive contains `manifest.json`, `color.png`, `outline.png`, and `skills/` at
its root, including all skill references and templates. The source
`plugin.json` is translated, not used as the Microsoft 365 manifest. Do not
upload this archive to an interface expecting `SKILL.md` at the ZIP root;
that is a different, single-skill upload format.

For personal sideloading, sign in with Microsoft 365 Agents Toolkit and run:

```console
atk auth login
atk install --file-path "<name>-cowork.zip" --scope Personal
```

Organizational discovery requires an admin upload to the Microsoft 365
registry. Availability, licensing, and tenant policy can restrict installation.
The GitHub workflow publishes downloads only: it does not sign in to Microsoft,
provision resources, obtain tenant approval, or submit to Microsoft Marketplace.
Actual Cowork installation must be verified in the target tenant.

Sources: [Build plugins for Copilot Cowork](https://learn.microsoft.com/en-us/copilot/cowork/cowork-plugin-development)
and [Copilot single-skill uploads](https://support.microsoft.com/en-gb/microsoft-365-copilot/create-edit-skills-copilot).
The pipeline uses the documented hand-assembled manifest v1.28 format.

## Build selection

On a push to `main`, compare the entire push's before/after revisions. Build
an enabled plugin only when its pack directory or its configuration entry
changes. Adding an entry opts it in; removing it stops future builds without
deleting past downloads. Changes to shared packaging code, workflow, developer
metadata, or this distribution information rebuild all enabled plugins.
Unrelated pushes and changes to non-enabled packs produce no plugin builds or releases.

**Run workflow** builds all enabled plugins explicitly, including the first
release after this workflow is introduced. A newly created branch with no
before revision also builds all enabled plugins. Each publication uses an
immutable commit-specific `cowork-<commit>` release tag, so partial rebuilds
do not erase other plugins' earlier downloads or overwrite newer revisions.
Rerunning the same revision replaces its assets.

To opt in another skills-only pack, add a configuration entry with a unique,
stable app GUID, display name, and short description. The pack must contain
`plugin.json` and `skills/<skill-name>/SKILL.md`. Connectors, agents, hooks,
and other plugin components are not converted by this skills-only pipeline.
Versions come from `plugin.json`; bump its numeric version when the host
requires a higher version for an update. Keep app GUIDs stable for upgrades.

Local build and tests (Python standard library only):

```console
python scripts/package-plugins.py build
python scripts/package-plugins.py build --plugin spec-writer
python scripts/test-package-plugins.py
```

Output defaults to `dist/plugins/`. Packaging checks identity, basic manifest
constraints, companion paths, and Cowork companion-file size/count limits.
These checks are not Microsoft's complete App Validation Library or a runtime
installation test. Generated document-glyph icons are intended for sideloading;
review branding and publisher metadata before any store submission.

## Privacy

These two distributed plugins contain local skill instructions, references,
and templates. Their packages do not include a remote connector, telemetry
client, or credentials. The packaging workflow does not transmit document
contents to Microsoft or provision a tenant installation.

The skills can direct the host to use available document tools and, under
their stated rules, research tools. Processing, storage, and authentication
for those tools are governed by the host and connected services. Installing
these skills does not change those services' privacy policies.

## Terms of use

The downloadable package contains this repository's skill material. Packaging
does not grant additional license rights or change any applicable source
license. Review the source and any applicable license before use or redistribution.
Compatibility and service availability depend on the host and tenant; a
successful ZIP build does not guarantee installation or execution.
