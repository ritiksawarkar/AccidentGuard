# Emergency History and Accident Report

## Checkpoint 1 · Inspected and backed up

Branch `feature/ambulance-management`, base `8f78722`. No tracked changes at intake. Unrelated untracked scripts and reports stay untouched. Backup and initial lint XML are in `frontend/build/checkpoints/emergency-8f78722/`. Baseline lint has 47 errors and 104 warnings, including 44 fragment-version findings in MainActivity, two API checks in LiveRescueMap and one permission check in LocationService.

The old destination loads full accidents and an inline technical dialog. Notifications shares AccidentViewModel. Keep that path and existing endpoints unchanged. Use vehicle ownership, participant membership, hospital alerts, dispatch history, transfers, notification states and call records. There is no trusted historic vehicle class, general GPS capture time, cause, event classification, separate hospital acceptance time or address. Dispatch assignment, driver acceptance, arrival, handover and admission are distinct. Replacement transfer arrival is not the original scene arrival.

Plan · Add nullable provenance, a compact search and an owner report. Resolve addresses only on demand with Android Geocoder. Cache locally by login, add the two screens using existing components, run isolated SQLite and private MySQL checks, standalone Kotlin checks, Android builds, lint comparison and emulator checks. No production operations.

## Checkpoint 2 · Backend

Added the three-column additive migration, owner search, report and terminal-only cause update, and explicit provenance for new Android manual SOS requests. The endpoint reuses the call history participant policy and separates transfer milestones. SQLite passed 39 isolated checks. Deploy schema before code. Unfinished at this point · Android history, geocoding and final checks.

## Checkpoint 3 · Location and offline storage

The private MySQL migration preserved a legacy row and the 39 API checks passed after adding the required test driver membership. Android has typed report, paging and search contracts. Android Geocoder uses the API 33 callback and a single worker on older devices, a deadline and at most three tries per record in 24 hours. A user's local matches are submitted only as candidate IDs within the owner query. No paid provider or secrets. Screens and Android validation pending.

## Checkpoint 4 · Compact Android list

Replaced only the history screen. Notification and live sync still use their original AccidentViewModel and endpoint. New RecordViewModel holds query and page state, a login key and session checks. Search handles calendar days, owned vehicles, event, outcome, incident number and locally resolved locations. Report navigation and final tests follow.

## Checkpoint 5 · Report and navigation

Built all nine sections, optional owner cause editing after closure, historical marker map with expanded view, report-specific calling links, and technical disclosure. No other destination was redesigned. New JVM checks use the project's standalone main convention. Next · compile, address errors, run standalone checks, emulator and lint.

## Checkpoint 6 · Verification underway

Android debug assembly and Gradle unit task succeeded. APK signature valid and new screen, ViewModel and search URL verified in the DEX. Executed AccidentRecordChecksKt (42 checks), HistoryPresentationChecksKt, HistoryCachePolicySmokeKt, MissedCallPolicySmokeKt and CallPolicyChecksKt. Isolated regression runs passed 73 emergency integration, 65 call policy/service and 118 private MySQL tracking checks. Pending · emulator verification, lint comparison and final status.

## Checkpoint 7 · Emulator and driver privacy checks

On the disposable ReportQA emulator with no external network, verified the list, report, timeline, response metrics, communication expansion, map attribution, exact restored list position after Back and a narrowed result using Today and Resolved. The isolated server allows reads and history search only. Added the driver display snapshot solely for matching patient-visible assignments, never from another crew or user profile. SQLite now passes 41 checks. Lint and remaining device checks in progress.

## Checkpoint 8 · Verification follow-up

SQLite and private MySQL each passed 42 history checks, including the current crew and initial hospital dispatch distinction. The migration preserved a legacy record. On the emulator the 31st record loaded, quick SOS filtered the list, search gave a no-match state and an offline cached report reopened. Found that refresh errors could be hidden above keyed rows. Moved the notice out of the list on normal screens and brought it into view on short screens. Kept driver names out of offline reports, added day formatting and changed the encrypted snapshot write to apply. Rebuilding and rechecking the APK and lint before handoff.
