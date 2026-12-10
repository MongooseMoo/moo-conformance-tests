# Conformance cases for Barn merges, December 4 to 7

## Goal

Q: "investigate recent barn pr merges, determine which could have been caught by conformance tests, write conformance tests for them, and pr them into this repo."

Done: every Barn PR merged since 2026-12-04 that this suite does not already cover is classified (a conformance test could catch it, or not); tests are written for the ones it could, verified against managed ToastStunt, committed, pushed, and opened as one PR. Merging is not included.

## Scope

Already covered and excluded: Dec 6 merges through 07:08 UTC (PR #327, note `test-barn-dec06-merges.md`), and #1614 (#323), #1906 (#325), #1933 (#328), #1935 (#329), #1944/#1973 (#330).

Batches (one agent and worktree each, under `C:/Users/Q/code/.worktrees/mct-barn-merges-<x>`, branch `test/barn-merges-<x>`):

- a: 1600 1609 1616 1620 1621 1633 1638 1645 1648 1649 1652 1669 1670 1671 1672 1673 1674 1675 1678 1679 1682 1683
- b: 1723 1725 1731 1738 1753 1760 1761 1762 1763 1764 1765 1766 1767 1768 1769 1770 1771 1772 1773 1774 1775 1776
- c: 1777 1778 1779 1780 1781 1782 1783 1784 1785 1786 1787 1788 1789 1790 1791 1792 1793 1794 1795 1796 1797 1798 1799 1800
- d: 1802 1803 1804 1806 1808 1809 1810 1811 1815 1816 1817 1821 1824 1826 1827 1904 1907 1912
- e: 1931 1936 1940 1941 1968 1969 1971 1972 1974 1975 1977 1978 1979 1980 1981 1982 1984 1987 1990 1991 1992

Each agent writes its inventory to `agent-notes/barn-merges-<x>.md` in its worktree.

## State

- a done and merged here: 3 of 22 catchable (1609, 1621 new cases; 1645 already covered). 4 passed on Toast with --profile toaststunt.
- b done and merged here: 11 of 22 catchable, 24 new cases, 24 passed twice on Toast with --profile toaststunt. The 1725 case was renamed to in_string_matches_index_after_non_ascii_prefix, because Toast counts string positions in bytes and the case asserts `in` agrees with index().
- c done and merged here: 10 of 24 catchable (1777 1778 1779 1781 1783 1787 1788 1792 1794 1796), 27 new cases; stock Toast 26 passed, 1 skipped (1777 finished_tasks anonymous case, verified twice on a SAVE_FINISHED_TASKS build with a scratch profile).
- d done and merged here: 6 of 18 catchable (1802 1803 1815 1821 1826 1827), 22 new cases, 22 passed twice with --profile toaststunt.
- Combined branch: schema, duplicate, feature-profile and builtin-coverage checks, 151 passed.
- e: still finishing; note shows 46 passed, 1 skipped.

## Decisions and why

One worktree per agent so parallel Toast runs and YAML edits do not collide; branches are merged into `test/barn-dec04-07-merges` for one PR.

## Surprises

- The finished-tasks case for #1777 needs Toast built with SAVE_FINISHED_TASKS. The stock WSL build-release lacks it; CI builds with `-DBACKGROUND_TEST=1 -DSAVE_FINISHED_TASKS=15` (toast-conformance-core.yml:412). Agent c verified the case on `/tmp/barn-1688-toast/moo`, which was built with those flags.

- Anonymous-object cases skip under the documented command: this Toast build's server_version("features") does not list anonymous. They run with --profile toaststunt, which is how they were verified.
- Toast vs Barn: Barn #1648 curl() refuses loopback/private destinations by default and Toast does not (deliberate, untested). Agent a reports from source reading that Barn's yin() can let a command's own fork run mid-command where Toast's would not (predates #1675, unverified on a server).

- Toast vs Barn on #1827: Barn's regression YAML expects the location's exitfunc to run after a recycle verb raises and the error is caught; Toast does not call it. The shared case asserts Toast.

## Next step

Check agent outputs against Barn diffs and Toast runs, merge branches, run the combined new cases on Toast, push, open PR.
