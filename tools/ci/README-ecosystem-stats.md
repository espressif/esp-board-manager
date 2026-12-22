# Ecosystem statistics

The GitLab job discovers public ESP Board Manager board definitions and dependent projects, matches boards against the private inventory, archives daily changes in the existing GitLab project's Package Registry, and publishes aggregate statistics and README banners to the GitHub `ecosystem-stats` branch. Source rules, review records, detailed results, and change history stay outside the public repository.

## Private configuration

Two files are maintained in the existing GitLab project's **Settings > CI/CD > Secure files**:

| File | Purpose |
| --- | --- |
| `ecosystem_sources.json` | Seed component roots, discovery lineage rules, source-match annotations, and evidence exclusions |
| `ecosystem_board_review.json` | Existing model decisions and explicit exceptions for ambiguous sources |

Secure Files are stored outside Git, support CI downloads, and are accessible to project members with Developer or higher access. They have no Git version history. See [GitLab Secure Files](https://docs.gitlab.com/ci/secure_files/).

Local copies belong in the ignored `.ecosystem-private/config/` directory. Do not add the actual configuration or review inventory to a public branch. Tests use synthetic data and do not need these private files.

The source file's `board_review_ledger` must be exactly `ecosystem_board_review.json`. The downloader resolves both exact filenames through the [Secure Files API](https://docs.gitlab.com/api/secure_files/) automatically; no file-ID variables are needed. It uses `CI_JOB_TOKEN`, verifies SHA256 checksums and JSON structure, and creates the configuration directory only after both files pass validation. Existing directories are not replaced. Missing or ambiguous filenames, unavailable permissions, unsupported redirects, or checksum errors stop the run.

## Counting and review

- **Boards:** Configured board packs are discovery seeds. GitHub code search finds additional public repositories. Every candidate must contain regular `board_info.yaml`, `board_devices.yaml`, and `board_peripherals.yaml`, with a nonempty chip in its information file. Candidate repositories are read at one pinned default-branch revision.
- Discovery groups copies with identical board-directory Git tree SHAs. The catalog keeps separate confirmed models distinct even when their directories become identical. Explicit lineage rules in the private source configuration group verified upstream identities and chips while preserving origin evidence. GitHub's `fork=false` flag alone does not establish an independent board model.
- The public board total is `boards.approved_count`, the number of distinct models with a current source. Configured packs and other repositories use the same matching rules. The private report retains every definition, its decision and the matched model.
- **Projects:** Count public, non-fork, non-template repositories once by GitHub repository ID. A manifest or lock file can name ESP Board Manager directly. A manifest can also require a published component that itself requires Board Manager. Multiple matching files and dependency paths in one repository still count once. Configured cache, vendor, and embedded upstream paths are excluded.
- Both counters describe observed public default-branch sources. Private repositories, unindexed code, deployments, and hardware validation are outside this measurement.

### Automatic board matching

The job reads the previous private `history.json` and matches the current scan against the complete inventory. A first scan can also match definitions within the same batch. The initial collection report uses only current sources. During archival the job finalizes the report, counts and badges with the validated history before publication.

1. Reuse an existing identity for the same repository, full board path and chip, a verified lineage and chip, or a maintained model decision. A commit or URL change alone has no effect. Separate historical IDs stay distinct.
2. Compare remaining definitions on the same chip across all repositories. A matching directory tree or a unique matching model name can identify a copy. The scanner checks declared names and directory names, accounts for manufacturer prefixes and retains hardware revision suffixes. It ignores names that give only the chip, such as `esp32_s3`, `esp32_s3_board`, or `espressif_esp32_s3` for a board made by Espressif. Reordered chip names and custom variants can match when the manufacturer agrees and each source's description confirms its model title. Reordered names from the same manufacturer can also match when both device and peripheral YAML hashes agree. Copying another board's description alone does not establish a match.
3. Add a clear new model automatically. A second source of the same model adds its link and stable identity to the inventory. Subsequent runs can find the model using either source. Models without any current source leave the count. Archived identities are available if a source returns.
4. Inspect **Pending review** in the private report for conflicting evidence, such as a match to multiple existing models, a changed chip or a possible custom variant. A source without a manufacturer that links two different manufacturers goes to review. A new copy of a directory shared by separate confirmed models also needs review. Only active models are offered as merge targets. Two different part numbers in one board pack can share device and peripheral YAML. Those hashes alone cannot establish a shared model.

The job saves the resulting model inventory in `history.json` under `latest.boards`. Earlier schema-1 archives supply names and stable identities. The next scan adds matching evidence from the current definitions. Routine additions require no Secure File changes.

### Confirming ambiguous boards in GitLab

1. When `update_ecosystem_stats` finds pending boards, it creates or updates one GitLab issue per pending board in this private GitLab project (labeled `ecosystem-review` on `main`, or `ecosystem-review-test` on non-main test branches).
2. Open the issue to inspect the clickable GitHub source URL, chip, conflict reason, and candidate targets. Check **exactly one** checkbox directly on the issue page:

| Option | Effect |
| --- | --- |
| `include` — 独立录入 | Count the source as one new model. |
| `<model_id>` — 归并 | Add the source to the named existing model. The count stays the same. |
| `<candidate_model_id>` — 合并录入 | Count two new candidates as one model under the target's name and auto-close the paired issue. |

3. Apply the checked decision in either way:
   - **Automatic (default):** The next scheduled `apply_ecosystem_board_reviews` job runs before `update_ecosystem_stats`, archives the decision, comments with the result, and closes the issue automatically.
   - **Immediate:** Click **Run** on the manual **`confirm_ecosystem_board_reviews`** job in the latest pipeline to archive, publish (on `main`), comment, and close immediately.

Checking zero options leaves the issue open; checking more than one posts a warning comment without modifying history. On `main`, confirmed reviews update the public totals and banners immediately; on test branches they update only the branch-scoped private test archive. All scan and review jobs share the `ecosystem-stats` resource group.

### Existing Secure File decisions

- `include` identifies a confirmed model. Additional selectors on that record identify copies.
- `alias` links a source to an existing board with the same chip. A previously established link remains usable when only the copy is available.
- `distinct_from` keeps a specified source separate from an included model with a similar name.
- Conflicting explicit decisions for the same source still stop the run. Identical directory contents alone cannot override separate decisions.

The job reads the existing ledger without modifying it. Confirming a candidate whose old alias could no longer resolve takes precedence over that stale mapping on later scans. Keep dated backups when editing Secure Files because they have no Git history. Project counting is independent of board decisions.

### Projects using a registry component

Each full scan reads the **Dependents** page of the latest stable `espressif/esp_board_manager` release and the official Registry metadata for each listed component. It checks the page count and reads all pages. Only components with at least one non-yanked release that unconditionally requires Board Manager from the public registry enter GitHub manifest discovery. A package name shared by two namespaces generates one search. The parsed dependency must match the full component identity. This requires no additional Secure File or manually maintained list. [ESP Component Registry](https://components.espressif.com/components/espressif/esp_board_manager)

The collector checks evidence at the project's pinned commit. It looks for the enclosing ESP-IDF application using its main manifest, CMake project include, or dependency lock. It checks that application's `dependencies.lock`, including for manifests under `main/` and `components/<name>/`. For a standalone component, it checks the manifest directory. A committed lock can confirm a resolved Board Manager dependency.

Without a lock, **every eligible published release** matching the manifest's IDF version range must unconditionally require Board Manager. The private report links the project manifest and a representative release's dependency page, and the JSON lists the matching versions. Mixed-version ranges, unverified sources, conflicting or target-specific locks, and possible local overrides go into the private review list. This includes a same-name local component that the project's `EXTRA_COMPONENT_DIRS` could select. An incomplete repository tree also needs review unless a lock establishes the dependency. These cases need separate evidence to increase the project count. Private Git/local components and longer dependency chains need evidence such as a committed lock.

## Local collection

Use Python 3.9 or newer and Git. Full project collection also uses the IDF Component Manager's own version-range parser, including its revision and prerelease rules.

```sh
python3 -m pip install 'PyYAML>=6,<7' 'idf-component-manager==2.5.2'
```

Place both private files in `.ecosystem-private/config/`, then provide a GitHub search token through `ECOSYSTEM_GITHUB_TOKEN`, `GITHUB_TOKEN`, or `GH_TOKEN`, in that order. Do not put tokens in source files or command arguments.

```sh
python3 tools/ci/collect_ecosystem_stats.py --output .ecosystem-private/report
```

To select another private configuration path, use `--sources /path/to/ecosystem_sources.json`. A complete run requires its review ledger. To download from Secure Files instead, set the CI environment variables described below and run the downloader with a new output directory:

```sh
python3 tools/ci/fetch_ecosystem_config.py --output .ecosystem-private/config
```

Preview options are `--boards-only` (GitHub board discovery without project collection) and `--boards-only --listed-boards` (configured roots only, without authenticated search). Previews must not be published.

The collector writes a **private** `stats.json`, two SVGs, and a detailed `README.md`. The JSON contains source identities, pinned revisions, hashes, evidence, filters, and review records. Use an ignored directory for all local outputs.

Code-search discovery splits broad queries into disjoint file-size ranges and verifies each final range a second time using repository, path, and blob SHA. Exact-size ranges that still exceed one page use strict pagination; an exact-size range above the 1,000-result API cap stops collection. Each query has at most three consistency attempts. Changing totals, duplicate or missing results, `incomplete_results=true`, or changed range contents discard the failed attempt and restart the affected query. Diagnostics identify the query and inconsistency without logging tokens or result inventories.

Each GitHub GET has at most three attempts in total, shared by transport failures, confirmed rate limits, and transient HTTP `500`, `502`, `503`, or `504` responses. Transport and server errors use 2- and 4-second backoff. Server errors also honor a longer `Retry-After`, expressed as seconds or an HTTP date. Rate limits follow the server's timing headers or their own longer backoff. Rate-limit and server-error waits share a cumulative 300-second budget for the run. Every search request, including retries, observes the 6.1-second minimum interval. Boards-only scans allow 120 search requests. Full scans allow 200 for board and project discovery combined. A recovered request retries the same page, then undergoes the normal consistency checks. An unavailable or incomplete Registry catalogue, exhausted attempts or budgets, collection errors, and conflicting review decisions stop the run before generating a new archive or publishing new totals.

The first successful attempt supplies that query's result set; results from failed attempts are never mixed or selected by their largest `total_count`. The published board/project counts are calculated from the fetched, validated, deduplicated, and reviewed records, not copied from a search total. These checks validate the retrieved pages, but cannot establish exhaustive coverage of GitHub's search index. See [search scope and limits](https://docs.github.com/en/rest/search/search#about-search).

## GitLab setup

No additional repository is needed. In the existing GitLab project:

1. Open **Settings > CI/CD > Secure files** and upload the two local JSON files.
2. Keep their exact filenames as shown above. File IDs are resolved automatically.
3. In **Settings > CI/CD > Variables**, add or confirm the following variables:

| Variable | Type | Visibility | Value |
| --- | --- | --- | --- |
| `ECOSYSTEM_GITHUB_TOKEN` | Variable | Masked | GitHub token for authenticated public code search |
| `ECOSYSTEM_REVIEW_ISSUE_TOKEN` | Variable | Masked | Project Access Token (`Reporter` + `api` scope) for syncing and closing board review issues |
| `GH_PUSH_USER` | Variable | Visible | Existing GitHub publication username |
| `GH_PUSH_TOKEN` | Variable | Masked | Existing GitHub publication token with access to the target repository |

Use **All (default)** for the environment scope and disable variable-reference expansion. Protected variables are available only when the selected branch is protected; this also applies to manual runs before merging. The **File** variable type is not used for these settings; JSON files belong in **Secure files**.

Advanced setups can optionally pin both `ECOSYSTEM_SOURCES_FILE_ID` and `ECOSYSTEM_REVIEW_FILE_ID` as ordinary **Variable** values containing positive numeric IDs. Set both or neither. Explicit IDs still require the matching filenames and checksum verification; update the IDs after replacing files when using this override.

`CI_API_V4_URL`, `CI_PROJECT_ID`, and `CI_JOB_TOKEN` are supplied by GitLab. The job accesses Secure Files in its own project; the user running it must have Developer or higher access and permission to run on the selected branch. The schedule owner needs these permissions on `main`. JSON contents are larger than GitLab's usual CI variable value limit, so upload files instead of pasting their contents into variables.

The job keeps detailed scan artifacts for 30 days with `artifacts:access: developer`. Also set the project's **Settings > General > Visibility, project features, permissions > CI/CD** visibility to **Only project members**, and restrict inbound job-token access to trusted projects. Artifact access settings alone do not restrict all job-token access paths. See [artifact access](https://docs.gitlab.com/ci/yaml/#artifactsaccess).

To verify before merging, first commit and push these CI changes to a branch in this GitLab project. Open **Build > Pipelines > Run pipeline** (or **New pipeline**), choose that branch, and set `ECOSYSTEM_STATS=1`. After merging, the same manual steps work on `main`.

The manually started scan runs tests, downloads configuration, collects a private snapshot, archives it and publishes aggregate statistics. **A full scan on a test branch still updates the shared GitHub `ecosystem-stats` branch.** The source branch stays unchanged. In contrast, individual confirmation jobs on a test branch update only its private test history. They do not transfer decisions to `main`. Ensure the GitHub publication credentials are available to the selected scan branch. See [manual pipelines](https://docs.gitlab.com/ci/pipelines/#run-a-pipeline-manually).

For a daily schedule, use **Build > Pipeline schedules > New schedule**:

| Setting | Value |
| --- | --- |
| Target branch | `main` |
| Cron pattern | `0 8 * * *` |
| Timezone | `Asia/Shanghai` |
| Variable | `ECOSYSTEM_STATS=1` |

Manual (`web`) pipelines on any branch and scheduled pipelines on `main` enable the job only with `ECOSYSTEM_STATS=1`. Pushes, merge-request events, tag runs, and schedules on other branches do not enable statistics publication. Other CI jobs are skipped for this statistics pipeline. See [GitLab scheduled pipelines](https://docs.gitlab.com/ci/pipelines/schedules/).

## Public publication and README banners

The publisher validates the complete private snapshot before generating a separate public projection. It never copies the private JSON, detailed README, or original SVG contents to GitHub. The collector still produces the same four private input files; the publisher generates exactly eight public files on `ecosystem-stats`:

| Public file | Contents |
| --- | --- |
| `stats.json` | `schema_version`, `updated_at`, `supported_boards`, `public_dependent_projects` only |
| `supported-boards.svg` | Reviewed board count |
| `dependent-projects.svg` | Public dependent-project count |
| `README.md` | Counts, update time, and a short bilingual explanation of the counting rules |
| `ecosystem-banner-en-light.svg` | English logo and both counts, with two light statistics cards |
| `ecosystem-banner-en-dark.svg` | English logo and both counts, with two dark statistics cards |
| `ecosystem-banner-zh-light.svg` | Chinese labels and both counts, with two light statistics cards |
| `ecosystem-banner-zh-dark.svg` | Chinese labels and both counts, with two dark statistics cards |

Source lists, origins, review notes, aliases, pending candidates, filters, and evidence remain in the private report. The publisher refuses boards-only previews, inconsistent counts, unexpected remote files, and incomplete snapshots. It updates only the statistics branch without force-pushing or changing `main`.

The root READMEs use the matching language's banner and link to the aggregate statistics page. Each metric has a separate rounded card, with its label and right-aligned count on the same row. A `<picture>` element selects the dark or light statistics cards, with the light banner as the fallback. The logo, layout, and solid white background remain the same in both themes. See [GitHub's theme-aware image markup](https://docs.github.com/en/get-started/writing-on-github/getting-started-with-writing-and-formatting-on-github/quickstart-for-writing-on-github#adding-an-image-to-suit-your-visitors).

All four banners are generated from the same validated board and project counts using `templates/ecosystem-banner.svg`. The template contains only static artwork and labels; no reviewed inventory or evidence is embedded. Changing banner style or language does not change collection, deduplication, or review decisions. The original two badge URLs remain available for existing links.

The new banner URLs become available after a successful publication using this version of the code. For a preview before merging, commit and push the source branch, then run its statistics pipeline with `ECOSYSTEM_STATS=1`. Until that succeeds, remote README previews cannot display the new images. Merging the code alone does not create the schedule, upload Secure Files, or configure credentials.

## Private daily history

Open **Deploy > Package Registry** in this existing private GitLab project, select the latest version of **ecosystem-history**, and download **changes.md** to see that scan's update. A copy is also available in the current job's artifacts at `.ecosystem-private/report/history/changes.md`.

New versions contain three private files:

| File | Purpose |
| --- | --- |
| `changes.md` | The baseline inventory, a single scan's additions and removals, or the selected confirmation and its count change |
| `README.md` | Daily closing counts and a cumulative timeline of scans and confirmations |
| `history.json` | Schema version 1 with the latest inventory, outstanding candidates in `pending_reviews` and the event log including `board_review` decisions |

The readable reports contain:

- A daily table in **Asia/Shanghai (UTC+8)**, with the day's final observed board/project counts and changes from the previous recorded day.
- Every individual scan, including zero-change scans and multiple manual runs on the same day.
- Added and removed counted boards and projects, with their source links. Unchanged net totals can still have additions and removals.
- For histories started with this version, the first baseline's `changes.md` contains the complete counted inventory and its links. Later versions' `changes.md` omit unchanged inventory and show only that run's additions/removals. A zero net change can still show both additions and removals. For existing histories, the original baseline inventory remains in the original version's `README.md`.

Use `changes.md` for "what is new in this run", and `README.md` for daily totals and the full change timeline. `history.json` always retains the current full inventory so the next scan can compare stable identities; its size does not represent the number of new boards/projects. Dates and times in the current-update report use Asia/Shanghai (UTC+8).

"Added" and "removed" describe differences between validated scans. The first scan after enabling automatic matching can include older definitions that were previously pending. Adding another source to an existing model updates its links in the private inventory without generating a new board entry. Unresolved candidates remain in the detailed scan report.

The first run creates an explicit **baseline**; it does not call every existing board/project newly added. It cannot reconstruct earlier additions from the public aggregate `stats.json`. Missing calendar days are not invented: the next successful scan compares against the previous archived scan. Past private artifacts would need a separate, ordered import to backfill dates.

Project identity uses GitHub repository ID, so renaming a repository does not make it newly added. Board identity uses permanent review identities, full source paths and chips, and verified lineage identities; commit hashes and evidence URLs are not identities. Metadata and source revisions can refresh without generating false additions. Inconsistent counts, ambiguous identity matches, corrupt history, or out-of-order scans stop archival instead of silently resetting the baseline.

### Storage and pipeline order

`tools/ci/archive_ecosystem_history.py` reads the previous archive, compares the complete scan, and writes `.ecosystem-private/report/history/{history.json,README.md,changes.md}`. It uploads `README.md` and `changes.md` first and the canonical cumulative `history.json` last to a new Generic Package version `1.0.<CI_JOB_ID>`. Each version's machine state contains all changes so far and the latest compact inventory, while `changes.md` contains only that job's update. Completed versions are immutable; a retry with identical contents is safe, and conflicting contents are rejected.

For a project with verified indirect evidence, private history keeps one pinned manifest and Registry dependency-page link per intermediary. The first scan with this rule may add existing projects newly covered by the search. Earlier archives retain their original counts and dates. A change in evidence or release alone does not count as another project.

Existing schema-1 archives containing only `history.json` and `README.md` remain valid comparison baselines. The next job continues their history and creates the new three-file version automatically. It does not modify older package versions or add `changes.md` to already completed versions. No Secure File changes or extra variables are needed. To inspect the original complete baseline inventory, open its original package version; a later ledger cannot recover every original name/link after metadata changes.

The job uses the predefined `CI_JOB_TOKEN` and project/job/branch metadata. No new token, variable, repository, branch, or MR is required. Keep this GitLab project **private**, Package Registry enabled, and package access restricted to project members; do not enable anonymous pulls or a cleanup policy that deletes these history packages. Unlike the 30-day diagnostic artifacts, package versions have no expiry configured by this workflow. Project administrators can still delete them, so include them in normal project backups. Package access follows GitLab's package permissions, not the artifacts' Developer-only setting. See [Generic Packages](https://docs.gitlab.com/user/packages/generic_packages/) and [job-token permissions](https://docs.gitlab.com/ci/jobs/ci_job_token/).

The existing `resource_group: ecosystem-stats` serializes archive reads and writes. `main` uses the production package name `ecosystem-history`. Other branches use `ecosystem-history-test-<branch-hash>` so pre-merge manual tests cannot become the production comparison baseline. Choose the corresponding test package to inspect those reports.

Archival happens **after complete collection and validation, before GitHub publication**. An archive failure fails the job and prevents publication. If subsequent GitHub publication fails, the valid scan remains in private history; history therefore tracks validated scans, not a guarantee that every scan was publicly published. Authentication and storage errors do not fall back to an empty history. A package without its final `history.json` is treated as an incomplete upload; invalid canonical JSON fails the run.
