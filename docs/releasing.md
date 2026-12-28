# Releasing

How a version of PySSARV is made. [Releases](plan.md#releases) in the plan says what goes into one.

**Contents:** [Version numbers](#version-numbers) · [Make a release](#make-a-release) · [Fix an old version](#fix-an-old-version)

---

## Version numbers

| Change | Example |
|---|---|
| A group of features | 0.1.0 to 0.2.0 |
| Only fixes | 0.1.0 to 0.1.1 |
| Work after a release, on `main` | 0.2.0.dev0 |

Before 1.0.0, a new group of features may also change how existing ones are used. The changelog then says so.

## Make a release

1. Set the version in `pyproject.toml` and in the install command of `README.md`.
2. Describe it in `CHANGELOG.md`, under a heading with the version. This becomes the text of the release.
3. Commit, push, and wait for the tests to pass. If newer work is already committed on top, push only up to the release: `git push origin <commit>:main`.
4. Rehearse: on GitHub, open **Actions**, **Release**, and press **Run workflow**. It builds the package and tests it on Linux, Windows and Mac.
5. Tag it:

   ```sh
   git tag -a v0.1.0 -m "PySSARV 0.1.0"
   git push origin v0.1.0
   ```

   This tags the newest commit. To tag another one, put it at the end of the first line.

6. When the workflow is done, open the draft under **Releases**, read it, and press **Publish release**. Until then, only people who can write to the repo see it.
7. Set the next version in `pyproject.toml`, such as `0.2.0.dev0`, so that a clone of `main` does not call itself the released one.

If the workflow fails, nothing is public. Delete the tag, fix the problem, and tag again:

```sh
git tag -d v0.1.0
git push origin :refs/tags/v0.1.0
```

A published version is never replaced, since people may already use it. Make a new one instead. With **release immutability** switched on in the repo's settings, GitHub enforces this.

## Fix an old version

Only when a fix is worth it to people who stay on that version. Start from its tag, and copy the fix from `main`:

```sh
git switch -c release/0.1 v0.1.0
git cherry-pick <commit>
git push -u origin release/0.1
```

Then follow the steps above on that branch, with 0.1.1 as the version. The tests of step 3 only run on `main`, so the rehearsal in step 4 matters: choose the branch next to **Run workflow**. In step 6, clear **Set as the latest release** if a newer version exists. Step 7 is not needed.
