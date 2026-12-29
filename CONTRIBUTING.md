# Contributing to WhatsBlood

Use invented conversations, attachments and contact photos. Never attach your chat database, phone number, keys, private screenshots or audio to an issue or pull request.

## Report a problem

[Open an issue](https://github.com/jravolio/whatsblood/issues) with the operating system, CPU architecture, version or commit, steps with the sample archive, expected result and actual result. Include the smallest command or sequence that reproduces it. Review any output before posting it.

For a security-sensitive report, use [private vulnerability reporting](https://github.com/jravolio/whatsblood/security/advisories/new) if it is available. Keep exploit details and private data out of public issues.

## Test a change

Start in the repository root. The first build installs the pinned Blood compiler under `.tools/`. The [setup guide](docs/GUIDE.md) covers platform requirements.

```sh
BLOOD_NO_VERDICT_CACHE=1 ./scripts/local portable
```

On Linux x86_64, `./scripts/local dist-linux` rebuilds the archive from the fixtures, checks the extracted kit in a directory with spaces and non-ASCII characters, and tests both command names.

On Apple silicon, run the full suite and check the app in both light and dark.

```sh
BLOOD_NO_VERDICT_CACHE=1 ./scripts/local test
./scripts/local matrix
./scripts/local dist
```

The [desktop probes](desktop/PROBES.md) and [verification notes](docs/VERIFICATION.md) explain which paths run against macOS, which use test doubles and what still needs manual testing.

## Open a pull request

Keep each change focused. Include a failing example or test for a bug, explain the behavior change, list the checks you ran and call out any you could not run. For a visible change, include full-window light and dark captures from the synthetic archive.

Keep the application and agent interfaces separate. Reading or searching must leave selection, unread state and human drafts alone. A proposed reply must still require review. See the [protocol](docs/CONTRACT.md) before changing the sockets or archive.
