# Conformance cases for Barn merges, December 4 to 7

## Goal

Q: "investigate recent barn pr merges, determine which could have been caught by conformance tests, write conformance tests for them, and pr them into this repo."

Done: every Barn PR merged since 2026-12-04 that this suite does not already cover is classified (a conformance test could catch it, or not); tests are written for the ones it could, verified against managed ToastStunt, committed, pushed, and opened as one PR. Merging is not included.

## Scope

Already covered and excluded: Dec 6 merges through 07:08 UTC (PR #327, note `test-barn-dec06-merges.md`), and #1614 (#323), #1906 (#325), #1933 (#328), #1935 (#329), #1944/#1973 (#330).

107 PRs in five batches, one agent and worktree each (`C:/Users/Q/code/.worktrees/mct-barn-merges-<x>`, branch `test/barn-merges-<x>`). Each batch's per-PR table (classification, pre-fix Barn file:line, tests, Toast runs) is `agent-notes/barn-merges-<x>.md`.

- a: 1600 1609 1616 1620 1621 1633 1638 1645 1648 1649 1652 1669 1670 1671 1672 1673 1674 1675 1678 1679 1682 1683
- b: 1723 1725 1731 1738 1753 1760 1761 1762 1763 1764 1765 1766 1767 1768 1769 1770 1771 1772 1773 1774 1775 1776
- c: 1777 1778 1779 1780 1781 1782 1783 1784 1785 1786 1787 1788 1789 1790 1791 1792 1793 1794 1795 1796 1797 1798 1799 1800
- d: 1802 1803 1804 1806 1808 1809 1810 1811 1815 1816 1817 1821 1824 1826 1827 1904 1907 1912
- e: 1931 1936 1940 1941 1968 1969 1971 1972 1974 1975 1977 1978 1979 1980 1981 1982 1984 1987 1990 1991 1992

## State

36 of 107 PRs are catchable; 1 (1645) was already covered; 35 got new cases. 119 new test IDs (collected-ID diff against main; none removed).

- a: 1609, 1621 (3 cases). 1645 existing.
- b: 1723 1725 1731 1753 1764 1765 1768 1769 1774 1775 1776 (23 cases).
- c: 1777 1778 1779 1781 1783 1787 1788 1792 1794 1796 (26 cases).
- d: 1802 1803 1815 1821 1826 1827 (21 cases).
- e: 1940 (pre-login line half) 1941 1975 1987 1990 1992 (46 cases).

Every new case passed at least twice on managed Toast; cases needing anonymous, fork, command_dispatch or index_extensions ran with --profile toaststunt; the 1777 finished_tasks case ran on a SAVE_FINISHED_TASKS build. Combined branch: schema, duplicate, feature-profile and builtin-coverage checks pass (151).

## Decisions and why

- One worktree per agent so parallel Toast runs and YAML edits do not collide; branches merged into `test/barn-dec04-07-merges` for one PR.
- The 1725 case is named in_string_matches_index_after_non_ascii_prefix: Toast counts string positions in bytes, and the case asserts `in` agrees with index().
- Agents' edits had rewritten four CRLF suites (server_admin, task_management, parser, in_operator) to LF; CRLF restored so the diff only adds lines.

## Surprises

- The 1777 finished-tasks case needs Toast built with SAVE_FINISHED_TASKS; the stock WSL build-release lacks it. CI builds with `-DBACKGROUND_TEST=1 -DSAVE_FINISHED_TASKS=15` (toast-conformance-core.yml:412).
- Anonymous-object and other feature-gated cases skip under the documented command: this Toast build's server_version("features") is empty. They run with --profile toaststunt.
- Toast vs Barn, asserted as Toast: 1827 (Barn's own YAML expects the location's exitfunc after a caught recycle-verb error; Toast does not call it). 1725 (Toast positions are bytes). 1768 (Kelvin sign is not k in Toast ANSI tags).
- Not tested: 1648 (Barn curl() refuses loopback/private destinations by default; deliberate). Barn yin() letting a command's own fork run mid-command (agent a, source reading only; predates 1675). 1975 body over max_string_concat (no Toast limit found). 1940's lookup-suspend half (Toast thread timing).

## Next step

CI round 1 on PR #334: 64bit-outbound-on and 32bit-outbound-on each failed 11 existing index/is_member/isa call-shape cases with shifted replies. Cause: read_http_header_over_80k_is_header_overflow queued a blank line after the oversized header; Toast returns HEADER_OVERFLOW inside the header line, so the blank line stayed on the connection and was read as a command ("I couldn't understand that."), shifting every later reply. The agents' runs selected only their own cases, so no test ran after it. Reproduced locally (6 failed), removed the blank line, re-ran read_http plus index cases on Toast: 75 passed. The other new read_http error cases send one line each.

PR #334 is open; CI is green on all three Toast profiles (13 pass, 2 skipping informational jobs). The five agents are stopped. Done; merging is not included.
